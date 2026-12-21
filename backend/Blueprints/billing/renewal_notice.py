from dataclasses import dataclass
from datetime import datetime, timedelta

from Blueprints.services.access.access_service import as_utc, brazil_date_label, utc_now

NOTICE_BEFORE_END = timedelta(days=5)
NOTICE_AFTER_END = timedelta(days=7)


@dataclass(frozen=True)
class RenewalNotice:
    message: str
    expired: bool


def renewal_notice(user, now: datetime | None = None) -> RenewalNotice | None:
    if not getattr(user, "is_authenticated", False):
        return None

    pro_until = as_utc(getattr(user, "pro_until", None))

    if pro_until is None:
        return None

    now = now or utc_now()
    end_label = brazil_date_label(pro_until, "%d/%m")

    if pro_until <= now:
        if now - pro_until > NOTICE_AFTER_END:
            return None

        return RenewalNotice(f"Seu BoostConvert PRO terminou em {end_label}.", expired=True)

    if pro_until - now > NOTICE_BEFORE_END:
        return None

    days_left = days_left_label(pro_until - now)

    return RenewalNotice(f"Seu BoostConvert PRO termina em {days_left} ({end_label}).", expired=False)


def days_left_label(remaining: timedelta) -> str:
    days = max(1, remaining.days + (1 if remaining.seconds else 0))

    return "1 dia" if days == 1 else f"{days} dias"
