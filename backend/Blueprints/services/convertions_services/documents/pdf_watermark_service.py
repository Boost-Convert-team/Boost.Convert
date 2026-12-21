import math

import pymupdf


WATERMARK_FONT = "helv"
WATERMARK_COLOR = (0.45, 0.45, 0.45)
WATERMARK_POSITIONS = {"diagonal", "center", "top", "bottom"}
WATERMARK_OPACITIES = {"0.15", "0.3", "0.5"}
MAX_WATERMARK_CHARACTERS = 100
PAGE_MARGIN_POINTS = 36
DIAGONAL_TEXT_RATIO = 0.7
HORIZONTAL_TEXT_RATIO = 0.6
MAX_FONT_SIZE = 96


def convert_pdf_watermark(input_path, output_path, options=None):
    options = options or {}
    text = get_watermark_text(options)
    position = get_option(options, "watermark_position", WATERMARK_POSITIONS, "diagonal")
    opacity = float(get_option(options, "watermark_opacity", WATERMARK_OPACITIES, "0.3"))

    with pymupdf.open(input_path) as document:
        for page in document:
            add_watermark(page, text, position, opacity)

        document.save(output_path, garbage=3, deflate=True)


def get_watermark_text(options: dict) -> str:
    text = str(options.get("watermark_text", "")).strip()

    if not text:
        raise ValueError("Informe o texto da marca d'agua.")

    return text[:MAX_WATERMARK_CHARACTERS]


def get_option(options: dict, name: str, allowed_values: set[str], default: str) -> str:
    value = str(options.get(name, default))

    if value not in allowed_values:
        return default

    return value


def add_watermark(page: pymupdf.Page, text: str, position: str, opacity: float) -> None:
    if position == "diagonal":
        add_diagonal_watermark(page, text, opacity)
        return

    add_horizontal_watermark(page, text, position, opacity)


def add_diagonal_watermark(page: pymupdf.Page, text: str, opacity: float) -> None:
    rect = page.rect
    font_size = fit_font_size(text, math.hypot(rect.width, rect.height) * DIAGONAL_TEXT_RATIO)
    text_width = pymupdf.get_text_length(text, fontname=WATERMARK_FONT, fontsize=font_size)
    center = pymupdf.Point(rect.width / 2, rect.height / 2)
    angle = math.degrees(math.atan2(rect.height, rect.width))

    insert_watermark_text(
        page,
        pymupdf.Point(center.x - text_width / 2, center.y + font_size / 3),
        text,
        font_size,
        opacity,
        morph=(center * page.derotation_matrix, pymupdf.Matrix(angle)),
    )


def add_horizontal_watermark(page: pymupdf.Page, text: str, position: str, opacity: float) -> None:
    rect = page.rect
    font_size = fit_font_size(text, rect.width * HORIZONTAL_TEXT_RATIO)
    text_width = pymupdf.get_text_length(text, fontname=WATERMARK_FONT, fontsize=font_size)
    baseline_by_position = {
        "top": PAGE_MARGIN_POINTS + font_size,
        "center": rect.height / 2 + font_size / 3,
        "bottom": rect.height - PAGE_MARGIN_POINTS,
    }

    insert_watermark_text(
        page,
        pymupdf.Point((rect.width - text_width) / 2, baseline_by_position[position]),
        text,
        font_size,
        opacity,
    )


def insert_watermark_text(
    page: pymupdf.Page,
    visible_point: pymupdf.Point,
    text: str,
    font_size: float,
    opacity: float,
    morph: tuple | None = None,
) -> None:
    # page.rect ja vem girado; insert_text usa as coordenadas da pagina sem rotacao.
    page.insert_text(
        visible_point * page.derotation_matrix,
        text,
        fontname=WATERMARK_FONT,
        fontsize=font_size,
        color=WATERMARK_COLOR,
        fill_opacity=opacity,
        rotate=page.rotation,
        morph=morph,
    )


def fit_font_size(text: str, target_width: float) -> float:
    width_at_one_point = pymupdf.get_text_length(text, fontname=WATERMARK_FONT, fontsize=1)

    if width_at_one_point <= 0:
        return MAX_FONT_SIZE

    return min(target_width / width_at_one_point, MAX_FONT_SIZE)
