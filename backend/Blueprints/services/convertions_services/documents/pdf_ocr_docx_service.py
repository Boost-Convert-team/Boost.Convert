import re

import pymupdf
from docx import Document

from Blueprints.services.convertions_services.documents.pdf_ocr import read_document_text
from Blueprints.services.convertions_services.documents.pdf_ocr_txt_service import NO_TEXT_MESSAGE
from Blueprints.services.convertions_services.documents.pdf_paragraphs import read_paragraphs
from Blueprints.services.convertions_services.documents.pdf_process import in_ocr_process


XML_FORBIDDEN_CHARACTERS = re.compile(r"[\x00-\x08\x0b-\x1f\x7f\ufffe\uffff]")


@in_ocr_process
def convert_pdf_ocr_docx(input_path, output_path, options=None):
    pages_text = read_document_text(input_path, options, join_paragraphs)

    if not any(pages_text):
        raise ValueError(NO_TEXT_MESSAGE)

    document = Document()

    for page_index, page_text in enumerate(pages_text):
        for paragraph_index, text in enumerate(page_text.split("\n")):
            paragraph = document.add_paragraph(XML_FORBIDDEN_CHARACTERS.sub("", text))
            paragraph.paragraph_format.page_break_before = page_index > 0 and paragraph_index == 0

    document.save(output_path)


def join_paragraphs(page: pymupdf.Page) -> str:
    return "\n".join(read_paragraphs(page))
