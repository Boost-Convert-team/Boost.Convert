import logging
import math
import os
import re
import zipfile
from collections.abc import Iterator
from pathlib import Path

from lxml import etree
from openpyxl.utils import column_index_from_string


SHEET_PATH_PATTERN = re.compile(r"^xl/worksheets/[^/]+\.xml$")
FILLED_CELL_PATTERN = re.compile(rb'<c r="([A-Z]{1,3})\d+"[^>]*[^/]>')
SPREADSHEET_NAMESPACE = "http://schemas.openxmlformats.org/spreadsheetml/2006/main"
SHEET_DATA_START = b"<sheetData"
SHEET_DATA_END = b"</sheetData>"
PRINT_AREA_NAME = b"_xlnm.Print_Area"

POINTS_PER_CHARACTER = 5.25
POINTS_PER_INCH = 72
DEFAULT_COLUMN_CHARACTERS = 9.14
DEFAULT_MARGIN_INCHES = 0.7
A4_SHORT_SIDE = 595
A4_LONG_SIDE = 842
MIN_READABLE_SCALE = 0.5
LAST_COLUMN = 16384

ELEMENTS_BEFORE_PAGE_SETUP = {
    "sheetCalcPr",
    "sheetProtection",
    "protectedRanges",
    "scenarios",
    "autoFilter",
    "sortState",
    "dataConsolidate",
    "customSheetViews",
    "mergeCells",
    "phoneticPr",
    "conditionalFormatting",
    "dataValidations",
    "hyperlinks",
    "printOptions",
    "pageMargins",
}


logger = logging.getLogger(__name__)


def get_fitted_workbook(workbook_path: str | os.PathLike[str], temp_dir: str) -> Path | None:
    fitted_path = Path(temp_dir) / "planilha-ajustada.xlsx"

    try:
        return fitted_path if fit_wide_sheets(workbook_path, fitted_path) else None
    except (KeyError, OSError, ValueError, zipfile.BadZipFile, etree.XMLSyntaxError):
        logger.warning("Ajuste de largura da planilha ignorado.", exc_info=True)
        return None


def fit_wide_sheets(input_path: str | os.PathLike[str], output_path: str | os.PathLike[str]) -> bool:
    fitted_sheets = {}

    with zipfile.ZipFile(input_path) as source:
        if PRINT_AREA_NAME in source.read("xl/workbook.xml"):
            return False

        for name in source.namelist():
            if not SHEET_PATH_PATTERN.match(name):
                continue

            fitted = fit_wide_sheet(source.read(name))

            if fitted is not None:
                fitted_sheets[name] = fitted

        if not fitted_sheets:
            return False

        copy_archive(source, Path(output_path), fitted_sheets)

    return True


def copy_archive(source: zipfile.ZipFile, output_path: Path, replacements: dict[str, bytes]) -> None:
    with zipfile.ZipFile(output_path, "w", zipfile.ZIP_DEFLATED, compresslevel=1) as target:
        for name in source.namelist():
            target.writestr(name, replacements.get(name) or source.read(name))


def fit_wide_sheet(data: bytes) -> bytes | None:
    data_start = data.find(SHEET_DATA_START)
    data_end = data.rfind(SHEET_DATA_END)

    if data_start < 0 or data_end < 0:
        return None

    column_count = count_filled_columns(data)
    skeleton = etree.fromstring(data[:data_start] + b"<sheetData>" + data[data_end:], build_xml_parser())

    if not column_count or has_print_layout(skeleton):
        return None

    content_width = get_content_width(skeleton, column_count)
    margins = get_horizontal_margins(skeleton)

    if content_width <= A4_SHORT_SIDE - margins:
        return None

    pages_wide = get_pages_wide(content_width, A4_LONG_SIDE - margins)
    set_landscape_fit(skeleton, pages_wide)

    return restore_sheet_data(skeleton, data[data_start:data_end + len(SHEET_DATA_END)])


def build_xml_parser() -> etree.XMLParser:
    return etree.XMLParser(resolve_entities=False, no_network=True)


