from datetime import datetime, timedelta

from Blueprints.billing.errors import CheckoutNotAllowedError
from Blueprints.services.access.access_service import as_utc, utc_now
from extensions import db
from models import BillingCheckout, Team, TeamMember, Usuario


def find_owned_team(user: Usuario | None) -> Team | None:
    user_id = getattr(user, "id", None)

    if user_id is None:
        return None

    return Team.query.filter_by(owner_id=user_id).first()


def is_active(team: Team | None, now: datetime | None = None) -> bool:
    return team is not None and as_utc(team.paid_until) > (now or utc_now())


def occupied_seats(team: Team) -> int:
    return 1 + TeamMember.query.filter_by(team_id=team.id).count()


def require_seats_for_members(team: Team | None, seats: int) -> None:
    if team is None or seats >= occupied_seats(team):
        return

    raise CheckoutNotAllowedError(
        f"Sua equipe tem {occupied_seats(team)} pessoas. Remova alguém antes de comprar menos vagas."
    )


def grant_team_time(owner_id: int, checkout: BillingCheckout, now: datetime) -> datetime:
    team = lock_team(owner_id)
    bought = checkout.team_seats * checkout.team_seconds

    if team is None:
        team = Team(
            owner_id=owner_id,
            seats=checkout.team_seats,
            paid_until=now,
            created_at=now,
        )
        db.session.add(team)
        db.session.flush()

    seat_seconds = remaining_seat_seconds(team, now) + bought
    team.seats = seats_after_purchase(team, checkout, now)
    team.paid_until = now + timedelta(seconds=seat_seconds / team.seats)

    return team.paid_until


def seats_after_purchase(team: Team, checkout: BillingCheckout, now: datetime) -> int:
    if checkout.adds_seats:
        return team.seats + checkout.team_seats

    current_seats = team.seats if is_active(team, now) else 0

    return max(current_seats, checkout.team_seats, occupied_seats(team))


def revoke_team_time(owner_id: int, checkout: BillingCheckout, now: datetime) -> None:
    team = lock_team(owner_id)

    if team is None:
        return

    refunded = checkout.team_seats * checkout.team_seconds
    seat_seconds = max(0, remaining_seat_seconds(team, now) - refunded)

    if checkout.adds_seats:
        team.seats = max(team.seats - checkout.team_seats, occupied_seats(team))

    team.paid_until = now + timedelta(seconds=seat_seconds / team.seats)


def remaining_seat_seconds(team: Team, now: datetime) -> float:
    return team.seats * max(0.0, (as_utc(team.paid_until) - now).total_seconds())


def lock_team(owner_id: int) -> Team | None:
    return (
        Team.query.filter_by(owner_id=owner_id)
        .with_for_update()
        .execution_options(populate_existing=True)
        .first()
    )
