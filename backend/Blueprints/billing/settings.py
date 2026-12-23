import os
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from Blueprints.billing.plans import BillingCycle, PlanOffer

MERCADO_PAGO_API_URL = "https://api.mercadopago.com"
DEFAULT_MONTHLY_PRICE = Decimal("25.90")
DEFAULT_ANNUAL_PRICE = Decimal("199.90")


@dataclass(frozen=True)
class MercadoPagoSettings:
    enabled: bool
    access_token: str
    site_url: str
    live_mode: bool
    monthly_price: Decimal
    annual_price: Decimal
    receiver_name: str = ""
    api_url: str = MERCADO_PAGO_API_URL
    timeout_seconds: float = 20.0

    @classmethod
    def from_env(cls) -> "MercadoPagoSettings":
        return cls(
            enabled=read_bool("MERCADOPAGO_ENABLED", False),
            access_token=os.getenv("MERCADOPAGO_ACCESS_TOKEN", "").strip(),
            site_url=os.getenv("MERCADOPAGO_SITE_URL", "").strip().rstrip("/"),
            live_mode=read_bool("MERCADOPAGO_LIVE_MODE", True),
            monthly_price=read_price("MERCADOPAGO_MONTHLY_PRICE", DEFAULT_MONTHLY_PRICE),
            annual_price=read_price("MERCADOPAGO_ANNUAL_PRICE", DEFAULT_ANNUAL_PRICE),
            receiver_name=os.getenv("MERCADOPAGO_RECEIVER_NAME", "").strip(),
        )

    def validate(self) -> None:
        if not self.enabled:
            return

        missing = [
            name
            for name, value in (
                ("MERCADOPAGO_ACCESS_TOKEN", self.access_token),
                ("MERCADOPAGO_SITE_URL", self.site_url),
            )
            if not value
        ]

        if missing:
            raise RuntimeError(f"Mercado Pago ligado sem {', '.join(missing)}.")

        if not self.site_url.startswith("https://"):
            raise RuntimeError("MERCADOPAGO_SITE_URL precisa de HTTPS para receber os avisos de pagamento.")

        if self.monthly_price <= 0 or self.annual_price <= 0:
            raise RuntimeError("Os preços do PRO precisam ser positivos.")

    def offer(self, cycle: BillingCycle) -> PlanOffer:
        if cycle is BillingCycle.ANNUAL:
            return PlanOffer(cycle, "BoostConvert PRO por 1 ano", self.annual_price, 12)

        return PlanOffer(cycle, "BoostConvert PRO por 1 mês", self.monthly_price, 1)

    def offers(self) -> dict[str, PlanOffer]:
        return {cycle.value: self.offer(cycle) for cycle in BillingCycle}


def read_bool(name: str, default: bool) -> bool:
    value = os.getenv(name)

    if value is None:
        return default

    return value.strip().lower() in {"1", "true", "yes", "on"}


def read_price(name: str, default: Decimal) -> Decimal:
    value = os.getenv(name, "").strip()

    if not value:
        return default

    try:
        return Decimal(value.replace(",", ".")).quantize(Decimal("0.01"))
    except InvalidOperation as error:
        raise RuntimeError(f"{name} precisa ser um valor em reais, como 25.90.") from error
