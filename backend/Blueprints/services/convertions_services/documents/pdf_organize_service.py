import re

from Blueprints.services.convertions_services.documents.page_ranges import parse_page_list
from Blueprints.services.convertions_services.documents.pdf_document import choose_garbage_level, open_pdf
from Blueprints.services.convertions_services.documents.pdf_form_fields import select_pages_keeping_form
from Blueprints.services.convertions_services.documents.pdf_process import in_own_process


@in_own_process()
def convert_pdf_organize(input_path, output_path, options=None):
    page_order = (options or {}).get("page_order")

    with open_pdf(input_path) as document:
        select_pages_keeping_form(document, build_page_order(page_order, document.page_count))
        document.save(output_path, garbage=choose_garbage_level(document), deflate=True)


def build_page_order(page_order: str | None, page_count: int) -> list[int]:
    if not page_order:
        return list(range(page_count))

    if not re.search(r"\d", page_order):
        raise ValueError("Digite a nova ordem das páginas, como 3,1,2.")

    chosen_pages = list(dict.fromkeys(parse_page_list(page_order, page_count, keep_direction=True)))
    other_pages = [page_index for page_index in range(page_count) if page_index not in chosen_pages]

    return chosen_pages + other_pages
