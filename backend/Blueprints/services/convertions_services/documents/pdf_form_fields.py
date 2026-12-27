import re

import pymupdf


REFERENCE_PATTERN = re.compile(r"(\d+) 0 R")


# O xref_set_key grava um valor inválido quando o AcroForm fica em um objeto separado do catálogo.
def inline_form(document: pymupdf.Document) -> None:
    catalog = document.pdf_catalog()

    if document.xref_get_key(catalog, "AcroForm")[0] == "xref":
        document.xref_set_key(catalog, "AcroForm", read_dictionary(document, catalog, "AcroForm"))


# O select() do PyMuPDF apaga o AcroForm e os campos preenchíveis param de funcionar.
def select_pages_keeping_form(document: pymupdf.Document, page_indexes: list[int]) -> None:
    inline_form(document)
    form_type, form_value = document.xref_get_key(document.pdf_catalog(), "AcroForm")
    field_xrefs = read_references(document, document.pdf_catalog(), "AcroForm/Fields")

    document.select(page_indexes)

    if form_type == "null":
        return

    visible_xrefs = {widget.xref for page in document for widget in page.widgets()}
    kept_fields = [xref for xref in field_xrefs if keep_visible_field(document, xref, visible_xrefs)]

    document.xref_set_key(document.pdf_catalog(), "AcroForm", form_value)
    document.xref_set_key(document.pdf_catalog(), "AcroForm/Fields", format_references(kept_fields))


def keep_visible_field(document: pymupdf.Document, xref: int, visible_xrefs: set[int]) -> bool:
    if xref in visible_xrefs:
        return True

    kids = read_references(document, xref, "Kids")
    kept_kids = [kid for kid in kids if keep_visible_field(document, kid, visible_xrefs)]

    if len(kept_kids) < len(kids):
        document.xref_set_key(xref, "Kids", format_references(kept_kids))

    return bool(kept_kids)


def read_references(document: pymupdf.Document, xref: int, key: str) -> list[int]:
    value_type, value = document.xref_get_key(xref, key)

    if value_type == "xref":
        value = document.xref_object(int(value.split()[0]))

    return [int(reference) for reference in REFERENCE_PATTERN.findall(value)]


def read_dictionary(document: pymupdf.Document, xref: int, key: str) -> str:
    value_type, value = document.xref_get_key(xref, key)

    if value_type == "xref":
        return document.xref_object(int(value.split()[0]))

    return value


def format_references(xrefs: list[int]) -> str:
    return "[" + " ".join(f"{xref} 0 R" for xref in xrefs) + "]"
