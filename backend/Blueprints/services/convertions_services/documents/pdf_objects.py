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
        if " null" not in read_object(document, xref):
            continue

        null_keys = [key for key in document.xref_get_keys(xref) if document.xref_get_key(xref, key)[0] == "null"]
        delete_keys(document, xref, null_keys)


# update_object apaga a imagem ou o texto guardado no objeto, e a página sai em branco.
def delete_keys(document: pymupdf.Document, xref: int, keys: list[str]) -> None:
    target = pymupdf.mupdf.pdf_load_object(pymupdf._as_pdf_document(document), xref)

    for key in keys:
        pymupdf.mupdf.pdf_dict_dels(target, key)
