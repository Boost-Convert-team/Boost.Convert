import os

from Blueprints.services.convertions_services.documents.pdf_process import in_own_process
from Blueprints.services.convertions_services.documents.pdf_to_common import (
    MEDIUM_PDF_BYTES,
    ensure_extractable_text,
    open_pdf_with_visible_content,
)
from Blueprints.services.convertions_services.documents.pdf_to_text_layout import read_page_text


@in_own_process(above_bytes=MEDIUM_PDF_BYTES)
def convert_pdf_txt(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    options: dict | None = None,
) -> None:
    with open_pdf_with_visible_content(input_path) as document:
        pages = [read_page_text(page) for page in document]
        ensure_extractable_text(document, any(page.has_text for page in pages))

    texts = ["\n".join(page.get_lines()) for page in pages]

    with open(output_path, "w", encoding="utf-8") as file:
        file.write("\n\n".join(texts) + "\n")
