import os
import re
import shutil
import tempfile
from pathlib import Path

import pymupdf
from PIL import Image

from Blueprints.services.convertions_services.documents.pdf_document import choose_garbage_level, open_pdf
from Blueprints.services.convertions_services.documents.pdf_image_compression import (
    CompressionLevel,
    PdfImage,
    can_become_jpeg,
    compress_image,
)
from Blueprints.services.convertions_services.documents.pdf_objects import remove_null_keys
from Blueprints.services.convertions_services.documents.pdf_ocr import (
    UNREADABLE_CHARACTER,
    has_invisible_text,
    page_needs_ocr,
)
from Blueprints.services.convertions_services.documents.pdf_ocr_image import BLANK_CONTRAST
from Blueprints.services.convertions_services.documents.pdf_process import BYTES_PER_MB, in_own_process
from Blueprints.services.convertions_services.documents.pdf_redact_cleanup import (
    RawValue,
    drop_unused_resources,
    flatten_annotations,
    has_sensitive_strings,
    remove_hidden_data,
    remove_unsafe_links,
    reveal_hidden_content,
    write_values,
)
from Blueprints.services.convertions_services.documents.pdf_redact_terms import PATTERNS_BY_OPTION, SensitiveData
from Blueprints.services.convertions_services.documents.pdf_redact_text import (
    TEXT_FLAGS,
    SensitiveRun,
    SplitData,
    TextLine,
    build_page_text,
    build_runs,
    find_letter_keys,
    find_split_data,
    join_boxes,
    list_letter_places,
    read_text_lines,
)
from i18n.markers import translatable


DEFAULT_PATTERNS = "cpf_cnpj"
MAX_TERMS_CHARACTERS = 500
MAX_LISTED_PAGES = 15
MIN_UNREADABLE_CHARACTERS = 5
BLACK = (0, 0, 0)
ORIGINAL_SIZE_LEVEL = CompressionLevel(dpi=100_000, jpeg_quality=88)
ONE_PAGE_LABEL = translatable("a página {pages}")
MANY_PAGES_LABEL = translatable("as páginas {pages}")
MORE_PAGES_LABEL = translatable("as páginas {pages} e mais {count}")
MISSING_DATA_MESSAGE = "Digite o que quer esconder ou escolha um tipo de dado, como CPF e CNPJ."
NOTHING_FOUND_MESSAGE = "Nenhum CPF, CNPJ ou outro dado escolhido foi encontrado no texto do PDF. Nada foi escondido."
LEAK_MESSAGE = (
    "Não foi possível apagar todos os dados deste PDF com segurança, por isso o arquivo não foi entregue. "
    "Passe o PDF por PDF para JPG, JPG para PDF e OCR e tente de novo."
)


@in_own_process(above_bytes=1 * BYTES_PER_MB)
def convert_pdf_redact(input_path, output_path, options=None):
    data = get_sensitive_data(options or {})

    with tempfile.TemporaryDirectory() as folder:
        revealed_path = Path(folder) / "aberto.pdf"
        redacted_path = Path(folder) / "tarjado.pdf"
        original_values = save_revealed_copy(input_path, revealed_path)

        with open_pdf(revealed_path) as document:
            drop_unused_resources(document)
            ensure_readable_text(document)
            redact_document(document, data)
            write_values(document, original_values)
            remove_hidden_data(document, data)
            remove_null_keys(document)
            document.save(redacted_path, garbage=choose_garbage_level(document), deflate=True)

        ensure_nothing_left(redacted_path, data)
        shutil.copyfile(redacted_path, output_path)


# As camadas desligadas só passam a aparecer quando o arquivo é aberto de novo.
def save_revealed_copy(input_path: str | os.PathLike[str], revealed_path: Path) -> list[RawValue]:
    with open_pdf(input_path) as document:
        flatten_annotations(document)
        prepare_scanned_pages(document)
        original_values = reveal_hidden_content(document)
        document.save(revealed_path)

    return original_values


