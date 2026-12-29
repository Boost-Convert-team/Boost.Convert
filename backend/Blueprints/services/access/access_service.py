from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, or_, text, update

from extensions import db
from i18n.formatting import format_date, format_short_date
from i18n.markers import translatable
from models import DailyUsage, Team, TeamMember, Usuario


FREE_PLAN = "free"
PRO_PLAN = "pro"
PLANS = (FREE_PLAN, PRO_PLAN)

FREE_DAILY_LIMIT = 10
FREE_NETWORK_DAILY_LIMIT = 30
FREE_USAGE_WINDOW = timedelta(hours=24)
BRAZIL_TIME = timezone(timedelta(hours=-3), "BRT")
NETWORK_LIMIT_MESSAGE = (
    "As conversões grátis sem conta desta internet acabaram por hoje. Crie uma conta grátis para continuar agora."
)


class UpgradeRequiredError(PermissionError):
    pass


@dataclass(frozen=True)
class UsageStatus:
    used: int
    limit: int | None
    remaining: int | str
    percent: int
    reset_at: datetime | None
    reset_in: str | None


def utc_now() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None

    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)

    return value.astimezone(timezone.utc)


def brazil_date_label(moment: datetime) -> str:
    return format_date(as_utc(moment).astimezone(BRAZIL_TIME))


def brazil_short_date_label(moment: datetime) -> str:
    return format_short_date(as_utc(moment).astimezone(BRAZIL_TIME))


def is_pro_user(usuario: Usuario | None, now: datetime | None = None) -> bool:
    return has_personal_pro(usuario, now) or has_team_access(usuario, now)


def has_personal_pro(usuario: Usuario | None, now: datetime | None = None) -> bool:
    if usuario is None or getattr(usuario, "plano", None) != PRO_PLAN:
        return False

    pro_until = as_utc(getattr(usuario, "pro_until", None))

    return pro_until is None or pro_until > (now or utc_now())


def has_unlimited_pro(usuario: Usuario | None) -> bool:
    return has_personal_pro(usuario) and getattr(usuario, "pro_until", None) is None


def has_team_access(usuario: Usuario | None, now: datetime | None = None) -> bool:
    return find_active_team(usuario, now) is not None


def find_active_team(usuario: Usuario | None, now: datetime | None = None) -> Team | None:
    user_id = getattr(usuario, "id", None)

    if user_id is None:
        return None

    joined_teams = db.session.query(TeamMember.team_id).filter(TeamMember.user_id == user_id)

    return (
        Team.query.filter(Team.paid_until > (now or utc_now()))
        .filter(or_(Team.owner_id == user_id, Team.id.in_(joined_teams)))
        .order_by(Team.paid_until.desc())
        .first()
    )


def get_usage_identity(usuario: Usuario | None = None, session_id: str | None = None) -> tuple[str, object]:
    if usuario is not None:
        return "user", usuario.id

    if session_id is None:
        raise ValueError("session_id is required for anonymous users")

    return "session", session_id


def lock_usage_identity(usuario: Usuario | None = None, session_id: str | None = None) -> None:
    identity_type, identity_value = get_usage_identity(
        usuario=usuario,
        session_id=session_id,
    )
    lock_usage_key(f"usage:{identity_type}:{identity_value}")


def lock_usage_key(usage_key: str) -> None:
    bind = db.session.get_bind()

    if bind is None or bind.dialect.name != "postgresql":
        return

    db.session.execute(
        text("SELECT pg_advisory_xact_lock(hashtext(:usage_key))"),
        {"usage_key": usage_key},
    )


def get_usage_record(
    usuario: Usuario | None = None,
    session_id: str | None = None,
    for_update: bool = False,
) -> DailyUsage | None:

    query = DailyUsage.query

    if usuario is not None:
        query = query.filter(DailyUsage.user_id == usuario.id)
    else:
        if session_id is None:
            raise ValueError("session_id is required for anonymous users")

        query = query.filter(DailyUsage.session_id == session_id)

    if for_update:
        query = query.with_for_update()

    return query.order_by(DailyUsage.id.desc()).first()


def create_usage_record(
    usuario: Usuario | None = None,
    session_id: str | None = None,
    now: datetime | None = None,
) -> DailyUsage:

    now = now or utc_now()
    usage = DailyUsage(
        user_id=usuario.id if usuario is not None else None,
        session_id=session_id if usuario is None else None,
        usage_date=now.date(),
        window_started_at=now,
        usage_count=0,
    )
    db.session.add(usage)
    db.session.flush()

    return usage


def get_or_create_usage_record(
    usuario: Usuario | None = None,
    session_id: str | None = None,
    now: datetime | None = None,
    for_update: bool = False,
) -> DailyUsage:

    usage = get_usage_record(
        usuario=usuario,
        session_id=session_id,
        for_update=for_update,
    )

    if usage is not None:
        return usage

    return create_usage_record(usuario=usuario, session_id=session_id, now=now)


def reset_usage_window(usage: DailyUsage, now: datetime) -> None:
    usage.window_started_at = now
    usage.usage_date = now.date()
    usage.usage_count = 0


def ensure_active_window(usage: DailyUsage, now: datetime) -> None:
    window_started_at = as_utc(usage.window_started_at)

    if window_started_at is None or now >= window_started_at + FREE_USAGE_WINDOW:
        reset_usage_window(usage, now)
        return

    usage.window_started_at = window_started_at


