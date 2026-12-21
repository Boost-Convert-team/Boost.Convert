from docx import Document
from docx.enum.text import WD_BREAK

from Blueprints.services.convertions_services.documents.pdf_ocr import read_document_text_with_ocr


def convert_pdf_ocr_docx(input_path, output_path, options=None):
    pages_text = read_document_text_with_ocr(input_path, options)
    document = Document()

    for page_number, page_text in enumerate(pages_text, start=1):
        if page_number > 1:
            document.add_paragraph().add_run().add_break(WD_BREAK.PAGE)

        for line in page_text.splitlines():
            document.add_paragraph(line.rstrip())

    document.save(output_path)
