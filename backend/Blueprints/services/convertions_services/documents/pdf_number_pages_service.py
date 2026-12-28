import re
from typing import Iterable

import pymupdf

from Blueprints.services.convertions_services.documents.page_ranges import parse_page_list
from Blueprints.services.convertions_services.documents.pdf_document import choose_garbage_level, open_pdf
from Blueprints.services.convertions_services.documents.pdf_overlay import (
    FONT,
    add_resource,
    get_own_resources_xref,
    get_visible_to_pdf_matrix,
)
from Blueprints.services.convertions_services.documents.pdf_process import in_own_process


NUMBER_FORMATS = {
    "plain": "{number}",
    "of_total": "{number} de {total}",
    "of_total_en": "{number} of {total}",
    "page": "Página {number}",
    "page_en": "Page {number}",
    "sheet": "Fls. {number}",
}
DEFAULT_FORMAT = "plain"

NUMBER_POSITIONS = {
    "bottom-right": (1, 1),
    "bottom-center": (0.5, 1),
    "bottom-left": (0, 1),
    "top-right": (1, 0),
    "top-center": (0.5, 0),
    "top-left": (0, 0),
}
DEFAULT_POSITION = "bottom-right"

START_NUMBER_PATTERN = re.compile(r"[0-9]{1,6}")
FONT_SIZE_RATIO = 0.0185
MIN_FONT_SIZE = 7
MARGIN_RATIO = 0.045
DIGIT_HEIGHT_RATIO = 0.72
PLATE_PADDING_RATIO = 0.3
PLATE_OPACITY = 0.7
PLATE_NAME = "BoostNumberPlate"


@in_own_process()
def convert_pdf_number_pages(input_path, output_path, options=None):
    options = options or {}
    start_number = parse_start_number(options.get("number_start"))
    position = NUMBER_POSITIONS.get(options.get("number_position"), NUMBER_POSITIONS[DEFAULT_POSITION])

    with open_pdf(input_path) as document:
        page_indexes = sorted(set(parse_page_list(options.get("page_ranges"), document.page_count)))
        labels = build_labels(options.get("number_format"), start_number, len(page_indexes))
        font_name = f"BoostNumbers{document.xref_length()}"
        plate_xref = create_plate_opacity(document)

        for page_index, label in zip(page_indexes, labels):
            write_label(document[page_index], label, position, font_name, plate_xref)

        document.save(output_path, garbage=choose_garbage_level(document), deflate=True)


def parse_start_number(value: str | None) -> int:
    text = str(value or "").strip() or "1"

    if START_NUMBER_PATTERN.fullmatch(text) is None or int(text) == 0:
        raise ValueError("O número inicial precisa ser um número inteiro entre 1 e 999999.")

    return int(text)


def build_labels(number_format: str | None, start_number: int, label_count: int) -> list[str]:
    template = NUMBER_FORMATS.get(number_format, NUMBER_FORMATS[DEFAULT_FORMAT])
    last_number = start_number + label_count - 1

    return [template.format(number=number, total=last_number) for number in range(start_number, last_number + 1)]


def write_label(
    page: pymupdf.Page,
    label: str,
    position: tuple[float, float],
    font_name: str,
    plate_xref: int,
) -> None:
    font_size = choose_font_size(page.rect, label)
    text_box = place_text_box(page.rect, label, font_size, position)
    drawing = build_drawing(page, label, text_box, font_size, font_name)

    page.wrap_contents()
    insert_number_font(page, font_name)
    add_resource(page.parent, get_own_resources_xref(page), "ExtGState", PLATE_NAME, plate_xref)
    append_contents(page, drawing)


# Se a página herda os recursos e não tem fontes, o insert_font cria uma lista nova e as imagens dela somem.
def insert_number_font(page: pymupdf.Page, font_name: str) -> None:
    get_own_resources_xref(page)
    page.insert_font(fontname=font_name, fontbuffer=FONT.buffer)


def build_drawing(
    page: pymupdf.Page,
    label: str,
    text_box: pymupdf.Rect,
    font_size: float,
    font_name: str,
) -> bytes:
    visible_to_pdf = get_visible_to_pdf_matrix(page)
    padding = font_size * PLATE_PADDING_RATIO
    plate = text_box + (-padding, -padding, padding, padding)
    glyphs = "".join(f"{FONT.has_glyph(ord(character)):04x}" for character in label)

    return (
        f"q {format_numbers(visible_to_pdf)} cm "
        f"q /{PLATE_NAME} gs 1 g {format_numbers((plate.x0, plate.y0, plate.width, plate.height))} re f Q "
        f"0 g BT /{font_name} {font_size:.4f} Tf "
        f"1 0 0 -1 {format_numbers(text_box.bottom_left)} Tm <{glyphs}> Tj ET Q"
    ).encode()


def format_numbers(numbers: Iterable[float]) -> str:
    return " ".join(f"{number:.6f}" for number in numbers)


def append_contents(page: pymupdf.Page, drawing: bytes) -> None:
    document = page.parent
    drawing_xref = document.get_new_xref()

    document.update_object(drawing_xref, "<<>>")
    document.update_stream(drawing_xref, drawing)
    contents = " ".join(f"{xref} 0 R" for xref in [*page.get_contents(), drawing_xref])
    document.xref_set_key(page.xref, "Contents", f"[{contents}]")


def create_plate_opacity(document: pymupdf.Document) -> int:
    plate_xref = document.get_new_xref()
    document.update_object(plate_xref, f"<</Type/ExtGState/ca {PLATE_OPACITY}>>")

    return plate_xref


def choose_font_size(page_rect: pymupdf.Rect, label: str) -> float:
    shortest_side = min(page_rect.width, page_rect.height)
    available_width = page_rect.width - 2 * shortest_side * MARGIN_RATIO

    return min(
        max(shortest_side * FONT_SIZE_RATIO, MIN_FONT_SIZE),
        available_width / FONT.text_length(label, 1),
    )


def place_text_box(
    page_rect: pymupdf.Rect,
    label: str,
    font_size: float,
    position: tuple[float, float],
) -> pymupdf.Rect:
    horizontal, vertical = position
    margin = min(page_rect.width, page_rect.height) * MARGIN_RATIO
    text_width = FONT.text_length(label, font_size)
    text_height = font_size * DIGIT_HEIGHT_RATIO
    left = margin + (page_rect.width - 2 * margin - text_width) * horizontal
    top = margin + (page_rect.height - 2 * margin - text_height) * vertical

    return pymupdf.Rect(left, top, left + text_width, top + text_height)
