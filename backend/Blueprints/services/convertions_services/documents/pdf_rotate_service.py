import pymupdf

from Blueprints.services.convertions_services.documents.page_ranges import parse_page_ranges


ALLOWED_ROTATION_ANGLES = {90, 180, 270}


def convert_pdf_rotate(input_path, output_path, options=None):
    options = options or {}
    angle = int(options.get("rotation_angle", "90"))
    if angle not in ALLOWED_ROTATION_ANGLES:
        raise ValueError("Rotacao invalida.")

    with pymupdf.open(input_path) as document:
        for page_index in get_selected_page_indexes(options, document.page_count):
            page = document[page_index]
            page.set_rotation((page.rotation + angle) % 360)

        document.save(output_path, garbage=4, deflate=True)


def get_selected_page_indexes(options: dict, page_count: int) -> list[int]:
    page_groups = parse_page_ranges(options.get("page_ranges"), page_count)
    return sorted({page_index for page_group in page_groups for page_index in page_group})
