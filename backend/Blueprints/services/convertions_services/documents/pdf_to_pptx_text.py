import math
from html import escape

import pymupdf

from Blueprints.services.convertions_services.documents.pdf_to_common import (
    HIDDEN_TEXT_TYPE,
    has_unreadable_text,
    remove_illegal_xml_characters,
)
from Blueprints.services.convertions_services.documents.pdf_to_fonts import get_font_family


ASCENT_RATIO = 0.9
LINE_HEIGHT_RATIO = 1.2
ANGLE_UNITS = 60_000
EMU_PER_POINT = 12_700
FIRST_TEXT_BOX_ID = 10
MIN_FONT_HUNDREDTHS = 100
MAX_FONT_HUNDREDTHS = 400_000
TEXT_FLAGS = pymupdf.TEXTFLAGS_DICT & ~pymupdf.TEXT_PRESERVE_IMAGES & ~pymupdf.TEXT_PRESERVE_LIGATURES


def has_editable_text(page: pymupdf.Page) -> bool:
    types = {span["type"] for span in page.get_texttrace()}
    return bool(types) and HIDDEN_TEXT_TYPE not in types and not has_unreadable_text(page)


def remove_page_text(page: pymupdf.Page) -> None:
    for block in page.get_text("dict", flags=TEXT_FLAGS)["blocks"]:
        for line in block["lines"]:
            page.add_redact_annot(pymupdf.Rect(line["bbox"]), fill=False, cross_out=False)

    page.apply_redactions(
        images=pymupdf.PDF_REDACT_IMAGE_NONE,
        graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
    )


def create_text_boxes(page: pymupdf.Page, scale: float, left: int, top: int) -> str:
    boxes = []

    for block in page.get_text("dict", flags=TEXT_FLAGS)["blocks"]:
        for line in block["lines"]:
            if "".join(span["text"] for span in line["spans"]).strip():
                shape_id = FIRST_TEXT_BOX_ID + len(boxes)
                boxes.append(create_text_box(shape_id, line, scale, left, top))

    return "\n".join(boxes)


def create_text_box(shape_id: int, line: dict, scale: float, left: int, top: int) -> str:
    spans = [span for span in line["spans"] if span["text"]]
    size = max(span["size"] for span in spans)
    horizontal, vertical = line["dir"]
    origin_x, origin_y = spans[0]["origin"]
    width = measure_line(line)
    height = size * LINE_HEIGHT_RATIO

    offset_x = width / 2
    offset_y = height / 2 - ASCENT_RATIO * size
    center_x = origin_x + offset_x * horizontal - offset_y * vertical
    center_y = origin_y + offset_x * vertical + offset_y * horizontal
    angle = math.degrees(math.atan2(vertical, horizontal)) % 360

    x = left + round((center_x - width / 2) * scale)
    y = top + round((center_y - height / 2) * scale)
    runs = "".join(create_run(span, scale / EMU_PER_POINT) for span in spans)

    return (
        f'<p:sp><p:nvSpPr><p:cNvPr id="{shape_id}" name="Texto {shape_id}"/>'
        '<p:cNvSpPr txBox="1"/><p:nvPr/></p:nvSpPr>'
        f'<p:spPr><a:xfrm rot="{round(angle * ANGLE_UNITS)}"><a:off x="{x}" y="{y}"/>'
        f'<a:ext cx="{round(width * scale)}" cy="{round(height * scale)}"/></a:xfrm>'
        '<a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/></p:spPr>'
        '<p:txBody><a:bodyPr wrap="none" lIns="0" tIns="0" rIns="0" bIns="0"><a:noAutofit/></a:bodyPr>'
        f"<a:lstStyle/><a:p>{runs}</a:p></p:txBody></p:sp>"
    )


def measure_line(line: dict) -> float:
    x0, y0, x1, y1 = line["bbox"]
    horizontal, vertical = line["dir"]
    if abs(vertical) < 0.001:
        return x1 - x0
    if abs(horizontal) < 0.001:
        return y1 - y0

    return math.hypot(x1 - x0, y1 - y0)


def create_run(span: dict, font_scale: float) -> str:
    size = min(MAX_FONT_HUNDREDTHS, max(MIN_FONT_HUNDREDTHS, round(span["size"] * font_scale * 100)))
    family = escape(remove_illegal_xml_characters(get_font_family(span["font"])))
    text = escape(remove_illegal_xml_characters(span["text"]))
    bold = int(bool(span["flags"] & pymupdf.TEXT_FONT_BOLD))
    italic = int(bool(span["flags"] & pymupdf.TEXT_FONT_ITALIC))

    return (
        f'<a:r><a:rPr lang="pt-BR" sz="{size}" b="{bold}" i="{italic}">'
        f'<a:solidFill><a:srgbClr val="{span["color"]:06X}"/></a:solidFill>'
        f'<a:latin typeface="{family}"/><a:cs typeface="{family}"/></a:rPr><a:t>{text}</a:t></a:r>'
    )
