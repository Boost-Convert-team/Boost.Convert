from collections.abc import Sequence
from xml.sax.saxutils import escape

from docx import Document
from docx.enum.section import WD_ORIENT
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE

from Blueprints.services.convertions_services.documents.spreadsheet_formats import to_display_text
from Blueprints.services.convertions_services.documents.spreadsheet_reader import read_workbook_tables


MAX_PORTRAIT_COLUMNS = 6
TABLE_BORDERS = "".join(
    f'<w:{side} w:val="single" w:sz="4" w:space="0" w:color="auto"/>'
    for side in ("top", "left", "bottom", "right", "insideH", "insideV")
)


def convert_excel_docx(input_path, output_path):
    tables = read_workbook_tables(input_path, to_display_text)
    document = Document()

    if max(len(table.rows[0]) for table in tables) > MAX_PORTRAIT_COLUMNS:
        set_landscape(document.sections[0])

    for table in tables:
        if len(tables) > 1:
            document.add_heading(ILLEGAL_CHARACTERS_RE.sub("", table.name), level=1)

        spacer = document.add_paragraph()
        spacer._p.addprevious(parse_xml(build_table_xml(table.rows)))

    document.save(output_path)


def set_landscape(section) -> None:
    section.orientation = WD_ORIENT.LANDSCAPE
    section.page_width, section.page_height = section.page_height, section.page_width


def build_table_xml(rows: Sequence[Sequence[str]]) -> str:
    grid = "<w:gridCol/>" * len(rows[0])
    header, *body = rows

    return (
        f'<w:tbl {nsdecls("w")}><w:tblPr><w:tblW w:w="0" w:type="auto"/>'
        f"<w:tblBorders>{TABLE_BORDERS}</w:tblBorders></w:tblPr><w:tblGrid>{grid}</w:tblGrid>"
        f'<w:tr><w:trPr><w:tblHeader/></w:trPr>{build_cells_xml(header, "<w:rPr><w:b/></w:rPr>")}</w:tr>'
        + "".join(f"<w:tr>{build_cells_xml(row)}</w:tr>" for row in body)
        + "</w:tbl>"
    )


def build_cells_xml(values: Sequence[str | None], run_properties: str = "") -> str:
    return "".join(
        '<w:tc><w:tcPr><w:tcW w:w="0" w:type="auto"/></w:tcPr><w:p>'
        f"{build_run_xml(value, run_properties)}</w:p></w:tc>"
        for value in values
    )


def build_run_xml(value: str | None, run_properties: str) -> str:
    if not value:
        return ""

    lines = escape(ILLEGAL_CHARACTERS_RE.sub("", value)).splitlines()
    text = "<w:br/>".join(f'<w:t xml:space="preserve">{line}</w:t>' for line in lines)

    return f"<w:r>{run_properties}{text}</w:r>"
