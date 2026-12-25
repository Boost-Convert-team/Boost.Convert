import pymupdf

from Blueprints.services.convertions_services.documents.pdf_document import choose_garbage_level, open_pdf
from Blueprints.services.convertions_services.documents.pdf_process import in_own_process


MAX_PASSWORD_BYTES = 127


@in_own_process()
def convert_pdf_protect(input_path, output_path, options=None):
    password = (options or {}).get("pdf_password", "").strip()

    if not password:
        raise ValueError("Informe uma senha para proteger o PDF.")

    if len(password.encode()) > MAX_PASSWORD_BYTES:
        raise ValueError(f"A senha do PDF aceita até {MAX_PASSWORD_BYTES} caracteres.")

    with open_pdf(input_path) as document:
        document.save(
            output_path,
            garbage=choose_garbage_level(document),
            deflate=True,
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw=password,
            user_pw=password,
        )
