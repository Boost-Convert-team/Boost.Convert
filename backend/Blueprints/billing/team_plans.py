from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from Blueprints.billing.errors import CheckoutNotAllowedError
from Blueprints.billing.plans import BillingCycle, add_months, format_brl
from Blueprints.services.access.access_service import brazil_date_label
from i18n.messages import translate

MIN_TEAM_SEATS = 3
MAX_TEAM_SEATS = 300
SUGGESTED_TEAM_SEATS = 5
MONTHS_CHARGED_PER_YEAR = 8
SECONDS_PER_MONTH = 30 * 24 * 60 * 60
SMALLEST_CHARGE = Decimal("1.00")
CENT = Decimal("0.01")
SEATS_MESSAGE = f"O PRO Equipe vale para {MIN_TEAM_SEATS} a {MAX_TEAM_SEATS} pessoas."


@dataclass(frozen=True)
class TeamTier:
    first_seat: int
    monthly_price: Decimal


TEAM_TIERS = (
    TeamTier(3, Decimal("19.90")),
    TeamTier(11, Decimal("15.90")),
    TeamTier(51, Decimal("11.90")),
)


@dataclass(frozen=True)
class TeamQuote:
    seats: int
    seat_price_label: str
    total_label: str


@dataclass(frozen=True)
class TeamOffer:
    cycle: BillingCycle
    title: str
    price: Decimal
    seats: int
    seconds: int
    adds_seats: bool = False


def team_pricing_data() -> dict[str, object]:
    return {
        "tiers": [[tier.first_seat, float(tier.monthly_price)] for tier in TEAM_TIERS],
        "monthsPerYear": MONTHS_CHARGED_PER_YEAR,
    }


def suggested_team_quote() -> TeamQuote:
    seat_price = monthly_seat_price(SUGGESTED_TEAM_SEATS)

    return TeamQuote(
        seats=SUGGESTED_TEAM_SEATS,
        seat_price_label=format_brl(seat_price),
        total_label=format_brl(seat_price * SUGGESTED_TEAM_SEATS),
    )


def read_seats(value: str | None) -> int:
    text = (value or "").strip()

    if not text.isdecimal() or len(text) > 4:
        raise CheckoutNotAllowedError("Informe quantas pessoas vão usar.")

    return int(text)


def monthly_seat_price(seats: int) -> Decimal:
    return next(tier.monthly_price for tier in reversed(TEAM_TIERS) if seats >= tier.first_seat)


def period_offer(seats: int, cycle: BillingCycle, now: datetime) -> TeamOffer:
    require_team_size(seats)

    is_annual = cycle is BillingCycle.ANNUAL
    months_charged = MONTHS_CHARGED_PER_YEAR if is_annual else 1
    period_end = add_months(now, 12 if is_annual else 1)
    period_label = translate("1 ano") if is_annual else translate("1 mês")

    return TeamOffer(
        cycle=cycle,
        title=translate(
            "BoostConvert PRO Equipe: {seats} pessoas por {period}",
            seats=seats,
            period=period_label,
        ),
        price=monthly_seat_price(seats) * seats * months_charged,
        seats=seats,
        seconds=int((period_end - now).total_seconds()),
    )


def extra_seats_offer(
    current_seats: int,
    extra_seats: int,
    paid_until: datetime,
    now: datetime,
) -> TeamOffer:

    if extra_seats < 1:
        raise CheckoutNotAllowedError("Informe quantas vagas extras você quer.")

    total_seats = current_seats + extra_seats
    require_team_size(total_seats)

    seconds = int((paid_until - now).total_seconds())
    months = min(Decimal(seconds) / SECONDS_PER_MONTH, Decimal(MONTHS_CHARGED_PER_YEAR))
    price = (monthly_seat_price(total_seats) * extra_seats * months).quantize(CENT, rounding=ROUND_HALF_UP)

    return TeamOffer(
        cycle=BillingCycle.MONTHLY,
        title=translate(
            "BoostConvert PRO Equipe: +{seats} vagas até {date}",
            seats=extra_seats,
            date=brazil_date_label(paid_until),
        ),
        price=max(price, SMALLEST_CHARGE),
        seats=extra_seats,
        seconds=seconds,
        adds_seats=True,
    )


def require_team_size(seats: int) -> None:
    if not MIN_TEAM_SEATS <= seats <= MAX_TEAM_SEATS:
        raise CheckoutNotAllowedError(SEATS_MESSAGE)
