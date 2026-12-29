import logging
from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from uuid import uuid4

from sqlalchemy.exc import IntegrityError

from Blueprints.billing.errors import CheckoutNotAllowedError, PaymentNotFoundError
from Blueprints.billing.mercado_pago_client import APPROVED, MercadoPagoClient, MercadoPagoPayment
from Blueprints.billing.plans import BillingCycle
from Blueprints.billing.settings import MercadoPagoSettings
from Blueprints.billing.team_plans import TeamOffer, extra_seats_offer, period_offer
from Blueprints.billing.team_time import (
    find_owned_team,
    grant_team_time,
    is_active,
    require_seats_for_members,
    revoke_team_time,
)
from Blueprints.services.access.access_service import PRO_PLAN, as_utc, has_unlimited_pro, utc_now
from extensions import db
from models import BillingCheckout, BillingPayment, Usuario

logger = logging.getLogger(__name__)


class PaymentOutcome(StrEnum):
    APPROVED = "approved"
    WAITING = "waiting"
    REJECTED = "rejected"
    REVERSED = "reversed"
    IGNORED = "ignored"


@dataclass(frozen=True)
class StartedCheckout:
    id: str
    url: str


class BillingService:
    def __init__(self, settings: MercadoPagoSettings, client: MercadoPagoClient) -> None:
        self._settings = settings
        self._client = client

    def start_checkout(
        self,
        user: Usuario,
        cycle: BillingCycle,
        now: datetime | None = None,
    ) -> StartedCheckout:

        if has_unlimited_pro(user):
            raise CheckoutNotAllowedError("Sua conta já tem o BoostConvert PRO sem prazo.")

        offer = self._settings.offer(cycle)
        checkout = BillingCheckout(
            id=str(uuid4()),
            user_id=user.id,
            billing_cycle=cycle.value,
            amount=offer.price,
            created_at=now or utc_now(),
        )
        checkout_url = self._client.create_checkout(checkout.id, offer)

        db.session.add(checkout)
        db.session.commit()

        return StartedCheckout(checkout.id, checkout_url)

    def start_team_checkout(
        self,
        user: Usuario,
        seats: int,
        cycle: BillingCycle,
        now: datetime | None = None,
    ) -> StartedCheckout:

        now = now or utc_now()
        team = find_owned_team(user)
        require_seats_for_members(team, seats)

        if is_active(team, now) and seats != team.seats:
            raise CheckoutNotAllowedError(
                f"Sua equipe tem {team.seats} vagas. Renove com as mesmas {team.seats} ou compre vagas extras."
            )

        return self._start_team_purchase(user, period_offer(seats, cycle, now), now)

    def start_extra_seats_checkout(
        self,
        user: Usuario,
        extra_seats: int,
        now: datetime | None = None,
    ) -> StartedCheckout:

        now = now or utc_now()
        team = find_owned_team(user)

        if not is_active(team, now):
            raise CheckoutNotAllowedError("Renove o PRO Equipe antes de comprar vagas extras.")

        offer = extra_seats_offer(team.seats, extra_seats, as_utc(team.paid_until), now)

        return self._start_team_purchase(user, offer, now)

    def _start_team_purchase(self, user: Usuario, offer: TeamOffer, now: datetime) -> StartedCheckout:
        checkout = BillingCheckout(
            id=str(uuid4()),
            user_id=user.id,
            billing_cycle=offer.cycle.value,
            amount=offer.price,
            team_seats=offer.seats,
            team_seconds=offer.seconds,
            adds_seats=offer.adds_seats,
            created_at=now,
        )
        checkout_url = self._client.create_checkout(checkout.id, offer)

        db.session.add(checkout)
        db.session.commit()

        return StartedCheckout(checkout.id, checkout_url)

    def confirm(self, user: Usuario, payment_id: str) -> PaymentOutcome:
        payment = self._client.fetch_payment(payment_id)
        checkout = find_checkout(payment.external_reference)

        if checkout is None or checkout.user_id != user.id:
            raise PaymentNotFoundError()

        return self.apply(payment, checkout)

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

        if checkout.team_seats is None:
            period_start, period_end = self._grant_personal_pro(user, checkout, now)
        else:
            period_start, period_end = now, grant_team_time(user.id, checkout, now)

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

        return commit_once(PaymentOutcome.APPROVED)

    def _grant_personal_pro(
        self,
        user: Usuario,
        checkout: BillingCheckout,
        now: datetime,
    ) -> tuple[datetime, datetime]:

        offer = self._settings.offer(BillingCycle(checkout.billing_cycle))
        period_start = paid_period_start(user, now)
        period_end = offer.period_end(period_start)

        if not has_unlimited_pro(user):
            user.plano = PRO_PLAN
            user.pro_until = period_end

        return period_start, period_end

    def _revoke(self, payment: MercadoPagoPayment, now: datetime) -> PaymentOutcome:
        record = find_payment(payment.id)

        if record is None:
            return PaymentOutcome.REVERSED

        user = lock_user(record.user_id)
        record = find_payment(payment.id, for_update=True)

        if record.status != APPROVED:
            return PaymentOutcome.REVERSED

        if record.checkout.team_seats is not None:
            revoke_team_time(user.id, record.checkout, now)
        elif user.pro_until is not None:
            paid_time = as_utc(record.period_end) - as_utc(record.period_start)
            user.pro_until = max(now, as_utc(user.pro_until) - paid_time)

        record.status = payment.status
        record.updated_at = now

        return commit_once(PaymentOutcome.REVERSED)


def find_checkout(checkout_id: str | None) -> BillingCheckout | None:
    if not checkout_id:
        return None

    return db.session.get(BillingCheckout, checkout_id)


def find_own_checkout(user: Usuario, checkout_id: str) -> BillingCheckout | None:
    checkout = find_checkout(checkout_id)

    if checkout is None or checkout.user_id != user.id:
        return None

    return checkout


def is_paid(checkout: BillingCheckout) -> bool:
    return db.session.query(BillingPayment.query.filter_by(checkout_id=checkout.id, status=APPROVED).exists()).scalar()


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
