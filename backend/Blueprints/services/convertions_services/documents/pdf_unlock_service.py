import pymupdf

from Blueprints.services.convertions_services.documents.pdf_document import (
    choose_garbage_level,
    ensure_every_page,
    open_any_pdf,
)
from Blueprints.services.convertions_services.documents.pdf_process import in_own_process


@in_own_process()
def convert_pdf_unlock(input_path, output_path, options=None):
    password = (options or {}).get("pdf_password", "").strip()

    with open_any_pdf(input_path) as document:
        if document.needs_pass:
            unlock(document, password)

        ensure_every_page(document)
        document.save(
            output_path,
            garbage=choose_garbage_level(document),
            deflate=True,
            encryption=pymupdf.PDF_ENCRYPT_NONE,
        )


def unlock(document: pymupdf.Document, password: str) -> None:
    if not password:
        raise ValueError("Informe a senha do PDF.")

    if not document.authenticate(password):
        raise ValueError("Senha do PDF invalida.")
