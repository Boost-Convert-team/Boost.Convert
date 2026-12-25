import math
import re
from collections.abc import Callable
from datetime import date, datetime, time, timedelta


CellFormatter = Callable[[object, str], object]

SIGNIFICANT_DIGITS = 15
FORMAT_TOKEN_PATTERN = re.compile(r'\\(.)|"([^"]*)"|(.)', re.DOTALL)
CODE_LITERALS = set("-/ ()")
NUMBER_FORMAT_PATTERN = re.compile(r"[#0][#0,]*(?:\.(0+))?")
CURRENCY_PATTERN = re.compile(r"R\$|US\$|€|£|\$")
CONDITION_OR_COLOR_PATTERN = re.compile(r"\[(?!\$)[^\]]*\]")
CURRENCY_LOCALE_PATTERN = re.compile(r"\[\$([^\]-]*)(?:-[^\]]*)?\]")


def is_blank(value: object) -> bool:
    return value is None or value == ""


def to_data_value(value: object, number_format: str) -> object:
    if isinstance(value, bool) or value is None:
        return value

    if isinstance(value, (int, float)):
        return format_code(value, number_format) or normalize_number(value)

    if isinstance(value, datetime):
        return format_iso_datetime(value)

    if isinstance(value, (date, time)):
        return value.isoformat()

    if isinstance(value, timedelta):
        return format_duration(value)

    return value


def to_display_text(value: object, number_format: str = "General") -> str:
    if value is None:
        return ""

    if isinstance(value, bool):
        return "VERDADEIRO" if value else "FALSO"

    if isinstance(value, (int, float)):
        return format_code(value, number_format) or format_number(value, number_format)

    if isinstance(value, datetime):
        return format_brazilian_datetime(value)

    if isinstance(value, date):
        return value.strftime("%d/%m/%Y")

    if isinstance(value, timedelta):
        return format_duration(value)

    return str(value)


def normalize_number(value: int | float) -> int | float | None:
    if isinstance(value, int):
        return value

    if not math.isfinite(value):
        return None

    return float(f"{value:.{SIGNIFICANT_DIGITS}g}")


def format_iso_datetime(value: datetime) -> str:
    if value.time() == time():
        return value.date().isoformat()

    return value.isoformat(sep=" ", timespec="seconds")


def format_brazilian_datetime(value: datetime) -> str:
    if value.time() == time():
        return value.strftime("%d/%m/%Y")

    return value.strftime("%d/%m/%Y %H:%M:%S" if value.second else "%d/%m/%Y %H:%M")


def format_duration(value: timedelta) -> str:
    total_seconds = round(value.total_seconds())
    sign = "-" if total_seconds < 0 else ""
    minutes, seconds = divmod(abs(total_seconds), 60)
    hours, minutes = divmod(minutes, 60)

    return f"{sign}{hours:02d}:{minutes:02d}:{seconds:02d}"


def format_code(value: int | float, number_format: str) -> str | None:
    """Aplica máscaras só de zeros, como 00000000000 ou 000\\.000\\.000\\-00 (CPF)."""

    if value < 0 or value != int(value):
        return None

    tokens = parse_code_format(number_format.split(";")[0])

    if tokens is None:
        return None

    digits = str(int(value)).zfill(tokens.count(None))
    extra_digits = len(digits) - tokens.count(None)
    remaining_digits = iter(digits[extra_digits:])
    masked = "".join(next(remaining_digits) if token is None else token for token in tokens)

    return digits[:extra_digits] + masked


def parse_code_format(number_format: str) -> list[str | None] | None:
    tokens: list[str | None] = []

    for escaped, quoted, plain in FORMAT_TOKEN_PATTERN.findall(number_format):
        if escaped or quoted:
            tokens.append(escaped or quoted)
        elif plain == "0":
            tokens.append(None)
        elif plain in CODE_LITERALS:
            tokens.append(plain)
        elif plain:
            return None

    return tokens if tokens.count(None) > 1 else None


def format_number(value: int | float, number_format: str) -> str:
    section = CONDITION_OR_COLOR_PATTERN.sub("", number_format.split(";")[0])
    section = CURRENCY_LOCALE_PATTERN.sub(r"\1", section)
    digits = NUMBER_FORMAT_PATTERN.search(section)

    if digits is None or "E+" in section or "?" in section:
        return format_general_number(value)

    is_percent = "%" in section
    decimals = len(digits.group(1) or "")
    amount = f"{abs(value) * (100 if is_percent else 1):,.{decimals}f}"

    if "," not in digits.group(0):
        amount = amount.replace(",", "")

    currency = CURRENCY_PATTERN.search(section)
    sign = "-" if value < 0 and re.search(r"[1-9]", amount) else ""
    prefix = f"{currency.group(0)} " if currency else ""

    return f"{sign}{prefix}{to_brazilian_separators(amount)}{'%' if is_percent else ''}"


def format_general_number(value: int | float) -> str:
    return str(normalize_number(value)).removesuffix(".0").replace(".", ",")


def to_brazilian_separators(amount: str) -> str:
    return amount.translate(str.maketrans(",.", ".,"))
