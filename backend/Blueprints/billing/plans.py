import calendar
from dataclasses import dataclass
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal
from enum import StrEnum

from i18n.formatting import format_decimal
from i18n.messages import translate


class BillingCycle(StrEnum):
    MONTHLY = "mensal"
    ANNUAL = "anual"


@dataclass(frozen=True)
class PlanOffer:
    cycle: BillingCycle
    title: str
    price: Decimal
    months: int

    @property
    def price_label(self) -> str:
        return format_brl(self.price)

    @property
    def period_label(self) -> str:
        return translate("1 ano") if self.months == 12 else translate("1 mês")

    @property
    def monthly_price_label(self) -> str:
        return format_brl(self.price / self.months)

    def period_end(self, start: datetime) -> datetime:
        return add_months(start, self.months)


def add_months(moment: datetime, months: int) -> datetime:
    month_index = moment.month - 1 + months
    year = moment.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]

    return moment.replace(year=year, month=month, day=min(moment.day, last_day))


def format_brl(amount: Decimal) -> str:
    cents = amount.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    return format_decimal(f"{cents:.2f}")
