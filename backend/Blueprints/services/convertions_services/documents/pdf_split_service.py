import zipfile

import pymupdf

from Blueprints.services.convertions_services.documents.page_ranges import parse_page_ranges


def convert_pdf_split(input_path, output_path, options=None):
    with pymupdf.open(input_path) as source_pdf:
        page_groups = parse_page_ranges(
            (options or {}).get("page_ranges"),
            source_pdf.page_count,
        )

        with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_STORED) as archive:
            for index, page_indexes in enumerate(page_groups, start=1):
                archive.writestr(f"pdf_{index}.pdf", build_split_pdf(source_pdf, page_indexes))


def build_split_pdf(source_pdf: pymupdf.Document, page_indexes: list[int]) -> bytes:
    with pymupdf.open() as split_pdf:
        for page_index in page_indexes:
            split_pdf.insert_pdf(
                source_pdf,
                from_page=page_index,
                to_page=page_index,
            )

        return split_pdf.tobytes(garbage=4, deflate=True)
