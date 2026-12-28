import zipfile
from itertools import groupby

import pymupdf

from Blueprints.services.convertions_services.documents.page_ranges import parse_page_ranges
from Blueprints.services.convertions_services.documents.pdf_discarded_pages import drop_pages_outside_the_tree
from Blueprints.services.convertions_services.documents.pdf_document import choose_garbage_level, open_pdf
from Blueprints.services.convertions_services.documents.pdf_outline import (
    OutlineEntry,
    select_outline,
    set_outline,
)
from Blueprints.services.convertions_services.documents.pdf_process import BYTES_PER_MB, in_own_process
from Blueprints.services.convertions_services.naming.output_names import (
    get_part_filename,
    read_document_name,
    read_name_words,
)


MAX_PAGE_REPETITIONS = 5


@in_own_process(above_bytes=2 * BYTES_PER_MB)
def convert_pdf_split(input_path, output_path, options=None):
    document_name = read_document_name(options)
    words = read_name_words(options)

    with open_pdf(input_path) as source_pdf:
        page_groups = parse_page_ranges(
            (options or {}).get("page_ranges"),
            source_pdf.page_count,
        )
        ensure_reasonable_repetition(page_groups, source_pdf.page_count)
        outline = source_pdf.get_toc()

        with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_STORED) as archive:
            for index, page_indexes in enumerate(page_groups, start=1):
                filename = get_part_filename(document_name, index, len(page_groups), words)
                archive.writestr(filename, build_split_pdf(source_pdf, page_indexes, outline))


def ensure_reasonable_repetition(page_groups: list[list[int]], page_count: int) -> None:
    if sum(len(page_group) for page_group in page_groups) > page_count * MAX_PAGE_REPETITIONS:
        raise ValueError("Os intervalos repetem as mesmas páginas vezes demais. Revise a lista.")


def build_split_pdf(source_pdf: pymupdf.Document, page_indexes: list[int], outline: list[OutlineEntry]) -> bytes:
    with pymupdf.open() as split_pdf:
        for first_page, last_page in find_consecutive_runs(page_indexes):
            split_pdf.insert_pdf(
                source_pdf,
                from_page=first_page,
                to_page=last_page,
            )

        drop_pages_outside_the_tree(split_pdf)
        set_outline(split_pdf, select_outline(outline, page_indexes))

        return split_pdf.tobytes(garbage=choose_garbage_level(split_pdf), deflate=True)


def find_consecutive_runs(page_indexes: list[int]) -> list[tuple[int, int]]:
    numbered_pages = enumerate(page_indexes)
    runs = [
        [page_index for _position, page_index in group]
        for _distance, group in groupby(numbered_pages, key=lambda item: item[1] - item[0])
    ]

    return [(run[0], run[-1]) for run in runs]
