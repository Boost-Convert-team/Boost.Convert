import functools
import math
import os
import re
import threading
import zipfile
from collections import Counter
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
from Blueprints.services.convertions_services.naming.name_words import NameWords
from Blueprints.services.convertions_services.naming.output_names import get_page_filename


TEXTLESS_PAGE_NOTICE = (
    "[Página {number}: sem texto que possa ser extraído. "
    "Use a ferramenta de OCR para PDF escaneado.]"
)
SCANNED_PDF_MESSAGE = (
    "Este PDF é uma digitalização (imagem) e não tem texto para extrair. "
    "Use a ferramenta de OCR para PDF escaneado."
)
UNREADABLE_TEXT_MESSAGE = (
    "O texto deste PDF usa uma fonte que não permite copiar as letras. "
    "Use a ferramenta de OCR para PDF escaneado."
)
TEXTLESS_PDF_MESSAGE = "Este PDF não tem texto para extrair."

HIDDEN_TEXT_TYPE = 3
UNREADABLE_CHARACTER = "\ufffd"
MAX_UNREADABLE_RATIO = 0.3
MAX_PAGE_PIXELS = 24_000_000
SMALL_PDF_BYTES = 100 * 1024
MEDIUM_PDF_BYTES = 1024 * 1024
MIN_DOMINANT_TEXT_RATIO = 0.7
LONG_CONVERSION_TIMEOUT_SECONDS = 1800
ILLEGAL_XML_CHARACTERS = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\ud800-\udfff\ufffe\uffff]")

long_conversion_slots = threading.BoundedSemaphore(2)


def in_long_process(above_bytes: int = SMALL_PDF_BYTES) -> Callable:
    def decorate(convert_function: Callable) -> Callable:
        @functools.wraps(convert_function)
        def convert(input_path, output_path, options=None) -> None:
            if get_input_size(input_path) <= above_bytes:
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

    return decorate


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


def straighten_page(page: pymupdf.Page) -> None:
    characters_by_angle: Counter[int] = Counter()

    for block in page.get_text("dict", flags=pymupdf.TEXT_PRESERVE_WHITESPACE)["blocks"]:
        for line in block["lines"]:
            horizontal, vertical = line["dir"]
            angle = round(math.degrees(math.atan2(vertical, horizontal)))
            characters_by_angle[angle % 360] += sum(len(span["text"]) for span in line["spans"])

    if not characters_by_angle:
        return

    angle, count = characters_by_angle.most_common(1)[0]
    upright_rotation = -angle % 360
    is_dominant = count >= MIN_DOMINANT_TEXT_RATIO * characters_by_angle.total()
    if is_dominant and angle % 90 == 0 and upright_rotation != page.rotation:
        page.set_rotation(upright_rotation)


def has_unreadable_text(page: pymupdf.Page) -> bool:
    text = "".join(page.get_text(flags=pymupdf.TEXT_MEDIABOX_CLIP).split())
    return text.count(UNREADABLE_CHARACTER) > MAX_UNREADABLE_RATIO * len(text)


def ensure_extractable_text(document: pymupdf.Document, has_text: bool) -> None:
    if has_text:
        return

    if any(has_unreadable_text(page) for page in document):
        raise ValueError(UNREADABLE_TEXT_MESSAGE)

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
    pixmap = page.get_pixmap(matrix=pymupdf.Matrix(safe_zoom, safe_zoom), alpha=False)
    dpi = max(1, round(72 * safe_zoom))
    pixmap.set_dpi(dpi, dpi)
    pymupdf.TOOLS.store_shrink(100)

    return pixmap


def save_page_images(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    encode: Callable[[pymupdf.Pixmap], bytes],
    extension: str,
    document_name: str,
    words: NameWords,
) -> None:
    with open_pdf(input_path) as document:
        with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_STORED) as archive:
            for page_number, page in enumerate(document, start=1):
                name = get_page_filename(document_name, page_number, document.page_count, extension, words)
                archive.writestr(name, encode(render_page(page)))
