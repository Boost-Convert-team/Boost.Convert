import io
import logging
import math
import os
from collections import Counter
from dataclasses import dataclass
from typing import Union

import pymupdf
from docx import Document
from docx.shared import Pt
from pdf2docx.common.docx import set_columns

from Blueprints.services.convertions_services.documents.pdf_to_common import (
    in_long_process,
    open_pdf_with_visible_content,
    render_page,
)
from Blueprints.services.convertions_services.documents.pdf_to_docx_layout import (
    FULL_PAGE_IMAGE_RATIO,
    DocumentConverter,
    PageDocument,
    library_lock,
)


PathLike = Union[str, os.PathLike[str]]
MODE_ENV = "PDF_TO_DOCX_MODE"
VISUAL_DPI_ENV = "PDF_TO_DOCX_VISUAL_DPI"

DEFAULT_VISUAL_DPI = 150
MAX_EDITABLE_DRAWINGS = 2500
MAX_EDITABLE_IMAGES = 150
MIN_LOST_WORDS = 3
MAX_LOST_WORDS_RATIO = 0.1
MAX_WORD_PAGE_POINTS = 1584
JPEG_QUALITY = 88
MIN_DOMINANT_TEXT_RATIO = 0.7
COMMENT_ICON_TYPES = [pymupdf.PDF_ANNOT_TEXT, pymupdf.PDF_ANNOT_POPUP]
WORD_JPEG_COLORS = {1, 3}
VISUAL_MODE = "visual"
EDITABLE_MODE = "editable"
AUTO_MODE = "auto"

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class PageProfile:
    images: int
    drawings: int
    is_scan: bool


@in_long_process
def convert_pdf_docx(
    input_path: PathLike,
    output_path: PathLike,
    options: dict | None = None,
) -> None:
    with open_pdf_with_visible_content(input_path, prepare=prepare_annotations) as pdf:
        document = Document()
        converter = DocumentConverter(pdf)

        for page_index in range(pdf.page_count):
            with library_lock:
                straighten_page(pdf[page_index])
                add_pdf_page(document, converter, pdf[page_index])

        document.save(output_path)


def prepare_annotations(pdf: pymupdf.Document) -> None:
    for page in pdf:
        for icon in list(page.annots(types=COMMENT_ICON_TYPES)):
            page.delete_annot(icon)

        highlights = list(page.annots(types=[pymupdf.PDF_ANNOT_HIGHLIGHT]))

        for annotation in highlights:
            color = annotation.colors.get("stroke") or (1, 1, 0)
            points = annotation.vertices or []
            quads = [pymupdf.Quad(points[index : index + 4]) for index in range(0, len(points), 4)]

            for quad in quads:
                page.draw_rect(quad.rect, color=None, fill=color, width=0, overlay=False)

            page.delete_annot(annotation)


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


def add_pdf_page(document, converter: DocumentConverter, page: pymupdf.Page) -> None:
    page_document = PageDocument(document, is_first_page=page.number == 0)

    if should_keep_page_as_image(inspect_page(page)):
        add_page_image(page_document, page)
        return

    elements_before = len(page_document.body)

    try:
        converter.parse_page(page.number).make_docx(page_document)
        is_complete = has_page_words(page_document, page)
    except Exception:
        logger.warning("Pagina %s do PDF mantida como imagem no DOCX", page.number + 1, exc_info=True)
        is_complete = False

    if is_complete:
        return

    del page_document.body[elements_before - 1 : -1]
    add_page_image(page_document, page)


def inspect_page(page: pymupdf.Page) -> PageProfile:
    has_text = bool(page.get_text().strip())

    return PageProfile(
        images=len(page.get_image_info()),
        drawings=len(page.get_cdrawings()),
        is_scan=not has_text and get_largest_image_ratio(page) >= FULL_PAGE_IMAGE_RATIO,
    )


