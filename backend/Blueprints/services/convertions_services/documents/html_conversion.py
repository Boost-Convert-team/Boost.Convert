import importlib
import io
import logging
import os
import re
import tempfile
import textwrap
from html.parser import HTMLParser
from pathlib import Path
from typing import Union

from lxml import etree

from Blueprints.services.convertions_services.documents.html_for_office import (
    build_office_html,
    remove_page_metadata,
)
from Blueprints.services.convertions_services.documents.libreoffice_service import run_libreoffice_conversion


logger = logging.getLogger(__name__)

HTML_INPUT_FILTER = "HTML (StarWriter)"
DOCX_OUTPUT_FILTER = "MS Word 2007 XML"
PAGE_LOAD_TIMEOUT_MS = 60_000
MAX_PAGE_HEIGHT_PIXELS = 3_000_000
PAGE_REFRESH_PATTERN = re.compile(r"<meta\b[^>]*http-equiv\s*=\s*[\"']?refresh[^>]*>", re.IGNORECASE)
CUSTOM_STYLE_PATTERN = re.compile(r"<style\b|\bstyle\s*=", re.IGNORECASE)
DEFAULT_TABLE_STYLE = "th,td{border:1px solid #d0d7de;padding:6px;vertical-align:top;}"

PathLike = Union[str, os.PathLike[str]]

_CHARSET_RE = re.compile(br"<meta[^>]+charset=[\"']?([A-Za-z0-9._-]+)", re.IGNORECASE)
_BLOCK_TAGS = {
    "address",
    "article",
    "aside",
    "blockquote",
    "div",
    "figcaption",
    "figure",
    "footer",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "header",
    "hr",
    "li",
    "main",
    "nav",
    "ol",
    "p",
    "pre",
    "section",
    "table",
    "tr",
    "ul",
}
_SKIP_TAGS = {"head", "script", "style", "svg"}


def read_html_document(input_path: PathLike) -> str:
    data = Path(input_path).read_bytes()

    if not data.strip():
        raise ValueError("O arquivo está vazio.")

    detected_charset = _detect_html_charset(data)
    encodings = [encoding for encoding in (detected_charset, "utf-8-sig", "utf-8", "cp1252", "latin-1") if encoding]

    for encoding in dict.fromkeys(encodings):
        try:
            return data.decode(encoding)
        except (LookupError, UnicodeDecodeError):
            continue

    return data.decode("utf-8", errors="replace")


def convert_html_to_docx(input_path: PathLike, output_path: PathLike) -> None:
    write_docx_from_html(read_html_document(input_path), output_path)


def write_docx_from_html(content: str, output_path: PathLike) -> None:
    try:
        write_docx_with_office(content, output_path)
    except (RuntimeError, etree.LxmlError):
        logger.warning("HTML convertido sem LibreOffice.", exc_info=True)
        write_docx_without_office(content, output_path)


def write_docx_with_office(content: str, output_path: PathLike) -> None:
    with tempfile.TemporaryDirectory(prefix="boost-html-") as temp_dir:
        source_path = Path(temp_dir) / "pagina.html"
        source_path.write_text(build_office_html(content), encoding="ascii")
        run_libreoffice_conversion(
            source_path,
            output_path,
            "docx",
            input_filter=HTML_INPUT_FILTER,
            output_filter=DOCX_OUTPUT_FILTER,
        )


def write_docx_without_office(content: str, output_path: PathLike) -> None:
    from docx import Document
    from html2docx import html2docx

    allow_only_inline_docx_images()

    try:
        converted = html2docx(remove_page_metadata(content), "")
        Path(output_path).write_bytes(converted.getvalue())
    except Exception:
        document = Document()
        for line in extract_plain_text(content).splitlines():
            document.add_paragraph(line.rstrip())
        document.save(output_path)


def convert_html_to_pdf(input_path: PathLike, output_path: PathLike, document_name: str) -> None:
    content = read_html_document(input_path)

    try:
        render_html_pdf_with_playwright(content, output_path, document_name)
    except HtmlTooLongError:
        raise
    except Exception:
        logger.warning("HTML convertido em PDF sem navegador.", exc_info=True)
        try:
            render_html_pdf_with_pymupdf_story(content, output_path)
        except Exception:
            render_text_pdf_fallback(content, output_path)


def allow_only_inline_docx_images() -> None:
    html2docx_module = importlib.import_module("html2docx.html2docx")
    html2docx_module.load_image = load_inline_docx_image


def load_inline_docx_image(src: str | None) -> io.BytesIO:
    from html2docx.image import load_inline_image, make_image

    source = (src or "").strip()
    if not source.startswith("data:"):
        return make_image(None)

    return make_image(load_inline_image(source))


class HtmlTooLongError(ValueError):
    def __init__(self) -> None:
        super().__init__("Esta página é longa demais para virar PDF. Divida o arquivo em partes menores e tente novamente.")


def ensure_printable_height(page) -> None:
    height = page.evaluate("Math.max(document.documentElement.scrollHeight, document.documentElement.offsetHeight)")

    if height > MAX_PAGE_HEIGHT_PIXELS:
        raise HtmlTooLongError


def ensure_page_title(page, document_name: str) -> None:
    page.evaluate("name => { document.title = document.title || name }", document_name)


