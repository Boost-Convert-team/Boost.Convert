from Blueprints.services.convertions_services.documents.pdf_document import choose_garbage_level, open_pdf
from Blueprints.services.convertions_services.documents.pdf_ocr import (
    add_invisible_text_layer,
    ensure_ocr_page_limit,
    get_ocr_language,
    page_needs_ocr,
    recognize_page,
)
from Blueprints.services.convertions_services.documents.pdf_process import in_ocr_process


@in_ocr_process
def convert_pdf_ocr(input_path, output_path, options=None):
    language = get_ocr_language(options)

    with open_pdf(input_path) as document:
        ensure_ocr_page_limit(document)

        for page in document:
            if not page_needs_ocr(page):
                continue

            recognized = recognize_page(page, language)

            if recognized is not None:
                add_invisible_text_layer(page, recognized)

        document.save(output_path, garbage=choose_garbage_level(document), deflate=True)
