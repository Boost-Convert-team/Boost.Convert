import zipfile

import pymupdf

from Blueprints.services.convertions_services.conversion_rules.conversion_option_values import (
    get_pdf_render_zoom,
)


def convert_pdf_jpg(input_path, output_path):
    zoom = get_pdf_render_zoom()

    with pymupdf.open(input_path) as document:
        with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_STORED) as archive:
            for page_index, page in enumerate(document, start=1):
                pixmap = page.get_pixmap(
                    matrix=pymupdf.Matrix(zoom, zoom),
                    alpha=False,
                )
                archive.writestr(f"page_{page_index}.jpg", pixmap.tobytes("jpeg"))
