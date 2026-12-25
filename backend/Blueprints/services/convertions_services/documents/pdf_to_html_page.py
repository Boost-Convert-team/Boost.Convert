import base64
import math
import re
from collections.abc import Iterator
from html import escape

import pymupdf

from Blueprints.services.convertions_services.documents.pdf_to_common import (
    HIDDEN_TEXT_TYPE,
    remove_illegal_xml_characters,
    render_page,
)


MAX_PAGE_DRAWINGS = 3000
BASELINE_RATIO = 0.8
MIN_JUSTIFIED_WORDS = 3
JPEG_QUALITY = 85
MIME_TYPES = {"jpeg": "image/jpeg", "png": "image/png"}
SAFE_LINK_PATTERN = re.compile(r"^(?:https?://|mailto:)", re.IGNORECASE)
TEXT_FLAGS = (
    pymupdf.TEXTFLAGS_DICT
    & ~pymupdf.TEXT_PRESERVE_IMAGES
    & ~pymupdf.TEXT_PRESERVE_LIGATURES
)


class HtmlPageWriter:
    def __init__(self, document: pymupdf.Document) -> None:
        self.document = document
        self.image_classes: dict[int, str] = {}

    def write_page(self, page: pymupdf.Page) -> Iterator[str]:
        if page.rotation:
            page.remove_rotation()

        drawings = page.get_cdrawings()
        has_page_image = len(drawings) > MAX_PAGE_DRAWINGS
        yield (
            f'<div id="page{page.number}" '
            f'style="width:{page.rect.width:.1f}pt;height:{page.rect.height:.1f}pt">'
        )

        if has_page_image:
            image = render_page(page).tobytes("jpeg", jpg_quality=JPEG_QUALITY)
            size = f"width:{page.rect.width:.1f}pt;height:{page.rect.height:.1f}pt"
            yield f'<img alt="" style="left:0;top:0;{size}" src="{to_data_url(image, "jpeg")}">'
        else:
            yield create_svg(drawings, page.rect)
            yield from self.write_images(page)

        yield from write_text(page, is_transparent=has_page_image or has_hidden_text(page))
        yield from write_links(page)
        yield "</div>"

    def write_images(self, page: pymupdf.Page) -> Iterator[str]:
        for image in page.get_image_info(xrefs=True):
            xref = image["xref"]
            if not xref:
                continue

            if xref not in self.image_classes:
                source = read_image(self.document, xref)
                if source is None:
                    continue
                self.image_classes[xref] = f"image{xref}"
                yield f'<style>.image{xref}{{background-image:url("{source}")}}</style>'

            matrix = ",".join(f"{value * 4 / 3:.4f}" for value in image["transform"])
            yield f'<i class="{self.image_classes[xref]}" style="transform:matrix({matrix})"></i>'


def read_image(document: pymupdf.Document, xref: int) -> str | None:
    try:
        source = document.extract_image(xref)
        if source["ext"] in MIME_TYPES and not source["smask"]:
            return to_data_url(source["image"], source["ext"])

        pixmap = pymupdf.Pixmap(document, xref)
        if pixmap.colorspace is None:
            return None
        if pixmap.colorspace.n > 3:
            pixmap = pymupdf.Pixmap(pymupdf.csRGB, pixmap)
        if source["smask"]:
            opaque = pymupdf.Pixmap(pixmap, 0) if pixmap.alpha else pixmap
            pixmap = pymupdf.Pixmap(opaque, pymupdf.Pixmap(document, source["smask"]))

        return to_data_url(pixmap.tobytes("png"), "png")
    except (RuntimeError, ValueError, KeyError):
        return None


def to_data_url(content: bytes, extension: str) -> str:
    return f"data:{MIME_TYPES[extension]};base64,{base64.b64encode(content).decode()}"


def create_svg(drawings: list[dict], rect: pymupdf.Rect) -> str:
    paths = "".join(create_path(drawing) for drawing in drawings if drawing.get("items"))
    if not paths:
        return ""

    size = f"width:{rect.width:.1f}pt;height:{rect.height:.1f}pt"
    return f'<svg viewBox="0 0 {rect.width:.1f} {rect.height:.1f}" style="{size}">{paths}</svg>'


