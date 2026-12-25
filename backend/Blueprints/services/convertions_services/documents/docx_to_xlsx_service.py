from Blueprints.services.convertions_services.documents.docx_content import DocxContent, DocxTable
from Blueprints.services.convertions_services.documents.spreadsheet_writer import write_workbook
from Blueprints.services.convertions_services.documents.tabular_data import SheetTable, to_spreadsheet_rows


TEXT_SHEET_NAME = "Texto"


def convert_docx_xlsx(input_path, output_path):
    blocks = list(DocxContent(input_path).iter_blocks())
    tables = [block for block in blocks if isinstance(block, DocxTable) and block.rows]
    paragraphs = [block for block in blocks if isinstance(block, str) and block.strip()]
    sheets = [
        SheetTable(f"Tabela {number}", to_spreadsheet_rows(table.rows))
        for number, table in enumerate(tables, start=1)
    ]

    if paragraphs or not sheets:
        sheets.append(SheetTable(TEXT_SHEET_NAME, [["texto"], *([paragraph] for paragraph in paragraphs)]))

    write_workbook(output_path, sheets)
