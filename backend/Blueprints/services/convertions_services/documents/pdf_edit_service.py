import pymupdf

from Blueprints.services.convertions_services.documents.pdf_document import choose_garbage_level, open_pdf
from Blueprints.services.convertions_services.documents.pdf_overlay import (
    FONT,
    FONT_NAME,
    add_overlay,
    create_text_overlay,
    ensure_writable_text,
)
from Blueprints.services.convertions_services.documents.pdf_process import in_own_process


RIGHT_MARGIN_POINTS = 18
LINE_HEIGHT = 1.2


@in_own_process()
def convert_pdf_edit(input_path, output_path, options=None):
    options = options or {}
    edit_text = " ".join(options.get("edit_text", "").split())

    if not edit_text:
        raise ValueError("Informe um texto para adicionar ao PDF.")

    ensure_writable_text(edit_text)

    with open_pdf(input_path) as document:
        page_number = int(options.get("edit_page", "1"))

        if page_number < 1 or page_number > document.page_count:
            raise ValueError("Pagina informada nao existe no PDF.")

        add_text(
            document[page_number - 1],
            edit_text,
            x=int(options.get("x_position", "72")),
            y=int(options.get("y_position", "72")),
            font_size=int(options.get("font_size", "14")),
        )
        document.save(output_path, garbage=choose_garbage_level(document), deflate=True)


def add_text(page: pymupdf.Page, text: str, x: int, y: int, font_size: int) -> None:
    page_width, page_height = page.rect.width, page.rect.height

    if x >= page_width or y > page_height:
        raise ValueError(
            f"A posição está fora da página, que tem {page_width:.0f} de largura e {page_height:.0f} de altura."
        )

    lines = wrap_text(text, max(page_width - x - RIGHT_MARGIN_POINTS, 1), font_size)
    first_baseline = max(y, font_size)

    if first_baseline + (len(lines) - 1) * font_size * LINE_HEIGHT > page_height:
        raise ValueError("O texto não cabe na página nessa posição. Diminua a fonte ou mude a posição.")

    with create_text_overlay((page_width, page_height)) as overlay:
        for line_index, line in enumerate(lines):
            overlay[0].insert_text(
                (x, first_baseline + line_index * font_size * LINE_HEIGHT),
                line,
                fontname=FONT_NAME,
                fontsize=font_size,
                color=(0, 0, 0),
            )

        overlay.subset_fonts()
        add_overlay(page, overlay, pymupdf.Identity)


def wrap_text(text: str, max_width: float, font_size: int) -> list[str]:
    lines = [""]

    for word in text.split():
        candidate = f"{lines[-1]} {word}".strip()

        if FONT.text_length(candidate, font_size) <= max_width:
            lines[-1] = candidate
            continue

        lines.extend(split_long_word(word, max_width, font_size))

    return [line for line in lines if line]


def split_long_word(word: str, max_width: float, font_size: int) -> list[str]:
    pieces = [""]

    for character in word:
        if pieces[-1] and FONT.text_length(pieces[-1] + character, font_size) > max_width:
            pieces.append("")

        pieces[-1] += character

    return pieces
