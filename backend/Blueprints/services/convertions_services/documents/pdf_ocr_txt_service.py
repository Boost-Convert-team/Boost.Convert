from Blueprints.services.convertions_services.documents.pdf_ocr import read_document_text_with_ocr


PAGE_SEPARATOR = "\n\n"


def convert_pdf_ocr_txt(input_path, output_path, options=None):
    pages_text = read_document_text_with_ocr(input_path, options)

    with open(output_path, "w", encoding="utf-8") as file:
        file.write(PAGE_SEPARATOR.join(pages_text))
