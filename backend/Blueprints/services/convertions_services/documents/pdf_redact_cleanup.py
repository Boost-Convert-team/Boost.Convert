import re

import pymupdf

from Blueprints.services.convertions_services.documents.pdf_objects import list_objects, read_object
from Blueprints.services.convertions_services.documents.pdf_redact_terms import SensitiveData


REVEAL_MARGIN = 2000
REPLACEMENT = "(tarjado)"
UTF16_MARK = b"\xfe\xff"
UTF16_LITTLE_MARK = b"\xff\xfe"
UTF8_MARK = b"\xef\xbb\xbf"
FONT_COLLECTION_KEY = "/Registry"
ICON_ANNOTATIONS = {
    pymupdf.PDF_ANNOT_TEXT,
    pymupdf.PDF_ANNOT_FILE_ATTACHMENT,
    pymupdf.PDF_ANNOT_SOUND,
    pymupdf.PDF_ANNOT_MOVIE,
    pymupdf.PDF_ANNOT_RICH_MEDIA,
    pymupdf.PDF_ANNOT_SCREEN,
}
KEPT_LINK_KINDS = {pymupdf.LINK_GOTO, pymupdf.LINK_URI, pymupdf.LINK_NAMED}
KEPT_ACTIONS = {"/GoTo", "/URI", "/Named"}
KEPT_CATALOG_KEYS = {
    "Type",
    "Version",
    "Pages",
    "PageLabels",
    "PageLayout",
    "PageMode",
    "ViewerPreferences",
    "Names",
    "Dests",
    "Outlines",
    "Lang",
    "OCProperties",
    "OutputIntents",
}
KEPT_PAGE_KEYS = {
    "Type",
    "Parent",
    "Resources",
    "MediaBox",
    "CropBox",
    "BleedBox",
    "TrimBox",
    "ArtBox",
    "Rotate",
    "UserUnit",
    "Contents",
    "Group",
    "Annots",
}
KEPT_LINK_KEYS = {"Type", "Subtype", "Rect", "QuadPoints", "Border", "BS", "C", "H", "F", "A", "Dest"}
HIDDEN_DATA_KEYS = (
    "Metadata",
    "PieceInfo",
    "Thumb",
    "Alternates",
    "OPI",
    "AF",
    "AA",
    "SE",
    "ActualText",
    "Alt",
)
TAG_PROPERTIES = re.compile(rb"<<(?:[^<>()]|<[0-9A-Fa-f\s]*>|\((?:[^\\()]|\\.)*\)|<<[^<>]*>>)*>>\s*BDC\b", re.DOTALL)
NAMED_PROPERTIES = re.compile(rb"/(?!OC\s*/)([^\s/<>()\[\]]+)\s*/[^\s/<>()\[\]]+\s+BDC\b")
REPLACEMENT_TEXT = re.compile(
    r"/(?:ActualText|Alt|E)\s*(?:\((?:[^\\()]|\\.)*\)|<[0-9A-Fa-f\s]*>)|/(?:ActualText|Alt)\s*\d+ \d+ R",
    re.DOTALL,
)
TEXT_STRING = re.compile(r"<<|>>|\((?P<literal>(?:[^\\()]|\\.)*)\)|<(?P<hexadecimal>[0-9A-Fa-f\s]*)>", re.DOTALL)
ESCAPE = re.compile(r"\\([0-7]{1,3}|\r\n|.)", re.DOTALL)
ESCAPED_CHARACTERS = {"n": "\n", "r": "\r", "t": "\t", "b": "\b", "f": "\f", "\n": "", "\r": "", "\r\n": ""}

JPEG_START = b"\xff\xd8"
JPEG_PIXELS_MARKER = 0xDA
PHOTO_DETAIL_MARKERS = {0xE1, 0xED, 0xFE}

RawValue = tuple[int, str, str]


def flatten_annotations(document: pymupdf.Document) -> None:
    for page in document:
        for annotation in list(page.annots()):
            if annotation.type[0] in ICON_ANNOTATIONS:
                page.delete_annot(annotation)

    document.bake()