def get_sensitive_data(options: dict) -> SensitiveData:
    text = str(options.get("redact_terms") or "").strip()
    patterns = PATTERNS_BY_OPTION.get(
        str(options.get("redact_patterns") or DEFAULT_PATTERNS),
        PATTERNS_BY_OPTION[DEFAULT_PATTERNS],
    )

    if len(text) > MAX_TERMS_CHARACTERS:
        raise ValueError(f"A lista do que esconder aceita até {MAX_TERMS_CHARACTERS} caracteres.")

    terms = [term.strip() for term in re.split(r"[;\n]", text) if term.strip()]

    if not terms and not patterns:
        raise ValueError(MISSING_DATA_MESSAGE)

    return SensitiveData(terms, patterns)


def prepare_scanned_pages(document: pymupdf.Document) -> None:
    scanned_pages = []

    for page in document:
        if not page_needs_ocr(page):
            continue

        if is_blank(page):
            erase_page(page)
        else:
            scanned_pages.append(page.number + 1)

    if scanned_pages:
        raise ValueError(
            f"Não dá para conferir {describe_pages(scanned_pages)}: só há imagem, sem texto para buscar. "
            "Passe o PDF antes na ferramenta OCR: PDF pesquisável. "
            "Se for só foto, separe com Remover páginas do PDF."
        )


def is_blank(page: pymupdf.Page) -> bool:
    pixmap = page.get_pixmap(colorspace=pymupdf.csGRAY, alpha=False)
    darkest, lightest = Image.frombytes("L", (pixmap.width, pixmap.height), pixmap.samples).getextrema()

    return lightest - darkest < BLANK_CONTRAST


def erase_page(page: pymupdf.Page) -> None:
    page.parent.xref_set_key(page.xref, "Contents", "null")
    page.parent.xref_set_key(page.xref, "Resources", "<<>>")


def describe_pages(page_numbers: list[int]) -> str:
    listed_pages = ", ".join(str(number) for number in page_numbers[:MAX_LISTED_PAGES])

    if len(page_numbers) == 1:
        return ONE_PAGE_LABEL.format(pages=listed_pages)

    if len(page_numbers) > MAX_LISTED_PAGES:
        return MORE_PAGES_LABEL.format(pages=listed_pages, count=len(page_numbers) - MAX_LISTED_PAGES)

    return MANY_PAGES_LABEL.format(pages=listed_pages)


def ensure_readable_text(document: pymupdf.Document) -> None:
    unreadable_text = UNREADABLE_CHARACTER * MIN_UNREADABLE_CHARACTERS
    unreadable_pages = [
        page.number + 1
        for page in document
        if unreadable_text in page.get_text("text", flags=TEXT_FLAGS) and not has_invisible_text(page)
    ]

    if unreadable_pages:
        raise ValueError(
            f"Não dá para ler {describe_pages(unreadable_pages)}: a fonte do PDF está incompleta. "
            "Passe o PDF por PDF para JPG, JPG para PDF e OCR: PDF pesquisável, e use o resultado aqui."
        )


def redact_document(document: pymupdf.Document, data: SensitiveData) -> None:
    found_terms: set[str] = set()
    found_anything = False
    split_before = SplitData()
    next_lines = read_text_lines(document[0])

    for page in document:
        lines = next_lines
        next_lines = read_next_lines(document, page.number)
        page_text = build_page_text(lines)
        split_after = find_split_data(lines, next_lines, data)
        letter_keys = find_letter_keys(page_text, data) | split_before.next_keys | split_after.first_keys
        runs = build_runs(lines, letter_keys)
        redacted_boxes = redact_page(page, runs) if runs else []

        remove_unsafe_links(document, page, redacted_boxes, data)
        found_terms |= data.find_terms(page_text.text) | split_after.terms
        found_anything = found_anything or bool(runs)
        split_before = split_after

    ensure_everything_found(data, found_terms, found_anything)


