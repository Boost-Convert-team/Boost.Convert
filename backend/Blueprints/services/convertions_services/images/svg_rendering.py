import base64
import logging
import re

import pymupdf
from lxml import etree

from Blueprints.services.convertions_services.images.image_loading import (
    PIXELS_IN_MEMORY,
    ImagePath,
    pixel_budget,
)
from Blueprints.services.convertions_services.images.svg_document import (
    INVALID_SVG_MESSAGE,
    SvgDocument,
    read_svg_document,
)


logger = logging.getLogger(__name__)

RENDER_TIMEOUT_MS = 30_000
SLOW_SVG_MESSAGE = "O SVG demorou demais para ser desenhado. Simplifique o desenho e tente novamente."
SIMPLE_TAGS = {"svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon", "title", "desc"}
SIMPLE_ATTRIBUTES = {
    "id", "version", "viewBox", "width", "height", "x", "y", "x1", "y1", "x2", "y2", "cx", "cy", "r", "rx", "ry",
    "d", "points", "transform", "fill", "stroke", "stroke-width", "stroke-linecap", "stroke-linejoin",
    "stroke-miterlimit", "fill-rule",
}
SIMPLE_COLOR_PATTERN = re.compile(r"(?!currentcolor|inherit|transparent)[a-z]+|#[0-9a-f]{3}|#[0-9a-f]{6}", re.IGNORECASE)


class BrowserUnavailableError(RuntimeError):
    pass


def render_svg_png(input_path: ImagePath) -> bytes:
    document = read_svg_document(input_path)

    if is_simple_drawing(document.root):
        with pixel_budget.reserve(document.width * document.height):
            return render_with_pymupdf(document)

    with pixel_budget.reserve(PIXELS_IN_MEMORY):
        try:
            return render_with_browser(document)
        except BrowserUnavailableError:
            logger.warning("Navegador indisponivel: SVG desenhado pelo PyMuPDF, com menos recursos.")
            return render_with_pymupdf(document)


def is_simple_drawing(root: etree._Element) -> bool:
    return all(is_simple_element(element) for element in root.iter(etree.Element))


def is_simple_element(element: etree._Element) -> bool:
    if etree.QName(element).localname not in SIMPLE_TAGS or not set(element.attrib) <= SIMPLE_ATTRIBUTES:
        return False

    return all(
        SIMPLE_COLOR_PATTERN.fullmatch(element.get(name, "none").strip())
        for name in ("fill", "stroke")
    )


def render_with_pymupdf(document: SvgDocument) -> bytes:
    try:
        with pymupdf.open(stream=document.content, filetype="svg") as drawing:
            page = drawing[0]
            matrix = pymupdf.Matrix(document.width / page.rect.width, document.height / page.rect.height)

            return page.get_pixmap(matrix=matrix, alpha=True).tobytes("png")
    except (pymupdf.FileDataError, pymupdf.mupdf.FzErrorBase) as error:
        raise ValueError(INVALID_SVG_MESSAGE) from error


def render_with_browser(document: SvgDocument) -> bytes:
    from playwright.sync_api import Error, sync_playwright

    with sync_playwright() as playwright:
        try:
            browser = playwright.chromium.launch(args=["--no-sandbox"], timeout=RENDER_TIMEOUT_MS)
        except Error as error:
            raise BrowserUnavailableError from error

        try:
            context = browser.new_context(
                java_script_enabled=False,
                offline=True,
                viewport={"width": document.width, "height": document.height},
            )
            context.route("**/*", lambda route: route.abort())
            page = context.new_page()
            page.set_content(build_svg_page(document), wait_until="load", timeout=RENDER_TIMEOUT_MS)

            return page.screenshot(type="png", omit_background=True, timeout=RENDER_TIMEOUT_MS)
        except Error as error:
            raise ValueError(SLOW_SVG_MESSAGE) from error
        finally:
            browser.close()


def build_svg_page(document: SvgDocument) -> str:
    image_data = base64.b64encode(document.content).decode("ascii")

    return (
        '<!doctype html><body style="margin:0;overflow:hidden">'
        f'<img style="display:block" width="{document.width}" height="{document.height}" '
        f'src="data:image/svg+xml;base64,{image_data}">'
    )