# Texto fora da área visível ou em camada desligada só aparece na busca depois disto.
def reveal_hidden_content(document: pymupdf.Document) -> list[RawValue]:
    changes = [(document.pdf_catalog(), "OCProperties", "null")]

    for xref in list_objects(document):
        if document.xref_get_key(xref, "Type")[1] == "/OCMD":
            changes.extend([(xref, "P", "null"), (xref, "VE", "null")])

    for page in document:
        box = page.mediabox + (-REVEAL_MARGIN, -REVEAL_MARGIN, REVEAL_MARGIN, REVEAL_MARGIN)
        whole_area = f"[{box.x0:g} {box.y0:g} {box.x1:g} {box.y1:g}]"
        changes.extend(
            [
                (page.xref, "MediaBox", whole_area),
                (page.xref, "CropBox", whole_area),
                (page.xref, "Rotate", "0"),
                (page.xref, "UserUnit", "1"),
            ]
        )

    original_values = [(xref, key, document.xref_get_key(xref, key)[1]) for xref, key, _value in changes]
    write_values(document, changes)

    return original_values


def write_values(document: pymupdf.Document, values: list[RawValue]) -> None:
    for xref, key, value in values:
        document.xref_set_key(xref, key, value)


# Sem isto, uma página continua guardando imagens e textos que só as outras páginas usam.
def drop_unused_resources(document: pymupdf.Document) -> None:
    for page in document:
        page.clean_contents(sanitize=True)

        for xref in [*page.get_contents(), *(form[0] for form in page.get_xobjects())]:
            drop_tag_properties(document, xref)


def drop_tag_properties(document: pymupdf.Document, stream_xref: int) -> None:
    contents = document.xref_stream(stream_xref) or b""

    if b"BDC" not in contents:
        return

    clean_contents = NAMED_PROPERTIES.sub(rb"/\1 BMC", TAG_PROPERTIES.sub(b" BMC", contents))

    if clean_contents != contents:
        document.update_stream(stream_xref, clean_contents)


def remove_unsafe_links(
    document: pymupdf.Document,
    page: pymupdf.Page,
    redacted_boxes: list[pymupdf.Rect],
    data: SensitiveData,
) -> None:
    kept_xrefs = [
        link["xref"]
        for link in page.get_links()
        if link["xref"] and is_safe_link(link, redacted_boxes, data)
    ]

    for xref in kept_xrefs:
        keep_only_keys(document, xref, KEPT_LINK_KEYS)

    annotations = " ".join(f"{xref} 0 R" for xref in kept_xrefs)
    document.xref_set_key(page.xref, "Annots", f"[{annotations}]" if kept_xrefs else "null")


def is_safe_link(link: dict, redacted_boxes: list[pymupdf.Rect], data: SensitiveData) -> bool:
    if link["kind"] not in KEPT_LINK_KINDS or data.is_in_address(link.get("uri") or ""):
        return False

    return not any(box.intersects(link["from"]) for box in redacted_boxes)


def remove_hidden_data(document: pymupdf.Document, data: SensitiveData) -> None:
    catalog_xref = document.pdf_catalog()
    named_destinations = document.xref_get_key(catalog_xref, "Names/Dests")[1]

    document.xref_set_key(-1, "Info", "null")
    keep_only_keys(document, catalog_xref, KEPT_CATALOG_KEYS)
    document.xref_set_key(
        catalog_xref,
        "Names",
        "null" if named_destinations == "null" else f"<</Dests {named_destinations}>>",
    )

    for page_index in range(document.page_count):
        keep_only_keys(document, document.page_xref(page_index), KEPT_PAGE_KEYS)

    for xref in list_objects(document):
        clean_object(document, xref, data)

        if document.xref_get_key(xref, "Filter")[1] == "/DCTDecode":
            clean_photo(document, xref)


