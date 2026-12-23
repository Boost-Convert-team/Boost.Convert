import logging
import re
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

import requests

from Blueprints.billing.errors import PaymentNotFoundError, PaymentUnavailableError
from Blueprints.billing.plans import PlanOffer
from Blueprints.billing.settings import MercadoPagoSettings

PAYMENT_ID_PATTERN = re.compile(r"\d{1,30}")
WEBHOOK_PATH = "/webhooks/mercado-pago"
RETURN_PATH = "/planos/pagamento"
PLANS_PATH = "/planos"

APPROVED = "approved"
WAITING_STATUSES = {"pending", "in_process", "authorized"}
REVERSED_STATUSES = {"refunded", "charged_back"}

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PixCode:
    copy_paste: str
    image_base64: str
    expires_at: datetime | None

    @classmethod
    def from_api(cls, data: dict) -> "PixCode | None":
        transaction = (data.get("point_of_interaction") or {}).get("transaction_data") or {}
        copy_paste = transaction.get("qr_code")
        image_base64 = transaction.get("qr_code_base64")

        if not copy_paste or not image_base64:
            return None

        return cls(
            copy_paste=copy_paste,
            image_base64=image_base64,
            expires_at=parse_datetime(data.get("date_of_expiration")),
        )


@dataclass(frozen=True)
class MercadoPagoPayment:
    id: str
    status: str
    external_reference: str | None
    approved_at: datetime | None
    amount: Decimal | None
    currency: str
    live_mode: bool
    pix: PixCode | None = None

    @classmethod
    def from_api(cls, data: dict) -> "MercadoPagoPayment":
        return cls(
            id=str(data.get("id", "")),
            status=str(data.get("status", "")),
            external_reference=data.get("external_reference") or None,
            approved_at=parse_datetime(data.get("date_approved")),
            amount=parse_amount(data.get("transaction_amount")),
            currency=str(data.get("currency_id", "")),
            live_mode=bool(data.get("live_mode", False)),
            pix=PixCode.from_api(data),
        )

    @property
    def approved(self) -> bool:
        return self.status == APPROVED

    @property
    def waiting(self) -> bool:
        return self.status in WAITING_STATUSES

    @property
    def reversed(self) -> bool:
        return self.status in REVERSED_STATUSES


class MercadoPagoClient:
    def __init__(self, settings: MercadoPagoSettings, http: requests.Session | None = None) -> None:
        self._settings = settings
        self._http = http or requests.Session()

    def create_checkout(self, checkout_id: str, offer: PlanOffer) -> str:
        preference = self._send(
            "POST",
            "/checkout/preferences",
            json=self._preference_body(checkout_id, offer),
            idempotency_key=checkout_id,
        )
        checkout_url = self._checkout_url(preference)

        if not checkout_url.startswith("https://"):
            logger.error("Mercado Pago devolveu uma preferência sem URL de pagamento")
            raise PaymentUnavailableError()

        return checkout_url

    def create_pix(
        self,
        checkout_id: str,
        offer: PlanOffer,
        payer_email: str,
        expires_at: datetime,
    ) -> MercadoPagoPayment:

        payment = MercadoPagoPayment.from_api(
            self._send(
                "POST",
                "/v1/payments",
                json={
                    "transaction_amount": float(offer.price),
                    "description": offer.title,
                    "payment_method_id": "pix",
                    "external_reference": checkout_id,
                    "notification_url": self._notification_url(),
                    "date_of_expiration": expires_at.isoformat(timespec="milliseconds"),
                    "payer": {"email": payer_email},
                },
                idempotency_key=checkout_id,
            )
        )

        if payment.pix is None:
            logger.error("Mercado Pago devolveu um Pix sem QR code")
            raise PaymentUnavailableError()

        return payment

    def fetch_payment(self, payment_id: str) -> MercadoPagoPayment:
        if not PAYMENT_ID_PATTERN.fullmatch(payment_id or ""):
            raise PaymentNotFoundError()

        return MercadoPagoPayment.from_api(self._send("GET", f"/v1/payments/{payment_id}"))

    def _preference_body(self, checkout_id: str, offer: PlanOffer) -> dict:
        site_url = self._settings.site_url
        return_url = f"{site_url}{RETURN_PATH}"

        return {
            "items": [
                {
                    "id": f"boostconvert-pro-{offer.cycle.value}",
                    "title": offer.title,
                    "description": "Acesso ao BoostConvert PRO, sem renovação automática",
                    "quantity": 1,
                    "currency_id": "BRL",
                    "unit_price": float(offer.price),
                }
            ],
            "external_reference": checkout_id,
            "back_urls": {
                "success": return_url,
                "pending": return_url,
                "failure": f"{site_url}{PLANS_PATH}",
            },
            "auto_return": APPROVED,
            "notification_url": self._notification_url(),
            "statement_descriptor": "BOOSTCONVERT",
            "payment_methods": {
                "excluded_payment_types": [{"id": "ticket"}, {"id": "bank_transfer"}],
                "installments": 1,
            },
        }

    def _notification_url(self) -> str:
        return f"{self._settings.site_url}{WEBHOOK_PATH}?source_news=webhooks"

    def _checkout_url(self, preference: dict) -> str:
        sandbox_url = preference.get("sandbox_init_point") or ""

        if not self._settings.live_mode and sandbox_url:
            return sandbox_url

        return preference.get("init_point") or ""

    def _send(
        self,
        method: str,
        path: str,
        json: dict | None = None,
        idempotency_key: str | None = None,
    ) -> dict:

        headers = {
            "Authorization": f"Bearer {self._settings.access_token}",
            "Accept": "application/json",
        }

        if idempotency_key:
            headers["X-Idempotency-Key"] = idempotency_key

        try:
            response = self._http.request(
                method,
                f"{self._settings.api_url}{path}",
                json=json,
                headers=headers,
                timeout=self._settings.timeout_seconds,
            )
        except requests.RequestException as error:
            logger.error("Mercado Pago %s sem resposta: %s", path, type(error).__name__)
            raise PaymentUnavailableError() from error

        if response.status_code == 404:
            raise PaymentNotFoundError()

        if not response.ok:
            logger.error("Mercado Pago %s respondeu %s", path, response.status_code)
            raise PaymentUnavailableError()

        try:
            return response.json()
        except ValueError as error:
            logger.error("Mercado Pago %s respondeu algo que não é JSON", path)
            raise PaymentUnavailableError() from error


def parse_datetime(value: object) -> datetime | None:
    if not isinstance(value, str) or not value:
        return None

    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


def parse_amount(value: object) -> Decimal | None:
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        return None

    try:
        return Decimal(str(value)).quantize(Decimal("0.01"))
    except ArithmeticError:
        return None