def count_filled_columns(data: bytes) -> int:
    letters = set(FILLED_CELL_PATTERN.findall(data))

    return max((column_index_from_string(letter.decode("ascii")) for letter in letters), default=0)


def has_print_layout(sheet: etree._Element) -> bool:
    page_properties = sheet.find(f"{tag('sheetPr')}/{tag('pageSetUpPr')}")

    if page_properties is not None and page_properties.get("fitToPage") in {"1", "true"}:
        return True

    page_setup = sheet.find(tag("pageSetup"))

    if page_setup is not None and page_setup.get("scale", "100") != "100":
        return True

    return sheet.find(tag("colBreaks")) is not None


def get_content_width(sheet: etree._Element, column_count: int) -> float:
    widths = dict(iter_custom_widths(sheet, column_count))
    default_width = get_default_width(sheet)

    return sum(
        widths.get(column, default_width) * POINTS_PER_CHARACTER
        for column in range(1, column_count + 1)
    )


def iter_custom_widths(sheet: etree._Element, column_count: int) -> Iterator[tuple[int, float]]:
    for column in sheet.iterfind(f"{tag('cols')}/{tag('col')}"):
        first = int(column.get("min", "1"))
        last = min(int(column.get("max", str(LAST_COLUMN))), column_count)
        is_hidden = column.get("hidden") in {"1", "true"}
        width = 0 if is_hidden else float(column.get("width", DEFAULT_COLUMN_CHARACTERS))

        yield from ((index, width) for index in range(first, last + 1))


def get_default_width(sheet: etree._Element) -> float:
    sheet_format = sheet.find(tag("sheetFormatPr"))

    if sheet_format is None:
        return DEFAULT_COLUMN_CHARACTERS

    return float(sheet_format.get("defaultColWidth", DEFAULT_COLUMN_CHARACTERS))


def get_horizontal_margins(sheet: etree._Element) -> float:
    margins = sheet.find(tag("pageMargins"))

    if margins is None:
        return DEFAULT_MARGIN_INCHES * 2 * POINTS_PER_INCH

    return sum(
        float(margins.get(side, DEFAULT_MARGIN_INCHES)) * POINTS_PER_INCH
        for side in ("left", "right")
    )


def get_pages_wide(content_width: float, printable_width: float) -> int:
    return max(1, math.ceil(content_width * MIN_READABLE_SCALE / printable_width))


def set_landscape_fit(sheet: etree._Element, pages_wide: int) -> None:
    sheet_properties = sheet.find(tag("sheetPr"))

    if sheet_properties is None:
        sheet_properties = etree.Element(tag("sheetPr"))
        sheet.insert(0, sheet_properties)

    page_properties = sheet_properties.find(tag("pageSetUpPr"))

    if page_properties is None:
        page_properties = etree.SubElement(sheet_properties, tag("pageSetUpPr"))

    page_properties.set("fitToPage", "1")
    page_setup = get_or_add_page_setup(sheet)
    page_setup.set("orientation", "landscape")
    page_setup.set("fitToWidth", str(pages_wide))
    page_setup.set("fitToHeight", "0")
    page_setup.attrib.pop("scale", None)


def get_or_add_page_setup(sheet: etree._Element) -> etree._Element:
    page_setup = sheet.find(tag("pageSetup"))

    if page_setup is not None:
        return page_setup

    page_setup = etree.Element(tag("pageSetup"), paperSize="9")
    position = list(sheet).index(sheet.find(tag("sheetData"))) + 1

    while position < len(sheet) and etree.QName(sheet[position]).localname in ELEMENTS_BEFORE_PAGE_SETUP:
        position += 1

    sheet.insert(position, page_setup)

    return page_setup


def restore_sheet_data(skeleton: etree._Element, sheet_data: bytes) -> bytes:
    xml = etree.tostring(skeleton, xml_declaration=True, encoding="UTF-8", standalone=True)

    return re.sub(rb"<sheetData\s*/>|<sheetData>\s*</sheetData>", lambda _match: sheet_data, xml, count=1)


def tag(name: str) -> str:
    return f"{{{SPREADSHEET_NAMESPACE}}}{name}"
