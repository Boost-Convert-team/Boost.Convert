import re

import pymupdf


# Em arquivos consertados há números de objeto sem nada: lê-los é erro.
def list_objects(document: pymupdf.Document) -> list[int]:
    return [xref for xref in range(1, document.xref_length()) if has_object(document, xref)]


def has_object(document: pymupdf.Document, xref: int) -> bool:
    try:
        document.xref_get_key(xref, "Type")
    except (RuntimeError, ValueError, pymupdf.mupdf.FzErrorBase):
        return False

    return True


def read_object(document: pymupdf.Document, xref: int) -> str:
    return document.xref_object(xref, compressed=True, ascii=True)


# O PyMuPDF apaga uma chave gravando null, e o Ghostscript deixa de desenhar a página com "/CropBox null".
def remove_null_keys(document: pymupdf.Document) -> None:
    for xref in list_objects(document):
        source = read_object(document, xref)

        if " null" not in source:
            continue

        clean_source = source

        for key in document.xref_get_keys(xref):
            if document.xref_get_key(xref, key)[0] == "null":
                clean_source = re.sub(rf"/{re.escape(key)} null(?![^\s/>])", "", clean_source)

        if clean_source != source:
            document.update_object(xref, clean_source)
