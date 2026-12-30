import csv
import os
import re
from collections.abc import Iterator

from Blueprints.services.convertions_services.conversion_rules.conversion_option_values import get_csv_separator
from Blueprints.services.convertions_services.documents.pdf_process import in_own_process
from Blueprints.services.convertions_services.documents.pdf_to_common import (
    SMALL_PDF_BYTES,
    open_pdf_with_visible_content,
)
from Blueprints.services.convertions_services.documents.pdf_to_tables import PdfContent, read_pdf_content


FORMULA_PATTERN = re.compile(r"^=|^[+\-@]\s*\w+[(|]|^[+\-@].*\|.*!")


@in_own_process(above_bytes=SMALL_PDF_BYTES)
def convert_pdf_csv(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    options: dict | None = None,
) -> None:
    with open_pdf_with_visible_content(input_path) as document:
        content = read_pdf_content(document)

    with open(output_path, "w", newline="", encoding="utf-8-sig") as file:
        csv.writer(file, delimiter=get_csv_separator(options)).writerows(
            [neutralize_formula(cell) for cell in row]
            for row in get_csv_rows(content)
        )


def get_csv_rows(content: PdfContent) -> Iterator[list[str]]:
    if not content.tables:
        yield ["pagina", "texto"]
        yield from ([str(page_number), line] for page_number, line in content.text_lines)
        return

    for index, table in enumerate(content.tables):
        if index:
            yield []
        yield from table.rows


def neutralize_formula(text: str) -> str:
    return f"'{text}" if FORMULA_PATTERN.match(text) else text
