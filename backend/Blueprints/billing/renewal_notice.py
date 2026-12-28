from dataclasses import dataclass
from datetime import datetime, timedelta

from Blueprints.services.access.access_service import as_utc, brazil_short_date_label, utc_now
from i18n.markers import translatable
from i18n.messages import translate

NOTICE_BEFORE_END = timedelta(days=5)
NOTICE_AFTER_END = timedelta(days=7)


@dataclass(frozen=True)
class RenewalNotice:
    message: str
    expired: bool
    endpoint: str = "main.planos"


def renewal_notice(user, now: datetime | None = None) -> RenewalNotice | None:
    if not getattr(user, "is_authenticated", False):
        return None

    return build_notice("BoostConvert PRO", getattr(user, "pro_until", None), "main.planos", now)


def team_renewal_notice(team, now: datetime | None = None) -> RenewalNotice | None:
    return build_notice(translatable("PRO Equipe"), team.paid_until, "teams.overview", now)


def build_notice(
    plan_name: str,
    paid_until: datetime | None,
    endpoint: str,
    now: datetime | None,
) -> RenewalNotice | None:

    pro_until = as_utc(paid_until)

    if pro_until is None:
        return None

    now = now or utc_now()
    end_label = brazil_short_date_label(pro_until)

    if pro_until <= now:
        if now - pro_until > NOTICE_AFTER_END:
            return None

        message = translate("Seu {plan} terminou em {date}.", plan=translate(plan_name), date=end_label)

        return RenewalNotice(message, True, endpoint)

    if pro_until - now > NOTICE_BEFORE_END:
        return None

    message = translate(
        "Seu {plan} termina em {days_left} ({date}).",
        plan=translate(plan_name),
        days_left=days_left_label(pro_until - now),
        date=end_label,
    )

    return RenewalNotice(message, False, endpoint)


def days_left_label(remaining: timedelta) -> str:
    days = max(1, remaining.days + (1 if remaining.seconds else 0))

    return translate("1 dia") if days == 1 else translate("{days} dias", days=days)