def keep_only_keys(document: pymupdf.Document, xref: int, kept_keys: set[str]) -> None:
    for key in document.xref_get_keys(xref):
        if key not in kept_keys:
            document.xref_set_key(xref, key, "null")


def clean_object(document: pymupdf.Document, xref: int, data: SensitiveData) -> None:
    source = read_object(document, xref)

    for key in HIDDEN_DATA_KEYS:
        if f"/{key}" in source and document.xref_get_key(xref, key)[0] != "null":
            document.xref_set_key(xref, key, "null")

    if "/A" in source and has_unsafe_action(document, xref):
        document.xref_set_key(xref, "A", "null")

    source = read_object(document, xref)
    clean_source = redact_strings(REPLACEMENT_TEXT.sub("", source), data)

    if clean_source != source:
        document.update_object(xref, clean_source)


def clean_photo(document: pymupdf.Document, xref: int) -> None:
    jpeg = document.xref_stream_raw(xref)
    clean_jpeg = drop_photo_details(jpeg)

    if clean_jpeg == jpeg:
        return

    decoding = document.xref_get_key(xref, "DecodeParms")[1]
    document.update_stream(xref, clean_jpeg, compress=False)
    document.xref_set_key(xref, "Filter", "/DCTDecode")
    document.xref_set_key(xref, "DecodeParms", decoding)


# A foto do celular guarda autor, comentário e localização dentro do próprio JPEG.
def drop_photo_details(jpeg: bytes) -> bytes:
    if not jpeg.startswith(JPEG_START):
        return jpeg

    kept_parts = [JPEG_START]
    position = len(JPEG_START)

    while jpeg[position : position + 1] == b"\xff" and jpeg[position + 1] != JPEG_PIXELS_MARKER:
        segment_end = position + 2 + int.from_bytes(jpeg[position + 2 : position + 4])

        if jpeg[position + 1] not in PHOTO_DETAIL_MARKERS:
            kept_parts.append(jpeg[position:segment_end])

        position = segment_end

    return b"".join([*kept_parts, jpeg[position:]])


def has_unsafe_action(document: pymupdf.Document, xref: int) -> bool:
    action = document.xref_get_key(xref, "A/S")[1]

    return action not in KEPT_ACTIONS | {"null"} or document.xref_get_key(xref, "A/Next")[0] != "null"


def redact_strings(source: str, data: SensitiveData) -> str:
    if FONT_COLLECTION_KEY in source or ("(" not in source and re.search(r"<[0-9A-Fa-f]", source) is None):
        return source

    return TEXT_STRING.sub(lambda match: redact_string(match, data), source)


def redact_string(match: re.Match[str], data: SensitiveData) -> str:
    text = read_text_string(match)

    if not data.is_in(text) and not data.is_in_address(text):
        return match[0]

    return REPLACEMENT


def read_text_string(match: re.Match[str]) -> str:
    if match["hexadecimal"] is not None:
        digits = "".join(match["hexadecimal"].split())
        return decode_text(bytes.fromhex(digits + "0" * (len(digits) % 2)))

    if match["literal"] is not None:
        return decode_text(ESCAPE.sub(read_escape, match["literal"]).encode("latin-1", "replace"))

    return ""


def read_escape(match: re.Match[str]) -> str:
    escaped = match[1]

    if escaped.isdigit():
        return chr(int(escaped, 8) % 256)

    return ESCAPED_CHARACTERS.get(escaped, escaped)


def decode_text(content: bytes) -> str:
    if content.startswith(UTF16_MARK):
        return content[2:].decode("utf-16-be", "replace")

    if content.startswith(UTF16_LITTLE_MARK):
        return content[2:].decode("utf-16-le", "replace")

    if content.startswith(UTF8_MARK):
        return content[3:].decode("utf-8", "replace")

    return content.decode("latin-1")


def has_sensitive_strings(document: pymupdf.Document, data: SensitiveData) -> bool:
    return any(
        redact_strings(source, data) != source
        for source in (read_object(document, xref) for xref in list_objects(document))
    )
