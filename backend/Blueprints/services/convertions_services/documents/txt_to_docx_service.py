from collections.abc import Iterable
from xml.sax.saxutils import escape

from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls

from Blueprints.services.convertions_services.documents.text_encoding_preservation import (
    read_utf8_lines_preserving_text,
)


def convert_txt_docx(input_path, output_path):
    lines = read_utf8_lines_preserving_text(input_path)
    document = Document()
    paragraphs = parse_xml(f"<w:body {nsdecls('w')}>{build_paragraphs_xml(lines)}</w:body>")
    document.element.body[:0] = list(paragraphs)
    document.save(output_path)


def build_paragraphs_xml(lines: Iterable[str]) -> str:
    return "".join(f"<w:p>{build_run_xml(line.rstrip())}</w:p>" for line in lines)


def build_run_xml(line: str) -> str:
    if not line:
        return ""

    text = "<w:tab/>".join(
        f'<w:t xml:space="preserve">{escape(part)}</w:t>' if part else ""
        for part in line.split("\t")
    )

    return f"<w:r>{text}</w:r>"
