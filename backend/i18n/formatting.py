from datetime import date

from i18n.request_language import current_language


def format_date(value: date) -> str:
    return current_language().date_format.format(value)


def format_short_date(value: date) -> str:
    return current_language().short_date_format.format(value)


def format_decimal(value: str) -> str:
    return value.replace(".", current_language().decimal_separator)
