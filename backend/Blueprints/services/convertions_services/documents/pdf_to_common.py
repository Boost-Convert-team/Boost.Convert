import functools
import re
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager

import pymupdf

from Blueprints.services.convertions_services.conversion_rules.conversion_option_values import (
    get_pdf_render_zoom,
)
from Blueprints.services.convertions_services.documents.pdf_document import open_pdf
from Blueprints.services.convertions_services.documents.pdf_process import (
    convert_with_clear_errors,
    get_input_size,
    run_worker,
)


SCANNED_PDF_MESSAGE = (
    "Este PDF é uma digitalização (imagem) e não tem texto para extrair. "
    "Use a ferramenta de OCR para PDF escaneado."
)
TEXTLESS_PDF_MESSAGE = "Este PDF não tem texto para extrair."

MAX_PAGE_PIXELS = 24_000_000
SMALL_PDF_BYTES = 100 * 1024
LONG_CONVERSION_TIMEOUT_SECONDS = 1800
ILLEGAL_XML_CHARACTERS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")

long_conversion_slots = threading.BoundedSemaphore(2)


def in_long_process(convert_function: Callable) -> Callable:
    @functools.wraps(convert_function)
    def convert(input_path, output_path, options=None) -> None:
        if get_input_size(input_path) <= SMALL_PDF_BYTES:
            convert_with_clear_errors(convert_function, input_path, output_path, options)
            return

        with long_conversion_slots:
            run_worker(
                convert_function,
                input_path,
                output_path,
                options,
                LONG_CONVERSION_TIMEOUT_SECONDS,
            )

    return convert


@contextmanager
def open_pdf_with_visible_content(
    input_path,
    prepare: Callable[[pymupdf.Document], None] | None = None,
) -> Iterator[pymupdf.Document]:
    with open_pdf(input_path) as document:
        if document.is_form_pdf or document.has_annots():
            if prepare is not None:
                prepare(document)
            document.bake()

        yield document


def ensure_extractable_text(document: pymupdf.Document, has_text: bool) -> None:
    if has_text:
        return

    if any(page.get_images() for page in document):
        raise ValueError(SCANNED_PDF_MESSAGE)

    raise ValueError(TEXTLESS_PDF_MESSAGE)


def remove_illegal_xml_characters(text: str) -> str:
    return ILLEGAL_XML_CHARACTERS.sub("", text)


def limit_page_zoom(page: pymupdf.Page, zoom: float) -> float:
    pixels = page.rect.width * page.rect.height * zoom * zoom
    if pixels <= MAX_PAGE_PIXELS:
        return zoom

    return zoom * (MAX_PAGE_PIXELS / pixels) ** 0.5


def render_page(page: pymupdf.Page, zoom: float | None = None) -> pymupdf.Pixmap:
    safe_zoom = limit_page_zoom(page, zoom or get_pdf_render_zoom())
    return page.get_pixmap(matrix=pymupdf.Matrix(safe_zoom, safe_zoom), alpha=False)