def create_path(drawing: dict) -> str:
    commands = "".join(describe_item(item) for item in drawing["items"])
    if drawing.get("closePath"):
        commands += "Z"

    fill = to_css_color(drawing.get("fill"))
    stroke = to_css_color(drawing.get("color"))
    attributes = [f'd="{commands}"', f'fill="{fill}"', f'stroke="{stroke}"']
    if stroke != "none":
        attributes.append(f'stroke-width="{max(drawing.get("width") or 0, 0.4):.2f}"')
    if drawing.get("even_odd"):
        attributes.append('fill-rule="evenodd"')

    for name, key in (("fill-opacity", "fill_opacity"), ("stroke-opacity", "stroke_opacity")):
        opacity = drawing.get(key)
        if opacity is not None and opacity < 1:
            attributes.append(f'{name}="{opacity:.2f}"')

    dashes = re.findall(r"[\d.]+", (drawing.get("dashes") or "").split("]")[0])
    if any(float(dash) for dash in dashes):
        attributes.append(f'stroke-dasharray="{" ".join(dashes)}"')

    return f"<path {' '.join(attributes)}/>"


def describe_item(item: tuple) -> str:
    kind, *values = item

    if kind == "re":
        x0, y0, x1, y1 = values[0]
        return f"M{x0:.2f} {y0:.2f}H{x1:.2f}V{y1:.2f}H{x0:.2f}Z"

    if kind == "qu":
        upper_left, upper_right, lower_left, lower_right = values[0]
        return f"M{join_points(upper_left)}L{join_points(upper_right, lower_right, lower_left)}Z"

    start, *others = values
    command = "C" if kind == "c" else "L"
    return f"M{join_points(start)}{command}{join_points(*others)}"


def join_points(*points: tuple[float, float]) -> str:
    return " ".join(f"{x:.2f} {y:.2f}" for x, y in points)


def to_css_color(color: tuple[float, ...] | None) -> str:
    if not color:
        return "none"

    red, green, blue = color if len(color) == 3 else (color[0],) * 3
    return f"#{round(red * 255):02x}{round(green * 255):02x}{round(blue * 255):02x}"


def has_hidden_text(page: pymupdf.Page) -> bool:
    hidden = 0
    total = 0

    for span in page.get_texttrace():
        total += len(span["chars"])
        hidden += len(span["chars"]) if span["type"] == HIDDEN_TEXT_TYPE else 0

    return hidden > total / 2


def write_text(page: pymupdf.Page, is_transparent: bool) -> Iterator[str]:
    for block in page.get_text("dict", flags=TEXT_FLAGS)["blocks"]:
        for line in block["lines"]:
            spans = [span for span in line["spans"] if span["text"]]
            if any(span["text"].strip() for span in spans):
                yield create_line(line, spans, is_transparent)


def create_line(line: dict, spans: list[dict], is_transparent: bool) -> str:
    size = max(span["size"] for span in spans)
    x, y = spans[0]["origin"]
    horizontal, vertical = line["dir"]
    styles = [
        f"top:{y - BASELINE_RATIO * size:.1f}pt",
        f"left:{x:.1f}pt",
        f"line-height:{size:.1f}pt",
    ]

    if abs(vertical) > 0.001 or horizontal < 0:
        angle = math.degrees(math.atan2(vertical, horizontal))
        styles.append(f"transform:rotate({angle:.1f}deg)")
        styles.append(f"transform-origin:0 {BASELINE_RATIO * size:.1f}pt")
    elif len("".join(span["text"] for span in spans).split()) >= MIN_JUSTIFIED_WORDS:
        styles.append(f"width:{line['bbox'][2] - x:.1f}pt")

    return f'<p style="{";".join(styles)}">{"".join(create_span(span, is_transparent) for span in spans)}</p>'


def create_span(span: dict, is_transparent: bool) -> str:
    text = escape(remove_illegal_xml_characters(span["text"]))
    color = "transparent" if is_transparent else f"#{span['color']:06x}"
    generic_family = get_generic_family(span)
    family = re.sub(r"[^\w -]", "", span["font"].split("+")[-1])
    styles = f"font-family:'{family}',{generic_family};font-size:{span['size']:.1f}pt;color:{color}"
    html = f'<span style="{styles}">{text}</span>'

    if span["flags"] & pymupdf.TEXT_FONT_ITALIC:
        html = f"<i>{html}</i>"
    if span["flags"] & pymupdf.TEXT_FONT_BOLD:
        html = f"<b>{html}</b>"

    return html


def get_generic_family(span: dict) -> str:
    if span["flags"] & pymupdf.TEXT_FONT_MONOSPACED:
        return "monospace"

    return "serif" if span["flags"] & pymupdf.TEXT_FONT_SERIFED else "sans-serif"


def write_links(page: pymupdf.Page) -> Iterator[str]:
    for link in page.get_links():
        address = link.get("uri", "")
        if not SAFE_LINK_PATTERN.match(address):
            continue

        rect = link["from"]
        position = f"left:{rect.x0:.1f}pt;top:{rect.y0:.1f}pt;width:{rect.width:.1f}pt;height:{rect.height:.1f}pt"
        yield f'<a href="{escape(address)}" rel="noopener noreferrer" style="{position}"></a>'
