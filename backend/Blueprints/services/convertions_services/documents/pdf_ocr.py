import re
from dataclasses import dataclass
from typing import Callable

import pymupdf

from Blueprints.services.convertions_services.documents.pdf_document import open_pdf
from Blueprints.services.convertions_services.documents.pdf_ocr_image import (
    OcrImage,
    list_upright_candidates,
    render_ocr_image,
)
from Blueprints.services.convertions_services.documents.pdf_overlay import add_overlay


DEFAULT_OCR_LANGUAGE = "por+eng"
OCR_LANGUAGES = {"por+eng", "por", "eng"}
MAX_OCR_PAGES = 100
OCR_UNAVAILABLE_MESSAGE = "OCR nao disponivel no servidor."
INVISIBLE_TEXT_TYPE = 3
UNREADABLE_CHARACTER = "\ufffd"
MIN_SCANNED_AREA_RATIO = 0.5
MAX_STAMP_HEIGHT_RATIO = 0.2
MIN_READABLE_RATIO = 0.6
PUNCTUATION = ".,;:!?()[]\"'“”‘’"
UNLIKELY_LETTERS = re.compile(r"[^aeiouyáàâãéêíóôõúü]{5}|[aeiouyáàâãéêíóôõúü]{4}|(.)\1\1")
NUMBER_PATTERN = re.compile(r"r\$|[(]?\d[\d./,:%-]+[ºª,;)]?")
COMMON_WORDS = frozenset(
    "ao aos as às com como da das de do dos em entre foi na nas não no nos os ou para pela pelo "
    "por que se sem seu sua um uma and are be by for from in is it not of on or that the this to with".split()
)


@dataclass(frozen=True)
class RecognizedPage:
    pdf: bytes
    image_to_visible: pymupdf.Matrix
    points_to_pixels: float
    text: str


def get_ocr_language(options: dict | None) -> str:
    language = (options or {}).get("ocr_language", DEFAULT_OCR_LANGUAGE)

    if language not in OCR_LANGUAGES:
        return DEFAULT_OCR_LANGUAGE

    return language


def ensure_ocr_page_limit(document: pymupdf.Document) -> None:
    if document.page_count <= MAX_OCR_PAGES:
        return

    if count_pages_to_recognize(document) > MAX_OCR_PAGES:
        raise ValueError(f"O OCR aceita até {MAX_OCR_PAGES} páginas escaneadas por arquivo.")


def count_pages_to_recognize(document: pymupdf.Document) -> int:
    return sum(page_needs_ocr(page) for page in document)


def page_needs_ocr(page: pymupdf.Page) -> bool:
    words = read_existing_words(page)

    if not words:
        return True

    if get_scanned_area_ratio(page) < MIN_SCANNED_AREA_RATIO or has_invisible_text(page):
        return False

    return get_text_height_ratio(page, words) < MAX_STAMP_HEIGHT_RATIO


def read_existing_words(page: pymupdf.Page) -> list[pymupdf.Rect]:
    return [
        pymupdf.Rect(word[:4])
        for word in page.get_text("words")
        if word[4].strip(UNREADABLE_CHARACTER)
    ]


def get_scanned_area_ratio(page: pymupdf.Page) -> float:
    page_rect = page.rect
    image_area = sum((pymupdf.Rect(info["bbox"]) & page_rect).get_area() for info in page.get_image_info())

    return image_area / max(page_rect.get_area(), 1)


def has_invisible_text(page: pymupdf.Page) -> bool:
    return any(span["type"] == INVISIBLE_TEXT_TYPE for span in page.get_texttrace())


def get_text_height_ratio(page: pymupdf.Page, words: list[pymupdf.Rect]) -> float:
    visible_words = [word * page.rotation_matrix for word in words]
    covered_points = {
        point
        for word in visible_words
        for point in range(int(word.y0), int(word.y1) + 1)
    }

    return len(covered_points) / max(page.rect.height, 1)


def recognize_page(page: pymupdf.Page, language: str) -> RecognizedPage | None:
    ocr_image = render_ocr_image(page, read_existing_words(page))

    if ocr_image.is_blank():
        return None

    attempts = []

    for candidate in list_upright_candidates(ocr_image):
        recognized = run_tesseract(candidate, language)

        if score_text(recognized.text) >= MIN_READABLE_RATIO:
            return recognized

        attempts.append(recognized)

    return max(attempts, key=lambda attempt: score_text(attempt.text))


def run_tesseract(ocr_image: OcrImage, language: str) -> RecognizedPage:
    image = ocr_image.image
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, image.width, image.height, image.tobytes(), False)
    pixmap.set_dpi(ocr_image.dpi, ocr_image.dpi)

    try:
        pdf = pixmap.pdfocr_tobytes(compress=False, language=language, tessdata=pymupdf.get_tessdata())
    except RuntimeError as exc:
        raise RuntimeError(OCR_UNAVAILABLE_MESSAGE) from exc

    with pymupdf.open("pdf", pdf) as document:
        page = document[0]
        remove_page_image(document, page)

        return RecognizedPage(
            pdf=document.tobytes(garbage=3, deflate=True),
            image_to_visible=ocr_image.image_to_visible,
            points_to_pixels=image.width / page.rect.width,
            text=page.get_text("text", sort=True),
        )


def remove_page_image(document: pymupdf.Document, page: pymupdf.Page) -> None:
    contents_xref = page.get_contents()[0]
    contents = document.xref_stream(contents_xref)

    document.update_stream(contents_xref, contents[contents.index(b"BT\n") :])
    document.xref_set_key(page.xref, "Resources/XObject", "null")


def score_text(text: str) -> float:
    words = text.split()
    readable_characters = sum(len(word) for word in words if is_readable_word(word))

    return readable_characters / max(sum(len(word) for word in words), 1)


def is_readable_word(word: str) -> bool:
    letters = word.strip(PUNCTUATION)

    if letters.lower() in COMMON_WORDS or NUMBER_PATTERN.fullmatch(word.lower()):
        return True

    has_regular_case = letters.islower() or letters.isupper() or letters.istitle()

    return len(letters) >= 5 and letters.isalpha() and has_regular_case and not UNLIKELY_LETTERS.search(letters.lower())


def add_invisible_text_layer(page: pymupdf.Page, recognized: RecognizedPage) -> None:
    points_to_pixels = pymupdf.Matrix(recognized.points_to_pixels, recognized.points_to_pixels)

    with pymupdf.open("pdf", recognized.pdf) as text_document:
        add_overlay(page, text_document, points_to_pixels * recognized.image_to_visible)


def read_document_text(input_path, options: dict | None, read_text: Callable[[pymupdf.Page], str]) -> list[str]:
    language = get_ocr_language(options)

    with open_pdf(input_path) as document:
        ensure_ocr_page_limit(document)

        return [read_page_text(page, language, read_text) for page in document]


def read_page_text(page: pymupdf.Page, language: str, read_text: Callable[[pymupdf.Page], str]) -> str:
    existing_text = read_text(page).strip()

    if not page_needs_ocr(page):
        return existing_text

    recognized = recognize_page(page, language)

    if recognized is None:
        return existing_text

    with pymupdf.open("pdf", recognized.pdf) as text_document:
        recognized_text = read_text(text_document[0]).strip()

    return "\n".join(text for text in (recognized_text, existing_text) if text)


def read_lines(page: pymupdf.Page) -> str:
    return page.get_text("text", sort=True)
