import re
from collections.abc import Iterable, Sequence
from itertools import islice
from os import PathLike

from openpyxl import Workbook
from openpyxl.cell import WriteOnlyCell
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE, Cell
from openpyxl.styles import Font
from openpyxl.utils import get_column_letter

from Blueprints.services.convertions_services.documents.tabular_data import FormattedNumber, SheetTable


MAX_SHEET_ROWS = 1_048_576
MAX_SHEET_COLUMNS = 16_384
MAX_CELL_CHARS = 32_767
MAX_SHEET_NAME_CHARS = 31
FORBIDDEN_SHEET_NAME_CHARACTERS = re.compile(r"[\[\]:*?/\\]")
WIDTH_SAMPLE_ROWS = 200
MIN_COLUMN_WIDTH = 9
MAX_COLUMN_WIDTH = 60
HEADER_FONT = Font(bold=True)


def write_workbook(output_path: str | PathLike[str], tables: Iterable[SheetTable]) -> None:
    workbook = Workbook(write_only=True)
    used_names: set[str] = set()

    for table in tables:
        write_sheet(workbook, table, get_unique_sheet_name(table.name, used_names))

    workbook.save(output_path)


def write_sheet(workbook: Workbook, table: SheetTable, name: str) -> None:
    ensure_sheet_limits(table.rows)
    sheet = workbook.create_sheet(name)

    for index, width in enumerate(get_column_widths(table.rows), start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width

    for row_index, row in enumerate(table.rows):
        cells = [build_cell(sheet, value) for value in row]

        if row_index == 0:
            cells = [make_bold(sheet, cell) for cell in cells]

        sheet.append(cells)


def ensure_sheet_limits(rows: Sequence[Sequence[object]]) -> None:
    if len(rows) > MAX_SHEET_ROWS:
        raise ValueError("O arquivo tem mais linhas do que o Excel aceita em uma planilha (1.048.576).")

    if any(len(row) > MAX_SHEET_COLUMNS for row in rows):
        raise ValueError("O arquivo tem mais colunas do que o Excel aceita em uma planilha (16.384).")

    if any(isinstance(value, str) and len(value) > MAX_CELL_CHARS for row in rows for value in row):
        raise ValueError("O arquivo tem um texto maior do que o Excel aceita em uma célula (32.767 caracteres).")


def build_cell(sheet, value: object) -> object:
    if isinstance(value, FormattedNumber):
        cell = WriteOnlyCell(sheet, value.value)
        cell.number_format = value.number_format
        return cell

    if not isinstance(value, str):
        return value

    value = ILLEGAL_CHARACTERS_RE.sub("", value)

    if not value.startswith("="):
        return value or None

    cell = WriteOnlyCell(sheet, value)
    cell.data_type = "s"

    return cell


def make_bold(sheet, value: object) -> Cell:
    cell = value if isinstance(value, Cell) else WriteOnlyCell(sheet, value)
    cell.font = HEADER_FONT

    return cell


def get_column_widths(rows: Sequence[Sequence[object]]) -> list[int]:
    widths: list[int] = []

    for row in islice(rows, WIDTH_SAMPLE_ROWS):
        widths.extend([MIN_COLUMN_WIDTH] * (len(row) - len(widths)))

        for index, value in enumerate(row):
            widths[index] = max(widths[index], min(MAX_COLUMN_WIDTH, get_text_width(value)))

    return widths


def get_text_width(value: object) -> int:
    if value is None:
        return 0

    text = str(value.value) if isinstance(value, FormattedNumber) else str(value)

    return max(map(len, text.splitlines()), default=0) + 2


def get_unique_sheet_name(name: str, used_names: set[str]) -> str:
    base_name = FORBIDDEN_SHEET_NAME_CHARACTERS.sub(" ", ILLEGAL_CHARACTERS_RE.sub("", name)).strip(" '")
    base_name = base_name[:MAX_SHEET_NAME_CHARS] or "Planilha"
    unique_name = base_name
    number = 2

    while unique_name.lower() in used_names:
        suffix = f" ({number})"
        unique_name = base_name[: MAX_SHEET_NAME_CHARS - len(suffix)] + suffix
        number += 1

    used_names.add(unique_name.lower())

    return unique_name
