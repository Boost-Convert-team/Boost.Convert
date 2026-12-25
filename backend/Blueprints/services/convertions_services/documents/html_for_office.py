import re

from lxml import etree, html


UNSUPPORTED_TAGS = ("script", "iframe", "object", "embed", "link", "base", "noscript", "template", "video", "audio")
TABLE_BORDER_CSS_PATTERN = re.compile(r"\b(?:td|th|table)\b[^{}]*\{[^}]*\bborder(?!-)[^;}]*(?:solid|dashed|dotted|double)")
EMBEDDED_IMAGE_PREFIX = "data:image/"


def build_office_html(content: str) -> str:
    """Deixa o HTML autocontido: sem script, moldura nem arquivo externo."""

    root = html.document_fromstring(
        content.encode("utf-8", errors="replace"),
        parser=html.HTMLParser(encoding="utf-8", no_network=True, huge_tree=True, remove_comments=True),
    )

    for element in list(root.iter(*UNSUPPORTED_TAGS)):
        element.drop_tree()

    for meta in list(root.iter("meta")):
        meta.drop_tree()

    for image in list(root.iter("img")):
        replace_external_image(image)

    if TABLE_BORDER_CSS_PATTERN.search(" ".join(style.text or "" for style in root.iter("style"))):
        set_table_borders(root)

    return etree.tostring(root, encoding="ascii", method="html", doctype="<!DOCTYPE html>").decode("ascii")


def replace_external_image(image) -> None:
    if (image.get("src") or "").strip().lower().startswith(EMBEDDED_IMAGE_PREFIX):
        return

    alternative_text = image.get("alt") or ""
    image.tail = f"{alternative_text}{image.tail or ''}"
    image.drop_tree()


def set_table_borders(root) -> None:
    for table in root.iter("table"):
        if table.get("border") is None:
            table.set("border", "1")
            table.set("cellspacing", "0")


def remove_page_metadata(content: str) -> str:
    """O html2docx escreve o título e o CSS da página como se fossem texto."""

    root = html.document_fromstring(content)

    for element in list(root.iter("head", "style")):
        if element.getparent() is not None:
            element.drop_tree()

    return etree.tostring(root, encoding="unicode", method="html")
