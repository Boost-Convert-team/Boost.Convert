import base64
import io
import math
import re
from dataclasses import dataclass
from xml.parsers import expat

from lxml import etree

from Blueprints.services.convertions_services.images.image_loading import (
    IMAGE_TOO_LARGE_MESSAGE,
    PIXELS_IN_MEMORY,
    ImagePath,
    open_image_header,
)


SVG_NAMESPACE = "http://www.w3.org/2000/svg"
XLINK_HREF = "{http://www.w3.org/1999/xlink}href"
DEFAULT_SVG_SIZE = (612.0, 792.0)
MAX_SVG_SIDE = 10_000
MAX_SVG_PIXELS = 25_000_000
MAX_DRAWN_ELEMENTS = 300_000
MAX_NESTING_DEPTH = 256
LIBXML_TEXT_LIMIT = 10_000_000
LENGTH_PATTERN = re.compile(r"\s*([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)\s*(px|pt|pc|mm|cm|in|em|ex)?\s*", re.IGNORECASE)
PIXELS_PER_UNIT = {
    "px": 1,
    "pt": 96 / 72,
    "pc": 16,
    "mm": 96 / 25.4,
    "cm": 96 / 2.54,
    "in": 96,
    "em": 16,
    "ex": 8,
}

INVALID_SVG_MESSAGE = "O SVG está incompleto ou corrompido. Exporte o arquivo novamente e tente outra vez."
EMPTY_SVG_MESSAGE = "O SVG não tem largura e altura válidas. Exporte o arquivo novamente e tente outra vez."
EXTERNAL_IMAGE_MESSAGE = (
    "O SVG usa uma imagem externa, que não veio junto com o arquivo. "
    "Incorpore a imagem ao SVG e tente novamente."
)
IMAGE_TOO_LARGE_IN_SVG_MESSAGE = (
    f"As imagens dentro do SVG passam de {PIXELS_IN_MEMORY // 1_000_000} megapixels. "
    "Reduza as imagens e tente novamente."
)
COMPLEX_SVG_MESSAGE = "O SVG tem elementos demais para ser convertido. Simplifique o desenho e tente novamente."


@dataclass(frozen=True)
class SvgDocument:
    root: etree._Element
    width: int
    height: int

    @property
    def content(self) -> bytes:
        return etree.tostring(self.root, encoding="utf-8")


def read_svg_document(input_path: ImagePath) -> SvgDocument:
    with open(input_path, "rb") as file:
        root = parse_svg(add_missing_namespaces(file.read()))

    ensure_images_are_embedded(root)
    ensure_reasonable_complexity(root)
    width, height = get_svg_size(root)
    pixel_size = fit_pixel_size(width, height)

    if root.get("viewBox") is None:
        root.set("viewBox", f"0 0 {width:g} {height:g}")

    root.set("width", str(pixel_size[0]))
    root.set("height", str(pixel_size[1]))

    return SvgDocument(root, *pixel_size)


def add_missing_namespaces(content: bytes) -> bytes:
    attributes = b""

    if b"xmlns=" not in content and b"xmlns:svg=" not in content:
        attributes += f' xmlns="{SVG_NAMESPACE}"'.encode()

    if b"xlink:" in content and b"xmlns:xlink" not in content:
        attributes += b' xmlns:xlink="http://www.w3.org/1999/xlink"'

    if not attributes:
        return content

    return re.sub(rb"<svg\b", lambda match: match.group() + attributes, content, count=1)


def parse_svg(content: bytes) -> etree._Element:
    parser = etree.XMLParser(
        resolve_entities="internal",
        no_network=True,
        load_dtd=False,
        huge_tree=can_lift_parser_limits(content),
        remove_comments=True,
        remove_pis=True,
    )

    try:
        root = etree.fromstring(content, parser)
    except (etree.XMLSyntaxError, ValueError) as error:
        raise ValueError(INVALID_SVG_MESSAGE) from error

    if etree.QName(root).localname != "svg":
        raise ValueError(INVALID_SVG_MESSAGE)

    return root


def get_href(element: etree._Element) -> str:
    return (element.get("href") or element.get(XLINK_HREF) or "").strip()


