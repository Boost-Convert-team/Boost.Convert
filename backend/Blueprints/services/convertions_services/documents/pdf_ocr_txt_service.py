from Blueprints.services.convertions_services.documents.pdf_ocr import read_document_text, read_lines
from Blueprints.services.convertions_services.documents.pdf_process import in_ocr_process


PAGE_SEPARATOR = "\n\n"
NO_TEXT_MESSAGE = "Não encontrei texto para reconhecer neste PDF."


@in_ocr_process
def convert_pdf_ocr_txt(input_path, output_path, options=None):
    pages_text = read_document_text(input_path, options, read_lines)

    if not any(pages_text):
        raise ValueError(NO_TEXT_MESSAGE)

    with open(output_path, "w", encoding="utf-8") as file:
        file.write(PAGE_SEPARATOR.join(pages_text))
