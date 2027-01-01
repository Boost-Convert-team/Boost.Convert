import re
from dataclasses import dataclass

import pymupdf


@dataclass(frozen=True)
class PdfaLevel:
    part: int
    conformance: str


NOT_PDFA_MESSAGE = (
    "Este PDF tem conteúdo que não pode ser guardado em PDF/A. "
    "Imprima o arquivo como um novo PDF e tente de novo."
)
LOST_CONTENT_MESSAGE = (
    "Parte deste PDF não pôde ser lida e ficaria de fora. "
    "Imprima o arquivo como um novo PDF e tente de novo."
)
NOT_PDFA_WARNING = re.compile(r"reverting to normal|cannot be guaranteed|may not conform|aborting conversion")
LOST_CONTENT_WARNING = re.compile(
    r"Output may be incorrect|error executing PDF token|jbig2dec (?:FATAL ERROR decoding image|WARNING failed to decode)"
)
MISSING_GLYPH_ID = 0
INVISIBLE_TEXT = 3


def ensure_clean_conversion(warnings: str) -> None:
    if LOST_CONTENT_WARNING.search(warnings):
        raise ValueError(LOST_CONTENT_MESSAGE)

    if NOT_PDFA_WARNING.search(warnings):
        raise ValueError(NOT_PDFA_MESSAGE)


def ensure_pdfa(document: pymupdf.Document, level: PdfaLevel, page_count: int) -> None:
    if document.page_count != page_count:
        raise ValueError(LOST_CONTENT_MESSAGE)

    if not is_marked_as_pdfa(document, level) or has_unnamed_inks(document) or has_missing_glyphs(document):
        raise ValueError(NOT_PDFA_MESSAGE)


def is_marked_as_pdfa(document: pymupdf.Document, level: PdfaLevel) -> bool:
    metadata = document.get_xml_metadata()
    intents_kind, _intents = document.xref_get_key(document.pdf_catalog(), "OutputIntents")

    return (
        intents_kind != "null"
        and has_metadata_value(metadata, "part", str(level.part))
        and has_metadata_value(metadata, "conformance", level.conformance)
    )


def has_metadata_value(metadata: str, name: str, value: str) -> bool:
    return re.search(rf"""pdfaid:{name}(?:>|=["']){value}\b""", metadata) is not None


def has_unnamed_inks(document: pymupdf.Document) -> bool:
    return any(
        "/DeviceN" in definition and "/Colorants" not in definition
        for definition in (document.xref_object(xref, compressed=True) for xref in range(1, document.xref_length()))
    )


def has_missing_glyphs(document: pymupdf.Document) -> bool:
    return any(
        glyph_id == MISSING_GLYPH_ID
        for page in document
        for span in page.get_texttrace()
        if span["type"] != INVISIBLE_TEXT
        for _character, glyph_id, *_position in span["chars"]
    )
