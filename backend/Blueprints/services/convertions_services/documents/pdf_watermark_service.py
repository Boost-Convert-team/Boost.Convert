import math

import pymupdf

from Blueprints.services.convertions_services.documents.pdf_document import choose_garbage_level, open_pdf
from Blueprints.services.convertions_services.documents.pdf_overlay import (
    FONT,
    FONT_NAME,
    add_overlay,
    create_text_overlay,
    ensure_writable_text,
    repeat_overlay,
)
from Blueprints.services.convertions_services.documents.pdf_process import in_own_process


WATERMARK_COLOR = (0.45, 0.45, 0.45)
WATERMARK_POSITIONS = {"diagonal", "center", "top", "bottom"}
WATERMARK_OPACITIES = {"0.15", "0.3", "0.5"}
MAX_WATERMARK_CHARACTERS = 100
PAGE_MARGIN_POINTS = 36
DIAGONAL_TEXT_RATIO = 0.7
HORIZONTAL_TEXT_RATIO = 0.6
MAX_FONT_SIZE = 96


@in_own_process()
def convert_pdf_watermark(input_path, output_path, options=None):
    options = options or {}
    text = get_watermark_text(options)
    position = get_option(options, "watermark_position", WATERMARK_POSITIONS, "diagonal")
    opacity = float(get_option(options, "watermark_opacity", WATERMARK_OPACITIES, "0.3"))

    form_xrefs: dict[tuple, int] = {}

    with open_pdf(input_path) as document:
        for page in document:
            page_shape = (page.rotation, tuple(page.cropbox), tuple(page.mediabox))

            if page_shape in form_xrefs:
                repeat_overlay(page, form_xrefs[page_shape])
                continue

            with create_watermark(page.rect, text, position, opacity) as overlay:
                form_xrefs[page_shape] = add_overlay(page, overlay, pymupdf.Identity)

        document.save(output_path, garbage=choose_garbage_level(document), deflate=True)


def get_watermark_text(options: dict) -> str:
    text = str(options.get("watermark_text", "")).strip()

    if not text:
        raise ValueError("Informe o texto da marca d'agua.")

    if len(text) > MAX_WATERMARK_CHARACTERS:
        raise ValueError(f"A marca d'água aceita até {MAX_WATERMARK_CHARACTERS} caracteres.")

    ensure_writable_text(text)

    return text


def get_option(options: dict, name: str, allowed_values: set[str], default: str) -> str:
    value = str(options.get(name, default))

    if value not in allowed_values:
        return default

    return value


def create_watermark(page_rect: pymupdf.Rect, text: str, position: str, opacity: float) -> pymupdf.Document:
    overlay = create_text_overlay((page_rect.width, page_rect.height))

    if position == "diagonal":
        add_diagonal_text(overlay[0], text, opacity)
    else:
        add_horizontal_text(overlay[0], text, position, opacity)

    overlay.subset_fonts()

    return overlay


def add_diagonal_text(page: pymupdf.Page, text: str, opacity: float) -> None:
    width, height = page.rect.width, page.rect.height
    font_size = fit_font_size(text, math.hypot(width, height) * DIAGONAL_TEXT_RATIO)
    center = pymupdf.Point(width / 2, height / 2)
    angle = math.degrees(math.atan2(height, width))

    insert_centered_text(
        page,
        center.y + font_size / 3,
        text,
        font_size,
        opacity,
        morph=(center, pymupdf.Matrix(angle)),
    )


def add_horizontal_text(page: pymupdf.Page, text: str, position: str, opacity: float) -> None:
    font_size = fit_font_size(text, page.rect.width * HORIZONTAL_TEXT_RATIO)
    baseline_by_position = {
        "top": PAGE_MARGIN_POINTS + font_size,
        "center": page.rect.height / 2 + font_size / 3,
        "bottom": page.rect.height - PAGE_MARGIN_POINTS,
    }

    insert_centered_text(page, baseline_by_position[position], text, font_size, opacity)


def insert_centered_text(
    page: pymupdf.Page,
    baseline: float,
    text: str,
    font_size: float,
    opacity: float,
    morph: tuple | None = None,
) -> None:
    page.insert_text(
        ((page.rect.width - FONT.text_length(text, font_size)) / 2, baseline),
        text,
        fontname=FONT_NAME,
        fontsize=font_size,
        color=WATERMARK_COLOR,
        fill_opacity=opacity,
        morph=morph,
    )


def fit_font_size(text: str, target_width: float) -> float:
    return min(target_width / max(FONT.text_length(text, 1), 0.01), MAX_FONT_SIZE)