def can_lift_parser_limits(content: bytes) -> bool:
    if len(content) <= LIBXML_TEXT_LIMIT or b"<!ENTITY" in content.replace(b"\x00", b""):
        return False

    ensure_shallow_nesting(content)

    return True


def ensure_shallow_nesting(content: bytes) -> None:
    depth = 0

    def enter_element(_name: str, _attributes: dict[str, str]) -> None:
        nonlocal depth
        depth += 1

        if depth > MAX_NESTING_DEPTH:
            raise ValueError(COMPLEX_SVG_MESSAGE)

    def leave_element(_name: str) -> None:
        nonlocal depth
        depth -= 1

    parser = expat.ParserCreate()
    parser.StartElementHandler = enter_element
    parser.EndElementHandler = leave_element

    try:
        parser.Parse(content, True)
    except expat.ExpatError as error:
        raise ValueError(INVALID_SVG_MESSAGE) from error


def ensure_images_are_embedded(root: etree._Element) -> None:
    embedded_pixels = 0

    for element in root.iter(etree.Element):
        href = get_href(element)

        if etree.QName(element).localname not in {"image", "feImage"} or not href or href.startswith("#"):
            continue

        if not href.startswith("data:"):
            raise ValueError(EXTERNAL_IMAGE_MESSAGE)

        embedded_pixels += count_embedded_pixels(href)

        if embedded_pixels > PIXELS_IN_MEMORY:
            raise ValueError(IMAGE_TOO_LARGE_IN_SVG_MESSAGE)


def count_embedded_pixels(data_uri: str) -> int:
    header, _separator, encoded_image = data_uri.partition(",")

    if not header.endswith(";base64") or header.startswith("data:image/svg"):
        return 0

    try:
        with open_image_header(io.BytesIO(base64.b64decode(encoded_image))) as image:
            return image.width * image.height
    except ValueError as error:
        if str(error) == IMAGE_TOO_LARGE_MESSAGE:
            raise

        return 0


def ensure_reasonable_complexity(root: etree._Element) -> None:
    elements_by_id = {element.get("id"): element for element in root.iter(etree.Element) if element.get("id")}
    pending = [(root, 1)]
    drawn_elements = 0

    while pending:
        element, depth = pending.pop()
        drawn_elements += 1

        if drawn_elements > MAX_DRAWN_ELEMENTS or depth > MAX_NESTING_DEPTH:
            raise ValueError(COMPLEX_SVG_MESSAGE)

        pending.extend((child, depth + 1) for child in element.iterchildren(etree.Element))

        if etree.QName(element).localname != "use":
            continue

        target = elements_by_id.get(get_href(element).removeprefix("#"))

        if target is not None:
            pending.append((target, depth + 1))


def get_svg_size(root: etree._Element) -> tuple[float, float]:
    width = parse_length(root.get("width"))
    height = parse_length(root.get("height"))
    view_box = parse_view_box(root.get("viewBox"))
    view_width, view_height = view_box or DEFAULT_SVG_SIZE

    if width is None and height is None:
        width, height = view_width, view_height
    elif width is None:
        width = height * view_width / view_height if view_box else view_width
    elif height is None:
        height = width * view_height / view_width if view_box else view_height

    if not (math.isfinite(width) and math.isfinite(height)) or min(width, height) <= 0:
        raise ValueError(EMPTY_SVG_MESSAGE)

    return width, height


def parse_length(value: str | None) -> float | None:
    match = LENGTH_PATTERN.fullmatch(value or "")

    if match is None:
        return None

    return float(match.group(1)) * PIXELS_PER_UNIT[(match.group(2) or "px").lower()]


def parse_view_box(value: str | None) -> tuple[float, float] | None:
    try:
        _x, _y, width, height = (float(part) for part in re.split(r"[\s,]+", (value or "").strip()))
    except ValueError:
        return None

    if not (math.isfinite(width) and math.isfinite(height)) or min(width, height) <= 0:
        return None

    return width, height


def fit_pixel_size(width: float, height: float) -> tuple[int, int]:
    scale = min(1.0, MAX_SVG_SIDE / max(width, height), math.sqrt(MAX_SVG_PIXELS / width / height))

    return max(1, round(width * scale)), max(1, round(height * scale))
