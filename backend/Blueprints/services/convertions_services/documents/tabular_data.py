import csv
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from io import StringIO

from Blueprints.services.convertions_services.documents.text_encoding_preservation import (
    TextPath,
    read_utf8_lines_preserving_text,
)


CSV_DELIMITERS = ",;\t|"
CSV_SAMPLE_LINES = 50
MAX_CSV_FIELD_CHARS = 2**31 - 1
INTEGER_PATTERN = re.compile(r"^-?(0|[1-9]\d{0,10})$")
DECIMAL_PATTERN = re.compile(r"^-?(0|[1-9]\d{0,11})\.\d{1,10}$")
AMBIGUOUS_THOUSANDS_PATTERN = re.compile(r"^-?[1-9]\d{0,2}\.\d{3}$")
BRAZILIAN_DECIMAL_PATTERN = re.compile(r"^-?(0|[1-9]\d{0,2}(\.\d{3})+|[1-9]\d{0,11}),\d{1,10}$")
BRAZILIAN_MONEY_PATTERN = re.compile(r"^(-?)R\$\s?(-?(?:0|[1-9]\d{0,2}(?:\.\d{3})+|[1-9]\d{0,11}),\d{2})$")
PADDED_CODE_PATTERN = re.compile(r"^-?0\d+$")
EXECUTABLE_TEXT_PATTERN = re.compile(r"^=|^[+\-@].*\|.*!")
BRAZILIAN_MONEY_FORMAT = '"R$" #,##0.00'


@dataclass(frozen=True)
class FormattedNumber:
    value: float
    number_format: str


@dataclass(frozen=True)
class SheetTable:
    name: str
    rows: Sequence[Sequence[object]]


def read_csv_table(input_path: TextPath) -> list[list[object]]:
    text = "".join(read_utf8_lines_preserving_text(input_path))
    csv.field_size_limit(MAX_CSV_FIELD_CHARS)
    delimiter = detect_csv_delimiter(text)
    rows = list(csv.reader(StringIO(text, newline=""), delimiter=delimiter))

    while rows and not any(rows[-1]):
        rows.pop()

    if not rows:
        raise ValueError("O arquivo CSV está vazio.")

    return to_spreadsheet_rows(rows, uses_decimal_comma=delimiter != ",")


def detect_csv_delimiter(text: str) -> str:
    return max(CSV_DELIMITERS, key=lambda delimiter: score_delimiter(text, delimiter))


def score_delimiter(text: str, delimiter: str) -> tuple[int, int]:
    rows = []

    for row in csv.reader(StringIO(text, newline=""), delimiter=delimiter):
        if row:
            rows.append(len(row))

        if len(rows) == CSV_SAMPLE_LINES:
            break

    if not rows:
        return 0, 0

    column_count = max(set(rows), key=lambda count: (rows.count(count), count))

    if column_count == 1:
        return 0, 0

    return rows.count(column_count), column_count


def to_spreadsheet_rows(
    rows: Sequence[Sequence[str]],
    uses_decimal_comma: bool = True,
) -> list[list[object]]:
    header, *body = rows
    column_count = max(len(row) for row in rows)
    text_columns = {
        index
        for index in range(column_count)
        if any(index < len(row) and PADDED_CODE_PATTERN.match(row[index].strip()) for row in body)
    }

    return [
        list(header),
        *(
            [
                value if index in text_columns else to_spreadsheet_value(value, uses_decimal_comma)
                for index, value in enumerate(row)
            ]
            for row in body
        ),
    ]


def to_spreadsheet_value(value: object, uses_decimal_comma: bool = False) -> object:
    if not isinstance(value, str) or not value:
        return value

    if INTEGER_PATTERN.match(value):
        return int(value)

    if uses_decimal_comma and AMBIGUOUS_THOUSANDS_PATTERN.match(value):
        return value

    if DECIMAL_PATTERN.match(value):
        return float(value)

    if uses_decimal_comma and BRAZILIAN_DECIMAL_PATTERN.match(value):
        return FormattedNumber(parse_brazilian_number(value), get_brazilian_format(value))

    money = BRAZILIAN_MONEY_PATTERN.match(value)

    if money:
        return FormattedNumber(parse_brazilian_number("".join(money.groups())), BRAZILIAN_MONEY_FORMAT)

    return value


def parse_brazilian_number(value: str) -> float:
    return float(value.replace(".", "").replace(",", "."))


def get_brazilian_format(value: str) -> str:
    integer_part, decimals = value.split(",")
    integer_format = "#,##0" if "." in integer_part else "0"

    return f"{integer_format}.{'0' * len(decimals)}"


def write_csv(output_path: TextPath, rows: Iterable[Sequence[object]], separator: str = ",") -> None:
    with open(output_path, "w", newline="", encoding="utf-8-sig") as file:
        csv.writer(file, delimiter=separator).writerows(
            [to_csv_value(value, separator) for value in row]
            for row in rows
        )


def to_csv_value(value: object, separator: str) -> object:
    if isinstance(value, float) and separator == ";":
        return str(value).replace(".", ",")

    return neutralize_formula(value)


def neutralize_formula(value: object) -> object:
    if isinstance(value, str) and EXECUTABLE_TEXT_PATTERN.match(value):
        return f"'{value}"

    return value