def get_reset_at(usage: DailyUsage) -> datetime | None:
    window_started_at = as_utc(usage.window_started_at)

    if window_started_at is None:
        return None

    return window_started_at + FREE_USAGE_WINDOW


def format_reset_in(reset_at: datetime | None, now: datetime | None = None) -> str | None:
    if reset_at is None:
        return None

    now = now or utc_now()
    total_seconds = max(0, int((reset_at - now).total_seconds()))
    hours, remainder = divmod(total_seconds, 3600)
    minutes = (remainder + 59) // 60

    if hours <= 0:
        return f"{minutes} min"

    if minutes >= 60:
        hours += 1
        minutes = 0

    if minutes == 0:
        return f"{hours}h"

    return f"{hours}h {minutes}min"


def build_usage_status(usage: DailyUsage | None, now: datetime | None = None) -> UsageStatus:
    now = now or utc_now()

    if usage is None:
        return UsageStatus(
            used=0,
            limit=FREE_DAILY_LIMIT,
            remaining=FREE_DAILY_LIMIT,
            percent=0,
            reset_at=None,
            reset_in=None,
        )

    ensure_active_window(usage, now)
    used = usage.usage_count
    remaining = max(FREE_DAILY_LIMIT - used, 0)
    reset_at = get_reset_at(usage) if used else None

    return UsageStatus(
        used=used,
        limit=FREE_DAILY_LIMIT,
        remaining=remaining,
        percent=min(round((used / FREE_DAILY_LIMIT) * 100), 100),
        reset_at=reset_at,
        reset_in=format_reset_in(reset_at, now),
    )


def get_usage_status(usuario: Usuario | None = None, session_id: str | None = None) -> UsageStatus:
    if is_pro_user(usuario):
        return UsageStatus(0, None, translatable("Ilimitado"), 100, None, None)

    if usuario is None and session_id is None:
        return build_usage_status(None)

    return build_usage_status(
        get_usage_record(usuario=usuario, session_id=session_id)
    )


def get_limit_message(usage: DailyUsage, requested_amount: int, now: datetime | None = None) -> str:
    now = now or utc_now()
    status = build_usage_status(usage, now)
    remaining = status.remaining if isinstance(status.remaining, int) else 0
    reset_text = status.reset_in or translatable("em breve")

    if requested_amount == 1:
        return (
            f"Você atingiu o limite de {FREE_DAILY_LIMIT} conversões nesta janela de 24 horas. "
            f"Tente novamente em {reset_text}."
        )

    return (
        f"Você tem {remaining} conversões disponíveis nesta janela de 24 horas, "
        f"mas este envio precisa de {requested_amount}. Tente novamente em {reset_text}."
    )


def reserve_tool_usage(
    usuario: Usuario | None = None,
    session_id: str | None = None,
    amount: int = 1,
    network_key: str | None = None,
) -> DailyUsage | None:

    if amount < 1:
        raise ValueError("amount must be greater than zero")

    if is_pro_user(usuario):
        return None

    now = utc_now()

    if usuario is None and network_key is not None:
        lock_usage_key(f"usage:network:{network_key}")

    lock_usage_identity(usuario=usuario, session_id=session_id)
    usage = get_or_create_usage_record(
        usuario=usuario,
        session_id=session_id,
        now=now,
        for_update=True,
    )
    ensure_active_window(usage, now)

    if usage.usage_count + amount > FREE_DAILY_LIMIT:
        raise UpgradeRequiredError(get_limit_message(usage, amount, now))

    if usuario is None and network_key is not None:
        usage.network_key = network_key
        ensure_network_has_room(network_key, amount, now)

    usage.usage_count += amount
    db.session.flush()

    return usage


def ensure_network_has_room(network_key: str, amount: int, now: datetime) -> None:
    db.session.flush()

    if count_network_usage(network_key, now) + amount > FREE_NETWORK_DAILY_LIMIT:
        raise UpgradeRequiredError(NETWORK_LIMIT_MESSAGE)


def count_network_usage(network_key: str, now: datetime) -> int:
    return (
        db.session.query(func.coalesce(func.sum(DailyUsage.usage_count), 0))
        .filter(DailyUsage.network_key == network_key)
        .filter(DailyUsage.window_started_at > now - FREE_USAGE_WINDOW)
        .scalar()
    )


def forget_expired_networks(now: datetime | None = None) -> None:
    cutoff = (now or utc_now()) - FREE_USAGE_WINDOW
    result = db.session.execute(
        update(DailyUsage)
        .where(DailyUsage.network_key.isnot(None), DailyUsage.window_started_at <= cutoff)
        .values(network_key=None)
        .execution_options(synchronize_session=False)
    )

    if result.rowcount:
        db.session.commit()


def refund_tool_usage(
    usuario: Usuario | None,
    session_id: str | None,
    reserved_at: datetime | None,
    amount: int = 1,
) -> None:

    if is_pro_user(usuario) or reserved_at is None or (usuario is None and session_id is None):
        return

    usage = get_usage_record(usuario=usuario, session_id=session_id)

    if usage is None or not was_reserved_in_window(usage, reserved_at):
        return

    db.session.execute(
        update(DailyUsage)
        .where(DailyUsage.id == usage.id, DailyUsage.usage_count >= amount)
        .values(usage_count=DailyUsage.usage_count - amount)
        .execution_options(synchronize_session=False)
    )
    db.session.expire(usage)


def was_reserved_in_window(usage: DailyUsage, reserved_at: datetime) -> bool:
    window_started_at = as_utc(usage.window_started_at)

    return window_started_at is not None and as_utc(reserved_at) >= window_started_at