def get_largest_image_ratio(page: pymupdf.Page) -> float:
    page_area = page.rect.get_area()
    areas = [
        (pymupdf.Rect(image["bbox"]) & page.rect).get_area()
        for image in page.get_image_info()
    ]

    return max(areas, default=0) / page_area if page_area else 0


def should_keep_page_as_image(profile: PageProfile) -> bool:
    mode = os.getenv(MODE_ENV, AUTO_MODE).strip().lower()
    if mode == VISUAL_MODE:
        return True
    if mode == EDITABLE_MODE:
        return False

    return (
        profile.is_scan
        or profile.drawings > MAX_EDITABLE_DRAWINGS
        or profile.images > MAX_EDITABLE_IMAGES
    )


def has_page_words(page_document: PageDocument, page: pymupdf.Page) -> bool:
    expected_words = {
        word
        for word in read_straight_text(page).split()
        if len(word) > 3 and word.isalpha()
    }
    if not expected_words:
        return True

    text = page_document.read_text()
    missing_words = [word for word in expected_words if word not in text]
    return len(missing_words) <= max(MIN_LOST_WORDS, MAX_LOST_WORDS_RATIO * len(expected_words))


def read_straight_text(page: pymupdf.Page) -> str:
    blocks = page.get_text(
        "dict",
        flags=pymupdf.TEXT_MEDIABOX_CLIP | pymupdf.TEXT_CID_FOR_UNKNOWN_UNICODE,
    )["blocks"]

    return "\n".join(
        "".join(span["text"] for span in line["spans"])
        for block in blocks
        for line in block["lines"]
        if max(abs(value) for value in line["dir"]) > 0.999
    )


def add_page_image(page_document: PageDocument, page: pymupdf.Page) -> None:
    section = page_document.start_page_section()
    scale = min(1.0, MAX_WORD_PAGE_POINTS / max(page.rect.width, page.rect.height))
    width = page.rect.width * scale
    height = page.rect.height * scale
    set_visual_section(section, width, height)

    paragraph = page_document.add_paragraph()
    paragraph.paragraph_format.space_before = Pt(0)
    paragraph.paragraph_format.space_after = Pt(0)
    paragraph.paragraph_format.line_spacing = 1
    paragraph.add_run().add_picture(
        io.BytesIO(get_page_image(page)),
        width=Pt(width),
        height=Pt(height - 2),
    )


def set_visual_section(section, width: float, height: float) -> None:
    set_columns(section, [width])
    section.page_width = Pt(width)
    section.page_height = Pt(height)

    for margin in (
        "top_margin",
        "bottom_margin",
        "left_margin",
        "right_margin",
        "header_distance",
        "footer_distance",
    ):
        setattr(section, margin, Pt(0))


def get_page_image(page: pymupdf.Page) -> bytes:
    return extract_scanned_jpeg(page) or render_page_image(page)


def extract_scanned_jpeg(page: pymupdf.Page) -> bytes | None:
    images = page.get_image_info(xrefs=True)
    if len(images) != 1 or page.rotation or page.get_cdrawings() or page.get_text().strip():
        return None

    image = images[0]
    scale_x, skew_x, skew_y, scale_y, *_ = image["transform"]
    covers_page = all(
        abs(edge - page_edge) <= 2
        for edge, page_edge in zip(image["bbox"], page.rect)
    )
    is_upright = scale_x > 0 and scale_y > 0 and not skew_x and not skew_y
    if not covers_page or not is_upright or image["has-mask"] or not image["xref"]:
        return None

    source = page.parent.extract_image(image["xref"])
    if source["ext"] != "jpeg" or source["colorspace"] not in WORD_JPEG_COLORS:
        return None

    return source["image"]


def render_page_image(page: pymupdf.Page) -> bytes:
    zoom = get_int_env(VISUAL_DPI_ENV, DEFAULT_VISUAL_DPI) / 72
    pixmap = render_page(page, zoom)
    if page.get_images():
        return pixmap.tobytes("jpeg", jpg_quality=JPEG_QUALITY)

    return pixmap.tobytes("png")


def get_int_env(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, str(default))))
    except ValueError:
        return default
