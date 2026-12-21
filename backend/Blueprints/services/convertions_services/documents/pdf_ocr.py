from dataclasses import dataclass

import pymupdf


DEFAULT_OCR_LANGUAGE = "por+eng"
OCR_LANGUAGES = {"por+eng", "por", "eng"}
OCR_DPI = 300
MAX_OCR_PAGES = 100
INVISIBLE_TEXT_RENDER_MODE = 3
OCR_UNAVAILABLE_MESSAGE = "OCR nao disponivel no servidor."


@dataclass(frozen=True)
class OcrWord:
    rect: pymupdf.Rect
    text: str


def get_ocr_language(options: dict | None) -> str:
    language = (options or {}).get("ocr_language", DEFAULT_OCR_LANGUAGE)

    if language not in OCR_LANGUAGES:
        return DEFAULT_OCR_LANGUAGE

    return language


def ensure_ocr_page_limit(document: pymupdf.Document) -> None:
    if document.page_count > MAX_OCR_PAGES:
        raise ValueError(f"O OCR aceita ate {MAX_OCR_PAGES} paginas por arquivo.")


def page_has_text(page: pymupdf.Page) -> bool:
    return bool(page.get_text().strip())


def read_ocr_textpage(page: pymupdf.Page, language: str) -> pymupdf.TextPage:
    try:
        return page.get_textpage_ocr(
            dpi=OCR_DPI,
            full=True,
            language=language,
        )
    except RuntimeError as exc:
        raise RuntimeError(OCR_UNAVAILABLE_MESSAGE) from exc


def read_ocr_words(page: pymupdf.Page, language: str) -> list[OcrWord]:
    textpage = read_ocr_textpage(page, language)
    words = page.get_text("words", textpage=textpage)

    return [OcrWord(pymupdf.Rect(word[:4]), word[4]) for word in words if word[4].strip()]


def add_invisible_text_layer(page: pymupdf.Page, words: list[OcrWord]) -> None:
    for word in words:
        page.insert_text(
            (word.rect.x0, word.rect.y1 - word.rect.height * 0.2),
            word.text,
            fontsize=max(word.rect.height * 0.85, 1),
            render_mode=INVISIBLE_TEXT_RENDER_MODE,
        )


def read_page_text_with_ocr(page: pymupdf.Page, language: str) -> str:
    if page_has_text(page):
        return page.get_text("text", sort=True)

    textpage = read_ocr_textpage(page, language)

    return page.get_text("text", textpage=textpage, sort=True)


def read_document_text_with_ocr(input_path, options: dict | None) -> list[str]:
    language = get_ocr_language(options)

    with pymupdf.open(input_path) as document:
        ensure_ocr_page_limit(document)
        return [read_page_text_with_ocr(page, language).strip() for page in document]
