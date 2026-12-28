import shutil
import tempfile
from pathlib import Path

import pymupdf

from Blueprints.services.convertions_services.documents.ghostscript_runner import run_ghostscript
from Blueprints.services.convertions_services.documents.pdf_document import choose_garbage_level, open_pdf
from Blueprints.services.convertions_services.documents.pdf_objects import remove_null_keys
from Blueprints.services.convertions_services.documents.pdf_process import in_own_process
from Blueprints.services.convertions_services.documents.pdfa_conformance import (
    PdfaLevel,
    ensure_clean_conversion,
    ensure_pdfa,
)


PDFA_LEVELS = {
    "1b": PdfaLevel(1, "B"),
    "2b": PdfaLevel(2, "B"),
}
DEFAULT_PDFA_LEVEL = "2b"
PRINT_FLAG = "4"
AUTOMATIC_ACTIONS = ("OpenAction", "AA")
KEPT_METADATA = ("title", "author", "subject", "keywords", "creator", "creationDate")
MISSING_VALUE = ("null", "null")
ARCHIVABLE_ACTIONS = {"/URI", "/GoTo", "/GoToR", "/Named", "null"}
SRGB_PROFILE_PATH = Path(__file__).with_name("srgb_output_profile.icc")
PROLOGUE_TEMPLATE = """%!
/HighQualityJpeg << /QFactor 0.4 /Blend 1 /ColorTransform 1 /HSamples [1 1 1 1] /VSamples [1 1 1 1] >> def
<< /ColorACSImageDict HighQualityJpeg /GrayACSImageDict HighQualityJpeg >> setdistillerparams
[/_objdef {{SrgbProfile}} /type /stream /OBJ pdfmark
[{{SrgbProfile}} <</N 3>> /PUT pdfmark
[{{SrgbProfile}} <{profile}> /PUT pdfmark
[/_objdef {{PdfaIntent}} /type /dict /OBJ pdfmark
[{{PdfaIntent}} <<
  /Type /OutputIntent
  /S /GTS_PDFA1
  /DestOutputProfile {{SrgbProfile}}
  /OutputConditionIdentifier (sRGB)
>> /PUT pdfmark
[{{Catalog}} <</OutputIntents [{{PdfaIntent}}]>> /PUT pdfmark
"""
PDFA_ARGUMENTS = (
    "-sDEVICE=pdfwrite",
    "-r300",
    "-dPDFACompatibilityPolicy=1",
    "-sColorConversionStrategy=RGB",
    "-dPreserveDeviceN=false",
    "-dPassThroughJPXImages=false",
    "-dAutoRotatePages=/None",
)


@in_own_process(above_bytes=0)
def convert_pdf_pdfa(input_path, output_path, options=None):
    level = get_pdfa_level(options or {})

    with tempfile.TemporaryDirectory(prefix="boost-pdfa-") as work_dir:
        prepared_path = Path(work_dir, "prepared.pdf")
        archived_path = Path(work_dir, "archived.pdf")

        page_count = write_prepared_pdf(input_path, prepared_path)
        ensure_clean_conversion(write_archived_pdf(prepared_path, archived_path, level))

        with open_pdf(archived_path) as archived_document:
            ensure_pdfa(archived_document, level, page_count)

        shutil.move(archived_path, output_path)


def get_pdfa_level(options: dict) -> PdfaLevel:
    return PDFA_LEVELS.get(str(options.get("pdfa_level", "")), PDFA_LEVELS[DEFAULT_PDFA_LEVEL])


def write_prepared_pdf(input_path: str, prepared_path: Path) -> int:
    with open_pdf(input_path) as document:
        document.bake()
        remove_attachments(document)
        keep_archivable_links(document)
        blend_transparency_in_rgb(document)
        remove_automatic_actions(document)
        rewrite_metadata(document)
        remove_null_keys(document)
        document.save(prepared_path, garbage=choose_garbage_level(document), encryption=pymupdf.PDF_ENCRYPT_NONE)

        return document.page_count


def remove_attachments(document: pymupdf.Document) -> None:
    for name in document.embfile_names():
        document.embfile_del(name)


# O PDF/A só aceita anotações imprimíveis: sem a marca, o Ghostscript descarta os links.
def keep_archivable_links(document: pymupdf.Document) -> None:
    for page in document:
        for link_xref, *_details in page.annot_xrefs():
            if not link_xref:
                continue

            document.xref_set_key(link_xref, "F", PRINT_FLAG)

            if read_key(document, link_xref, "A/S")[1] not in ARCHIVABLE_ACTIONS:
                document.xref_set_key(link_xref, "A", "null")


# O Ghostscript converte as cores para RGB, mas deixa o espaço CMYK dos grupos de transparência.
def blend_transparency_in_rgb(document: pymupdf.Document) -> None:
    for xref in range(1, document.xref_length()):
        color_space_key = get_group_color_space_key(document, xref)

        if read_key(document, xref, color_space_key) == ("name", "/DeviceCMYK"):
            document.xref_set_key(xref, color_space_key, "/DeviceRGB")


def get_group_color_space_key(document: pymupdf.Document, xref: int) -> str:
    if read_key(document, xref, "Group")[0] == "dict":
        return "Group/CS"

    return "CS"


def read_key(document: pymupdf.Document, xref: int, name: str) -> tuple[str, str]:
    try:
        return document.xref_get_key(xref, name)
    except (ValueError, pymupdf.mupdf.FzErrorBase):
        return MISSING_VALUE


def remove_automatic_actions(document: pymupdf.Document) -> None:
    for name in AUTOMATIC_ACTIONS:
        document.xref_set_key(document.pdf_catalog(), name, "null")


# Campos vazios viram a palavra "null" no Ghostscript: a ficha é refeita só com o que está preenchido.
def rewrite_metadata(document: pymupdf.Document) -> None:
    metadata = {name: document.metadata[name] for name in KEPT_METADATA if document.metadata[name]}

    document.set_metadata({})
    document.set_metadata(metadata)


def write_archived_pdf(prepared_path: Path, archived_path: Path, level: PdfaLevel) -> str:
    prologue_path = prepared_path.with_name("prologue.ps")
    prologue_path.write_text(PROLOGUE_TEMPLATE.format(profile=SRGB_PROFILE_PATH.read_bytes().hex()))

    return run_ghostscript(
        [
            *PDFA_ARGUMENTS,
            f"-dPDFA={level.part}",
            f"-sOutputFile={archived_path}",
            str(prologue_path),
            str(prepared_path),
        ]
    )
