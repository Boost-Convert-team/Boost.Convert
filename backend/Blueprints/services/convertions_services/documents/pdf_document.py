import contextlib
import os

import pymupdf


BROKEN_PDF_MESSAGE = "O PDF está corrompido ou incompleto e não pôde ser lido."
PROTECTED_PDF_MESSAGE = "O PDF está protegido por senha. Remova a senha na ferramenta Desbloquear PDF e envie de novo."
MAX_DEDUPLICATED_OBJECTS = 6000
REMOVE_UNUSED = 2
REMOVE_DUPLICATES = 4


def open_pdf(path: str | os.PathLike[str]) -> pymupdf.Document:
    document = open_any_pdf(path)

    try:
        if document.needs_pass:
            raise ValueError(PROTECTED_PDF_MESSAGE)

        repair_before_editing(document)
        ensure_every_page(document)
    except ValueError:
        document.close()
        raise

    return document


def open_any_pdf(path: str | os.PathLike[str]) -> pymupdf.Document:
    try:
        document = pymupdf.open(path, filetype="pdf")
    except (RuntimeError, ValueError) as exc:
        raise ValueError(BROKEN_PDF_MESSAGE) from exc

    if document.is_pdf:
        return document

    document.close()
    raise ValueError(BROKEN_PDF_MESSAGE)


# O MuPDF só conserta o arquivo ao ler um objeto quebrado e, nessa hora, descarta as edições já feitas.
def repair_before_editing(document: pymupdf.Document) -> None:
    for xref in range(1, document.xref_length()):
        if document.is_repaired:
            return

        with contextlib.suppress(Exception):
            document.xref_get_key(xref, "Type")


def ensure_every_page(document: pymupdf.Document) -> None:
    if not has_every_page(document):
        raise ValueError(BROKEN_PDF_MESSAGE)


def has_every_page(document: pymupdf.Document) -> bool:
    if document.page_count == 0:
        return False

    if not document.is_repaired:
        return True

    try:
        return all(is_page_readable(document, page_index) for page_index in range(document.page_count))
    except (RuntimeError, ValueError):
        return False


def is_page_readable(document: pymupdf.Document, page_index: int) -> bool:
    page = document[page_index]

    return document.xref_get_key(page.xref, "Type")[1] == "/Page" and all(
        document.xref_is_stream(contents_xref) for contents_xref in page.get_contents()
    )


# A busca por objetos repetidos compara todos com todos: 20 mil objetos levam 25 s.
# Ela também junta camadas de mesmo nome, e uma camada visível some junto com a oculta.
def choose_garbage_level(document: pymupdf.Document, max_objects: int = MAX_DEDUPLICATED_OBJECTS) -> int:
    if document.xref_length() > max_objects or document.get_ocgs():
        return REMOVE_UNUSED

    return REMOVE_DUPLICATES
