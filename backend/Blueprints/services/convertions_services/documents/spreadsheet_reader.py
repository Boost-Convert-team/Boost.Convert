import re
import tempfile
import zipfile
from collections.abc import Iterator
from contextlib import contextmanager
from os import PathLike
from pathlib import Path

from openpyxl import load_workbook

from Blueprints.services.convertions_services.documents.libreoffice_service import run_libreoffice_conversion
from Blueprints.services.convertions_services.documents.sheet_page_fit import SHEET_PATH_PATTERN
from Blueprints.services.convertions_services.documents.spreadsheet_formats import (
    CellFormatter,
    is_blank,
)
from Blueprints.services.convertions_services.documents.tabular_data import SheetTable


SpreadsheetPath = str | PathLike[str]

INVALID_OFFICE_FILE_MESSAGE = "Arquivo Office invalido."
UNCALCULATED_FORMULA_PATTERN = re.compile(
    rb'<c (?![^>]*t="str")[^>]*><f(?:[^>]*/>|[^>]*>[^<]*</f>)\s*(?:<v>\s*</v>|<v\s*/>)?\s*</c>'
)


class EmptySpreadsheetError(ValueError):
    def __init__(self) -> None:
        super().__init__("A planilha não tem dados visíveis para converter.")


def read_workbook_tables(input_path: SpreadsheetPath, format_cell: CellFormatter) -> list[SheetTable]:
    with tempfile.TemporaryDirectory(prefix="boost-planilha-") as temp_dir:
        source_path = Path(input_path)

        try:
            needs_calculation = has_uncalculated_formula(source_path)
        except (OSError, zipfile.BadZipFile) as exc:
            raise ValueError(INVALID_OFFICE_FILE_MESSAGE) from exc

        if needs_calculation:
            source_path = rebuild_workbook(source_path, temp_dir)

        try:
            return load_tables(source_path, format_cell)
        except EmptySpreadsheetError:
            raise
        except Exception:
            if source_path != Path(input_path):
                raise

            return load_tables(rebuild_workbook(source_path, temp_dir), format_cell)


def rebuild_workbook(input_path: Path, temp_dir: str) -> Path:
    rebuilt_path = Path(temp_dir) / "recalculada.xlsx"
    run_libreoffice_conversion(input_path, rebuilt_path, "xlsx")

    return rebuilt_path


def has_uncalculated_formula(input_path: Path) -> bool:
    with zipfile.ZipFile(input_path) as archive:
        return any(
            UNCALCULATED_FORMULA_PATTERN.search(archive.read(name))
            for name in archive.namelist()
            if SHEET_PATH_PATTERN.match(name)
        )


def load_tables(input_path: Path, format_cell: CellFormatter) -> list[SheetTable]:
    with open_workbook(input_path) as workbook:
        tables = [
            SheetTable(sheet.title, read_sheet_rows(sheet, format_cell))
            for sheet in workbook.worksheets
            if sheet.sheet_state == "visible"
        ]

    filled_tables = [table for table in tables if table.rows]

    if not filled_tables:
        raise EmptySpreadsheetError

    return filled_tables


@contextmanager
def open_workbook(input_path: Path) -> Iterator:
    workbook = load_workbook(input_path, read_only=True, data_only=True)

    try:
        yield workbook
    finally:
        workbook.close()


def read_sheet_rows(sheet, format_cell: CellFormatter) -> list[list[object]]:
    sheet.reset_dimensions()
    rows = [
        trim_blank_end([format_cell(cell.value, cell.number_format) for cell in row])
        for row in sheet.iter_rows()
    ]

    while rows and not rows[-1]:
        rows.pop()

    first_filled_row = next((index for index, row in enumerate(rows) if row), 0)
    rows = rows[first_filled_row:]
    column_count = max((len(row) for row in rows), default=0)

    return [row + [None] * (column_count - len(row)) for row in rows]


def trim_blank_end(values: list[object]) -> list[object]:
    while values and is_blank(values[-1]):
        values.pop()

    return values
