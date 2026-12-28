import re

import pymupdf

from Blueprints.services.convertions_services.documents.pdf_form_fields import (
    format_references,
    read_dictionary,
    read_key,
    read_references,
    select_pages_keeping_form,
)
from Blueprints.services.convertions_services.documents.pdf_outline import select_outline, set_outline


ESCAPED_CHARACTER = re.compile(rb"#([0-9A-Fa-f]{2})")
NAME_PATTERN = re.compile(rb"/([^\s\0/<>\[\](){}%]+)")
NAMED_REFERENCE_PATTERN = re.compile(rb"/([^\s\0/<>\[\](){}%]+)\s+(\d+) \d+ R")


def select_pages_without_leftovers(document: pymupdf.Document, page_indexes: list[int]) -> None:
    outline = document.get_toc()
    original_page_xrefs = get_page_xrefs(document)

    select_pages_keeping_form(document, page_indexes)

    document.set_toc([])
    set_outline(document, select_outline(outline, page_indexes))
    drop_document_wide_data(document)
    drop_discarded_pages(document, original_page_xrefs - get_page_xrefs(document))
    drop_inherited_resources(document)
    drop_unused_drawings(document)


def get_page_xrefs(document: pymupdf.Document) -> set[int]:
    return {document.page_xref(page_index) for page_index in range(document.page_count)}


# A árvore de acessibilidade e o XFA guardam texto e valores de todas as páginas do original.
def drop_document_wide_data(document: pymupdf.Document) -> None:
    catalog = document.pdf_catalog()
    document.xref_set_key(catalog, "StructTreeRoot", "null")
    document.xref_set_key(catalog, "MarkInfo", "null")

    if document.xref_get_key(catalog, "AcroForm")[0] == "null":
        return

    document.xref_set_key(catalog, "AcroForm/XFA", "null")
    keep_calculation_order(document, catalog)


def keep_calculation_order(document: pymupdf.Document, catalog: int) -> None:
    calculated_fields = read_references(document, catalog, "AcroForm/CO")

    if not calculated_fields:
        return

    kept_fields = find_field_tree(document, read_references(document, catalog, "AcroForm/Fields"))
    kept_order = [xref for xref in calculated_fields if xref in kept_fields]
    document.xref_set_key(catalog, "AcroForm/CO", format_references(kept_order))


def find_field_tree(document: pymupdf.Document, field_xrefs: list[int]) -> set[int]:
    found_fields: set[int] = set()
    pending_fields = list(field_xrefs)

    while pending_fields:
        xref = pending_fields.pop()

        if xref not in found_fields:
            found_fields.add(xref)
            pending_fields.extend(read_references(document, xref, "Kids"))

    return found_fields


# Links, artigos e anotações podem continuar apontando para a página e mantê-la no arquivo.
def drop_discarded_pages(document: pymupdf.Document, page_xrefs: set[int]) -> None:
    for page_xref in page_xrefs:
        document.update_object(page_xref, "null")


# Um campo de formulário repetido em várias páginas traz junto as páginas dos outros campos.
def drop_pages_outside_the_tree(document: pymupdf.Document) -> None:
    all_pages = {
        xref
        for xref in range(1, document.xref_length())
        if read_key(document, xref, "Type")[1] == "/Page"
    }

    drop_discarded_pages(document, all_pages - get_page_xrefs(document))


# O select() já copiou para cada página os recursos que ela herdava.
def drop_inherited_resources(document: pymupdf.Document) -> None:
    page_tree_reference = document.xref_get_key(document.pdf_catalog(), "Pages")[1]
    document.xref_set_key(int(page_tree_reference.split()[0]), "Resources", "null")


# Vários programas usam uma só lista de imagens para o PDF inteiro.
def drop_unused_drawings(document: pymupdf.Document) -> None:
    visited_forms: set[int] = set()

    for page in document:
        if has_drawings(document, page.xref):
            keep_used_drawings(document, page.xref, page.read_contents(), visited_forms)


def keep_used_drawings(
    document: pymupdf.Document,
    owner_xref: int,
    content: bytes,
    visited_forms: set[int],
) -> None:
    drawings = read_drawings(document, owner_xref)
    used_drawings = find_used_drawings(document, drawings, content)

    if len(used_drawings) < len(drawings):
        set_own_drawings(document, owner_xref, used_drawings)

    for xref in used_drawings.values():
        if xref not in visited_forms and has_drawings(document, xref):
            visited_forms.add(xref)
            keep_used_drawings(document, xref, document.xref_stream(xref), visited_forms)


def has_drawings(document: pymupdf.Document, owner_xref: int) -> bool:
    return document.xref_get_key(owner_xref, "Resources/XObject")[0] != "null"


def read_drawings(document: pymupdf.Document, owner_xref: int) -> dict[bytes, int]:
    drawings_text = read_dictionary(document, owner_xref, "Resources/XObject")

    return {
        unescape_name(name): int(xref)
        for name, xref in NAMED_REFERENCE_PATTERN.findall(drawings_text.encode())
    }


def find_used_drawings(
    document: pymupdf.Document,
    drawings: dict[bytes, int],
    content: bytes,
) -> dict[bytes, int]:
    used_drawings: dict[bytes, int] = {}
    pending_contents = [content]

    while pending_contents:
        names = {unescape_name(name) for name in NAME_PATTERN.findall(pending_contents.pop())}

        for name in (names & drawings.keys()) - used_drawings.keys():
            used_drawings[name] = drawings[name]

            if is_form_without_resources(document, drawings[name]):
                pending_contents.append(document.xref_stream(drawings[name]))

    return used_drawings


def is_form_without_resources(document: pymupdf.Document, xref: int) -> bool:
    return (
        document.xref_get_key(xref, "Subtype")[1] == "/Form"
        and document.xref_get_key(xref, "Resources")[0] == "null"
    )


def set_own_drawings(document: pymupdf.Document, owner_xref: int, drawings: dict[bytes, int]) -> None:
    drawings_text = " ".join(f"/{escape_name(name)} {xref} 0 R" for name, xref in drawings.items())
    resources_text = read_dictionary(document, owner_xref, "Resources")
    resources_xref = document.get_new_xref()

    document.update_object(resources_xref, resources_text)
    document.xref_set_key(resources_xref, "XObject", f"<<{drawings_text}>>")
    document.xref_set_key(owner_xref, "Resources", f"{resources_xref} 0 R")


def unescape_name(name: bytes) -> bytes:
    return ESCAPED_CHARACTER.sub(lambda match: bytes.fromhex(match.group(1).decode()), name)


def escape_name(name: bytes) -> str:
    return "".join(chr(byte) if chr(byte).isalnum() and byte < 128 else f"#{byte:02X}" for byte in name)
