import pymupdf

from Blueprints.services.convertions_services.documents.pdf_ocr import (
    add_invisible_text_layer,
    ensure_ocr_page_limit,
    get_ocr_language,
    page_has_text,
    read_ocr_words,
)


def convert_pdf_ocr(input_path, output_path, options=None):
    language = get_ocr_language(options)

    with pymupdf.open(input_path) as document:
        ensure_ocr_page_limit(document)

        for page in document:
            if page_has_text(page):
                continue

            add_invisible_text_layer(page, read_ocr_words(page, language))

        document.save(output_path, garbage=3, deflate=True)