def render_html_pdf_with_playwright(content: str, output_path: PathLike, document_name: str) -> None:
    from playwright.sync_api import sync_playwright

    html_content = build_printable_html(content)

    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(args=["--no-sandbox"])
        try:
            context = browser.new_context(java_script_enabled=False)
            context.route("**/*", lambda route: route.abort())
            page = context.new_page()
            page.set_content(html_content, wait_until="load", timeout=PAGE_LOAD_TIMEOUT_MS)
            page.emulate_media(media="print")
            ensure_printable_height(page)
            ensure_page_title(page, document_name)
            page.pdf(
                path=os.fspath(output_path),
                format="A4",
                print_background=True,
                prefer_css_page_size=True,
                margin={
                    "top": "16mm",
                    "right": "16mm",
                    "bottom": "16mm",
                    "left": "16mm",
                },
            )
            context.close()
        finally:
            browser.close()


def build_printable_html(content: str) -> str:
    content = PAGE_REFRESH_PATTERN.sub("", content)
    table_style = "" if CUSTOM_STYLE_PATTERN.search(content) else DEFAULT_TABLE_STYLE
    head_injection = (
        "<style>"
        "@page{size:A4;margin:16mm;}"
        "body{font-family:Arial,sans-serif;color:#111;line-height:1.45;}"
        "img,svg,video{max-width:100%;height:auto;}"
        "table{border-collapse:collapse;width:100%;}"
        f"{table_style}"
        "pre{white-space:pre-wrap;word-break:break-word;}"
        "code{font-family:Consolas,monospace;}"
        "a{color:#0b57d0;text-decoration:none;}"
        "</style>"
    )

    if re.search(r"<head\b[^>]*>", content, flags=re.IGNORECASE):
        return re.sub(r"(<head\b[^>]*>)", lambda match: match.group(1) + head_injection, content, count=1, flags=re.IGNORECASE)

    if re.search(r"<html\b[^>]*>", content, flags=re.IGNORECASE):
        return re.sub(r"(<html\b[^>]*>)", lambda match: f"{match.group(1)}<head>{head_injection}</head>", content, count=1, flags=re.IGNORECASE)

    return f"<!doctype html><html><head>{head_injection}</head><body>{content}</body></html>"


def render_html_pdf_with_pymupdf_story(content: str, output_path: PathLike) -> None:
    import pymupdf

    story = pymupdf.Story(build_printable_html(content))
    mediabox = pymupdf.paper_rect("a4")
    content_box = mediabox + (54, 54, -54, -54)

    def rectfn(_rect_number: int, _filled: pymupdf.Rect) -> tuple[pymupdf.Rect, pymupdf.Rect, None]:
        return mediabox, content_box, None

    document = story.write_with_links(rectfn)
    try:
        document.save(output_path)
    finally:
        document.close()


def render_text_pdf_fallback(content: str, output_path: PathLike) -> None:
    import pymupdf

    text = extract_plain_text(content).strip() or "Arquivo HTML sem texto visivel."
    document = pymupdf.open()
    page_width, page_height = pymupdf.paper_size("a4")
    margin = 54
    font_size = 11
    line_height = 15
    max_line_chars = 96

    page = document.new_page(width=page_width, height=page_height)
    y = margin

    for raw_line in text.splitlines():
        wrapped_lines = textwrap.wrap(raw_line, width=max_line_chars, replace_whitespace=False) or [""]
        for line in wrapped_lines:
            if y > page_height - margin:
                page = document.new_page(width=page_width, height=page_height)
                y = margin
            page.insert_text((margin, y), line, fontsize=font_size, fontname="helv")
            y += line_height
        y += 4

    document.save(output_path)
    document.close()


def extract_plain_text(content: str) -> str:
    parser = _HTMLTextExtractor()
    parser.feed(content)
    parser.close()
    return parser.get_text()


def _detect_html_charset(data: bytes) -> str | None:
    match = _CHARSET_RE.search(data[:4096])
    if not match:
        return None
    try:
        return match.group(1).decode("ascii", errors="ignore")
    except UnicodeDecodeError:
        return None


class _HTMLTextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip_depth = 0
        self.in_pre = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS:
            self.skip_depth += 1
            return
        if self.skip_depth:
            return
        if tag == "br":
            self._newline()
        elif tag == "li":
            self._newline()
            self.parts.append("- ")
        elif tag in _BLOCK_TAGS:
            self._newline()
        if tag == "pre":
            self.in_pre = True

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        if tag in _SKIP_TAGS and self.skip_depth:
            self.skip_depth -= 1
            return
        if self.skip_depth:
            return
        if tag == "pre":
            self.in_pre = False
        if tag in _BLOCK_TAGS:
            self._newline()

    def handle_data(self, data: str) -> None:
        if self.skip_depth:
            return
        if self.in_pre:
            self.parts.append(data)
            return

        collapsed = re.sub(r"\s+", " ", data)
        if not collapsed.strip():
            return
        if self.parts and not self.parts[-1].endswith((" ", "\n", "- ")):
            self.parts.append(" ")
        self.parts.append(collapsed.strip())

    def get_text(self) -> str:
        lines = []
        for line in "".join(self.parts).splitlines():
            line = line.rstrip()
            if line or (lines and lines[-1]):
                lines.append(line)
        return "\n".join(lines).strip()

    def _newline(self) -> None:
        if self.parts and not self.parts[-1].endswith("\n"):
            self.parts.append("\n")
