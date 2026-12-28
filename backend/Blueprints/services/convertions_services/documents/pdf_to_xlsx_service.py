import os
import re
from collections.abc import Iterable
from datetime import datetime

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from Blueprints.services.convertions_services.documents.pdf_process import in_own_process
from Blueprints.services.convertions_services.documents.pdf_to_common import (
    SMALL_PDF_BYTES,
    open_pdf_with_visible_content,
)
from Blueprints.services.convertions_services.documents.pdf_to_tables import PdfTable, read_pdf_content
from Blueprints.services.convertions_services.naming.name_words import NameWords
from Blueprints.services.convertions_services.naming.output_names import read_name_words


MAX_CELL_CHARACTERS = 32767
MAX_COLUMN_WIDTH = 60
MIN_COLUMN_WIDTH = 8
WIDTH_SAMPLE_ROWS = 200
DATE_FORMAT = "dd/mm/yyyy"
MONEY_FORMAT = '"R$" #,##0.00'
DECIMAL_FORMAT = "#,##0.00"
MONEY_PATTERN = re.compile(r"^(-?)\s?(R\$)?\s?(-?)(\d{1,3}(?:\.\d{3})+|\d{1,12}),(\d{2})$")
INTEGER_PATTERN = re.compile(r"^(?:0|[1-9]\d{0,8})$")
DATE_PATTERN = re.compile(r"^\d{2}/\d{2}/\d{4}$")

TextRow = tuple[object, ...] | list[str]


@in_own_process(above_bytes=SMALL_PDF_BYTES)
def convert_pdf_xlsx(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    options: dict | None = None,
) -> None:
    with open_pdf_with_visible_content(input_path) as document:
        content = read_pdf_content(document)

    words = read_name_words(options)
    workbook = Workbook(write_only=True)

    for index, table in enumerate(content.tables, start=1):
        add_sheet(workbook, get_table_title(index, table, words), table.rows)

    add_sheet(workbook, words.text, [(words.page, words.text.lower()), *content.text_lines])
    workbook.save(output_path)


def get_table_title(index: int, table: PdfTable, words: NameWords) -> str:
    title = f"{words.table} {index} ({words.page_label} {table.page_number}"

    if table.page_number == table.last_page_number:
        return f"{title})"

    return f"{title}-{table.last_page_number})"


def add_sheet(workbook: Workbook, title: str, rows: list[TextRow]) -> None:
    sheet = workbook.create_sheet(title)
    for index, width in enumerate(measure_columns(rows), start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width

    has_header = all(parse_value(value)[0] in (value, None) for value in rows[0])

    for row_index, row in enumerate(rows):
        is_header = has_header and row_index == 0
        sheet.append([create_cell(sheet, value, is_header) for value in row])


def measure_columns(rows: list[TextRow]) -> Iterable[int]:
    for column in zip(*rows[:WIDTH_SAMPLE_ROWS]):
        longest = max(len(str(value)) for value in column)
        yield min(MAX_COLUMN_WIDTH, max(MIN_COLUMN_WIDTH, longest + 2))


def create_cell(sheet, value: object, is_header: bool) -> WriteOnlyCell:
    parsed_value, number_format = (value, None) if is_header else parse_value(value)
    if isinstance(parsed_value, str):
        parsed_value = parsed_value[:MAX_CELL_CHARACTERS]

    cell = WriteOnlyCell(sheet, value=parsed_value)
    if isinstance(parsed_value, str):
        cell.data_type = "s"
    if number_format:
        cell.number_format = number_format
    if is_header:
        cell.font = Font(bold=True)

    return cell


def parse_value(value: object) -> tuple[object, str | None]:
    if not isinstance(value, str):
        return value, None

    if not value:
        return None, None

    if INTEGER_PATTERN.match(value):
        return int(value), None

    if DATE_PATTERN.match(value):
        return parse_date(value)

    money = MONEY_PATTERN.match(value)
    if money is None:
        return value, None

    minus, currency, inner_minus, integer_part, cents = money.groups()
    number = float(f"{integer_part.replace('.', '')}.{cents}")
    is_negative = bool(minus or inner_minus)
    return -number if is_negative else number, MONEY_FORMAT if currency else DECIMAL_FORMAT


def parse_date(value: str) -> tuple[object, str | None]:
    try:
        return datetime.strptime(value, "%d/%m/%Y"), DATE_FORMAT
    except ValueError:
        return value, None
