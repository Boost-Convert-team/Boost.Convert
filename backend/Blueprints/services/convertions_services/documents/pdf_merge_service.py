import os

import pymupdf

from Blueprints.services.convertions_services.documents.pdf_document import choose_garbage_level, open_pdf
from Blueprints.services.convertions_services.documents.pdf_outline import set_outline, shift_outline
from Blueprints.services.convertions_services.documents.pdf_process import BYTES_PER_MB, in_own_process


MAX_MERGED_OBJECTS = 15_000


@in_own_process(above_bytes=2 * BYTES_PER_MB)
def convert_pdf_merge(input_path, output_path, options=None):
    pdf_paths = [
        os.path.join(input_path, filename)
        for filename in sorted(os.listdir(input_path))
        if filename.lower().endswith(".pdf") and is_input_file(os.path.join(input_path, filename), output_path)
    ]

    if not pdf_paths:
        raise ValueError("Envie pelo menos dois PDFs para juntar.")

    outline = []

    with pymupdf.open() as merged_pdf:
        for position, path in enumerate(pdf_paths, start=1):
            with open_listed_pdf(path, position) as source_pdf:
                outline += shift_outline(source_pdf.get_toc(), merged_pdf.page_count)
                merged_pdf.insert_pdf(source_pdf)

        set_outline(merged_pdf, outline)
        merged_pdf.save(output_path, garbage=choose_garbage_level(merged_pdf, MAX_MERGED_OBJECTS), deflate=True)


def is_input_file(path: str, output_path: str) -> bool:
    return os.path.isfile(path) and os.path.abspath(path) != os.path.abspath(output_path)


def open_listed_pdf(path: str, position: int) -> pymupdf.Document:
    try:
        return open_pdf(path)
    except ValueError as exc:
        raise ValueError(f"Problema no {position}º arquivo da lista. {exc}") from exc
