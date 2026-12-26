from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from enum import StrEnum

from sqlalchemy import func, or_

from Blueprints.billing.billing_service import lock_user
from Blueprints.billing.mercado_pago_client import APPROVED
from Blueprints.services.access.access_service import (
    FREE_PLAN,
    PRO_PLAN,
    as_utc,
    brazil_date_label,
    has_personal_pro,
    utc_now,
)
from extensions import db
from models import AccountDevice, BillingCheckout, BillingPayment, ConversionAuditLog, Team, TeamMember, Usuario

USERS_PER_PAGE = 30
RECENT_PAYMENTS_SHOWN = 10
TOP_TOOLS_SHOWN = 5
SUMMARY_PERIOD = timedelta(days=30)
GIFT_PERIOD = timedelta(days=30)


class PlanChange(StrEnum):
    PRO_30_DAYS = "pro_30_dias"
    PRO_UNLIMITED = "pro_sem_prazo"
    FREE = "free"


class PlanChangeError(Exception):
    pass


@dataclass(frozen=True)
class AdminSummary:
    users: int
    pro_users: int
    conversions: int
    failed_conversions: int
    revenue: Decimal


@dataclass(frozen=True)
class UserRow:
    user: Usuario
    plan_label: str
    is_pro: bool
    has_paid_period: bool
    conversions: int
    last_activity: datetime | None


@dataclass(frozen=True)
class UserPage:
    rows: list[UserRow]
    total: int
    number: int
    previous: int | None
    next: int | None


def build_summary(now: datetime | None = None) -> AdminSummary:
    now = now or utc_now()
    recent_conversions = ConversionAuditLog.query.filter(ConversionAuditLog.created_at > now - SUMMARY_PERIOD)
    revenue = (
        db.session.query(func.sum(BillingPayment.amount))
        .filter(BillingPayment.status == APPROVED, BillingPayment.approved_at > now - SUMMARY_PERIOD)
        .scalar()
    )

    return AdminSummary(
        users=Usuario.query.count(),
        pro_users=count_pro_users(now),
        conversions=recent_conversions.count(),
        failed_conversions=recent_conversions.filter(ConversionAuditLog.status == "failed").count(),
        revenue=revenue or Decimal("0"),
    )


def count_pro_users(now: datetime) -> int:
    personal_pro = db.and_(
        Usuario.plano == PRO_PLAN,
        or_(Usuario.pro_until.is_(None), Usuario.pro_until > now),
    )

    return Usuario.query.filter(or_(personal_pro, Usuario.id.in_(team_ends(now)))).count()


def team_ends(now: datetime) -> dict[int, datetime]:
    owners = db.session.query(Team.owner_id, Team.paid_until).filter(Team.paid_until > now)
    members = (
        db.session.query(TeamMember.user_id, Team.paid_until)
        .join(Team, Team.id == TeamMember.team_id)
        .filter(Team.paid_until > now, TeamMember.user_id.is_not(None))
    )
    ends: dict[int, datetime] = {}

    for user_id, paid_until in (*owners, *members):
        ends[user_id] = max(ends.get(user_id, as_utc(paid_until)), as_utc(paid_until))

    return ends


def top_tools(now: datetime | None = None) -> list[tuple[str, int]]:
    now = now or utc_now()
    total = func.count(ConversionAuditLog.id)
    counted = (
        db.session.query(ConversionAuditLog.tool_name, total)
        .filter(ConversionAuditLog.created_at > now - SUMMARY_PERIOD)
        .group_by(ConversionAuditLog.tool_name)
        .order_by(total.desc(), ConversionAuditLog.tool_name)
        .limit(TOP_TOOLS_SHOWN)
    )

    return [(tool_name.replace("_", " "), count) for tool_name, count in counted]


def recent_payments() -> list[tuple[BillingPayment, str]]:
    return (
        db.session.query(BillingPayment, Usuario.email)
        .join(Usuario, Usuario.id == BillingPayment.user_id)
        .order_by(BillingPayment.approved_at.desc())
        .limit(RECENT_PAYMENTS_SHOWN)
        .all()
    )


