import logging
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
from uuid import uuid4

from sqlalchemy.exc import IntegrityError

from Blueprints.billing.errors import CheckoutNotAllowedError, PaymentNotFoundError
from Blueprints.billing.mercado_pago_client import APPROVED, MercadoPagoClient, MercadoPagoPayment
from Blueprints.billing.plans import BillingCycle, PlanOffer
from Blueprints.billing.settings import MercadoPagoSettings
from Blueprints.services.access.access_service import PRO_PLAN, as_utc, has_unlimited_pro, utc_now
from extensions import db
from models import BillingCheckout, BillingPayment, Usuario

PIX_LIFETIME = timedelta(hours=1)

logger = logging.getLogger(__name__)


class PaymentOutcome(StrEnum):
    APPROVED = "approved"
    WAITING = "waiting"
    REJECTED = "rejected"
    REVERSED = "reversed"
    IGNORED = "ignored"


@dataclass(frozen=True)
class PixCheckout:
    payment: MercadoPagoPayment
    offer: PlanOffer
    outcome: PaymentOutcome


class BillingService:
    def __init__(self, settings: MercadoPagoSettings, client: MercadoPagoClient) -> None:
        self._settings = settings
        self._client = client

    def start_checkout(self, user: Usuario, cycle: BillingCycle, now: datetime | None = None) -> str:
        offer = self._settings.offer(cycle)
        checkout = new_checkout(user, offer, now or utc_now())
        checkout_url = self._client.create_checkout(checkout.id, offer)

        db.session.add(checkout)
        db.session.commit()

        return checkout_url

    def start_pix(self, user: Usuario, cycle: BillingCycle, now: datetime | None = None) -> str:
        now = now or utc_now()
        offer = self._settings.offer(cycle)
        checkout = new_checkout(user, offer, now)
        payment = self._client.create_pix(checkout.id, offer, user.email, now + PIX_LIFETIME)

        db.session.add(checkout)
        db.session.commit()

        return payment.id

    def pix_checkout(self, user: Usuario, payment_id: str) -> PixCheckout:
        payment, checkout = self._own_payment(user, payment_id)

        return PixCheckout(
            payment=payment,
            offer=self._settings.offer(BillingCycle(checkout.billing_cycle)),
            outcome=self.apply(payment, checkout),
        )

    def confirm(self, user: Usuario, payment_id: str) -> PaymentOutcome:
        payment, checkout = self._own_payment(user, payment_id)

        return self.apply(payment, checkout)

    def _own_payment(self, user: Usuario, payment_id: str) -> tuple[MercadoPagoPayment, BillingCheckout]:
        payment = self._client.fetch_payment(payment_id)
        checkout = find_checkout(payment.external_reference)

        if checkout is None or checkout.user_id != user.id:
            raise PaymentNotFoundError()

        return payment, checkout

    def receive_notification(self, payment_id: str) -> PaymentOutcome:
        payment = self._client.fetch_payment(payment_id)
        checkout = find_checkout(payment.external_reference)

        if checkout is None:
            logger.warning("Pagamento %s sem checkout do BoostConvert", payment.id)
            return PaymentOutcome.IGNORED

        return self.apply(payment, checkout)

    def apply(
        self,
        payment: MercadoPagoPayment,
        checkout: BillingCheckout,
        now: datetime | None = None,
    ) -> PaymentOutcome:

        if payment.live_mode != self._settings.live_mode:
            logger.warning("Pagamento %s de outro ambiente do Mercado Pago ignorado", payment.id)
            return PaymentOutcome.IGNORED

        now = now or utc_now()

        if payment.approved:
            return self._grant(payment, checkout, now)

        if payment.reversed:
            return self._revoke(payment, now)

        if payment.waiting:
            return PaymentOutcome.WAITING

        return PaymentOutcome.REJECTED

    def _grant(
        self,
        payment: MercadoPagoPayment,
        checkout: BillingCheckout,
        now: datetime,
    ) -> PaymentOutcome:

        if payment.currency != "BRL" or payment.amount != checkout.amount:
            logger.error(
                "Pagamento %s aprovado com valor diferente do checkout: %s %s",
                payment.id,
                payment.amount,
                payment.currency,
            )
            return PaymentOutcome.IGNORED

        user = lock_user(checkout.user_id)

        if find_payment(payment.id) is not None:
            return PaymentOutcome.APPROVED

        offer = self._settings.offer(BillingCycle(checkout.billing_cycle))
        period_start = paid_period_start(user, now)
        period_end = offer.period_end(period_start)

        db.session.add(
            BillingPayment(
                provider_payment_id=payment.id,
                checkout_id=checkout.id,
                user_id=user.id,
                status=payment.status,
                amount=payment.amount,
                approved_at=payment.approved_at or now,
                period_start=period_start,
                period_end=period_end,
                updated_at=now,
            )
        )

        if not has_unlimited_pro(user):
            user.plano = PRO_PLAN
            user.pro_until = period_end

        return commit_once(PaymentOutcome.APPROVED)

    def _revoke(self, payment: MercadoPagoPayment, now: datetime) -> PaymentOutcome:
        record = find_payment(payment.id)

        if record is None:
            return PaymentOutcome.REVERSED

        user = lock_user(record.user_id)
        record = find_payment(payment.id, for_update=True)

        if record.status != APPROVED:
            return PaymentOutcome.REVERSED

        if user.pro_until is not None:
            paid_time = as_utc(record.period_end) - as_utc(record.period_start)
            user.pro_until = max(now, as_utc(user.pro_until) - paid_time)

        record.status = payment.status
        record.updated_at = now

        return commit_once(PaymentOutcome.REVERSED)


def new_checkout(user: Usuario, offer: PlanOffer, now: datetime) -> BillingCheckout:
    if has_unlimited_pro(user):
        raise CheckoutNotAllowedError("Sua conta já tem o BoostConvert PRO sem prazo.")

    return BillingCheckout(
        id=str(uuid4()),
        user_id=user.id,
        billing_cycle=offer.cycle.value,
        amount=offer.price,
        created_at=now,
    )


def find_checkout(checkout_id: str | None) -> BillingCheckout | None:
    if not checkout_id:
        return None

    return db.session.get(BillingCheckout, checkout_id)


def find_payment(provider_payment_id: str, for_update: bool = False) -> BillingPayment | None:
    query = BillingPayment.query.filter_by(provider_payment_id=provider_payment_id)

    if for_update:
        query = query.with_for_update().execution_options(populate_existing=True)

    return query.first()


def lock_user(user_id: int) -> Usuario:
    return db.session.get(Usuario, user_id, with_for_update=True, populate_existing=True)


def paid_period_start(user: Usuario, now: datetime) -> datetime:
    pro_until = as_utc(user.pro_until)

    if pro_until is None or pro_until < now:
        return now

    return pro_until


def commit_once(outcome: PaymentOutcome) -> PaymentOutcome:
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()

    return outcome