def read_next_lines(document: pymupdf.Document, page_number: int) -> list[TextLine]:
    return read_text_lines(document[page_number + 1]) if page_number + 1 < document.page_count else []


def ensure_everything_found(data: SensitiveData, found_terms: set[str], found_anything: bool) -> None:
    missing_terms = [term for term in data.term_expressions if term not in found_terms]

    if missing_terms:
        raise ValueError(
            f'Não encontramos no texto do PDF: "{"; ".join(missing_terms)}". Nada foi escondido. '
            "Confira a escrita ou tire da lista e tente de novo."
        )

    if not found_anything:
        raise ValueError(NOTHING_FOUND_MESSAGE)


# Texto invisível é sempre a leitura de um desenho: imagem ou letras convertidas em curvas.
def redact_page(page: pymupdf.Page, runs: list[SensitiveRun]) -> list[pymupdf.Rect]:
    has_drawn_text = has_invisible_text(page)
    picture_boxes = [page.rect] if has_drawn_text else [pymupdf.Rect(info["bbox"]) for info in page.get_image_info()]
    bars = [bar for run in runs for bar in run.get_bars(picture_boxes)]
    first_new_xref = page.parent.xref_length()

    erase_letters(page, [mark for run in runs for mark in run.get_marks()])
    remaining_places = list_letter_places(read_text_lines(page))
    erase_letters(page, [mark for run in runs if run.is_in(remaining_places) for mark in run.get_baseline_marks()])

    for bar in bars:
        page.add_redact_annot(bar, fill=BLACK, cross_out=False)

    page.apply_redactions(
        images=pymupdf.PDF_REDACT_IMAGE_PIXELS,
        graphics=pymupdf.PDF_REDACT_LINE_ART_REMOVE_IF_COVERED,
        text=pymupdf.PDF_REDACT_TEXT_NONE,
    )
    compress_new_images(page, first_new_xref)

    if has_drawn_text and has_drawn_letters(page, bars):
        raise ValueError(LEAK_MESSAGE)

    return bars


def erase_letters(page: pymupdf.Page, marks: list[pymupdf.Rect]) -> None:
    if not marks:
        return

    for mark in marks:
        page.add_redact_annot(mark, fill=False, cross_out=False)

    page.apply_redactions(
        images=pymupdf.PDF_REDACT_IMAGE_NONE,
        graphics=pymupdf.PDF_REDACT_LINE_ART_NONE,
        text=pymupdf.PDF_REDACT_TEXT_REMOVE,
    )


# Letra convertida em desenho não é texto: a tarja só a cobriria, e bastaria apagar a tarja para ler.
def has_drawn_letters(page: pymupdf.Page, bars: list[pymupdf.Rect]) -> bool:
    return any(
        bar.contains(point_box)
        for drawing in page.get_drawings()
        for item in drawing["items"]
        if item[0] == "c"
        for point_box in [join_boxes([(*point, *point) for point in item[1:]])]
        for bar in bars
    )


# A tarja grava a imagem sem compressão JPEG, e um escaneado de 1 MB passaria de 20 MB.
def compress_new_images(page: pymupdf.Page, first_new_xref: int) -> None:
    for xref, _mask, width, height, bits, color_space, _alternate, _name, filters in page.get_images():
        image = PdfImage(xref, (width, height), bits, color_space, filters, displayed_dpi=1)

        if xref >= first_new_xref and can_become_jpeg(page.parent, image):
            compress_image(page.parent, image, ORIGINAL_SIZE_LEVEL)


def ensure_nothing_left(path: Path, data: SensitiveData) -> None:
    with open_pdf(path) as document:
        if has_sensitive_strings(document, data):
            raise ValueError(LEAK_MESSAGE)

        reveal_hidden_content(document)

        next_lines = read_text_lines(document[0])

        for page_number in range(document.page_count):
            lines = next_lines
            next_lines = read_next_lines(document, page_number)

            if data.is_in(build_page_text(lines).text) or find_split_data(lines, next_lines, data).first_keys:
                raise ValueError(LEAK_MESSAGE)