def list_users(search: str, page: int, now: datetime | None = None) -> UserPage:
    now = now or utc_now()
    query = Usuario.query

    if search:
        query = query.filter(
            or_(
                Usuario.email.icontains(search, autoescape=True),
                Usuario.nome.icontains(search, autoescape=True),
            )
        )

    found = query.order_by(Usuario.id.desc()).paginate(
        page=max(1, page),
        per_page=USERS_PER_PAGE,
        error_out=False,
    )

    return UserPage(
        rows=build_user_rows(found.items, now),
        total=found.total,
        number=found.page,
        previous=found.prev_num if found.has_prev else None,
        next=found.next_num if found.has_next else None,
    )


def build_user_rows(users: list[Usuario], now: datetime) -> list[UserRow]:
    user_ids = [user.id for user in users]
    conversions = conversions_by_user(user_ids)
    devices = last_device_use(user_ids)
    paying = users_with_paid_period(user_ids, now)
    teams = team_ends(now)

    return [
        UserRow(
            user=user,
            plan_label=plan_label(user, teams.get(user.id), now),
            is_pro=has_personal_pro(user, now) or user.id in teams,
            has_paid_period=user.id in paying,
            conversions=conversions.get(user.id, (0, None))[0],
            last_activity=latest(devices.get(user.id), conversions.get(user.id, (0, None))[1]),
        )
        for user in users
    ]


def conversions_by_user(user_ids: list[int]) -> dict[int, tuple[int, datetime]]:
    counted = (
        db.session.query(
            ConversionAuditLog.user_id,
            func.count(ConversionAuditLog.id),
            func.max(ConversionAuditLog.created_at),
        )
        .filter(ConversionAuditLog.user_id.in_(user_ids))
        .group_by(ConversionAuditLog.user_id)
    )

    return {user_id: (count, last_at) for user_id, count, last_at in counted}


def last_device_use(user_ids: list[int]) -> dict[int, datetime]:
    seen = (
        db.session.query(AccountDevice.user_id, func.max(AccountDevice.last_seen_at))
        .filter(AccountDevice.user_id.in_(user_ids))
        .group_by(AccountDevice.user_id)
    )

    return {user_id: last_seen_at for user_id, last_seen_at in seen}


def users_with_paid_period(user_ids: Iterable[int], now: datetime) -> set[int]:
    paid = (
        db.session.query(BillingPayment.user_id)
        .join(BillingCheckout, BillingCheckout.id == BillingPayment.checkout_id)
        .filter(BillingPayment.user_id.in_(user_ids))
        .filter(BillingPayment.status == APPROVED, BillingPayment.period_end > now)
        .filter(BillingCheckout.team_seats.is_(None))
    )

    return {user_id for user_id, in paid}


def latest(*moments: datetime | None) -> datetime | None:
    return max((as_utc(moment) for moment in moments if moment is not None), default=None)


def plan_label(user: Usuario, team_end: datetime | None, now: datetime) -> str:
    if has_personal_pro(user, now):
        if user.pro_until is None:
            return "PRO sem prazo"

        return f"PRO até {brazil_date_label(user.pro_until)}"

    if team_end is not None:
        return f"PRO Equipe até {brazil_date_label(team_end)}"

    return "Free"


def change_plan(user_id: int, change: PlanChange, now: datetime | None = None) -> Usuario | None:
    now = now or utc_now()
    user = lock_user(user_id)

    if user is None:
        return None

    if users_with_paid_period([user.id], now):
        db.session.rollback()
        raise PlanChangeError("Esta conta tem um período pago em andamento, então o plano não muda por aqui.")

    user.plano = FREE_PLAN if change is PlanChange.FREE else PRO_PLAN
    user.pro_until = now + GIFT_PERIOD if change is PlanChange.PRO_30_DAYS else None
    db.session.commit()

    return user
