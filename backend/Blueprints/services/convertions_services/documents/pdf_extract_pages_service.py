import re

from Blueprints.services.convertions_services.documents.page_ranges import parse_page_list
from Blueprints.services.convertions_services.documents.pdf_discarded_pages import select_pages_without_leftovers
from Blueprints.services.convertions_services.documents.pdf_document import REMOVE_UNUSED, open_pdf
from Blueprints.services.convertions_services.documents.pdf_process import in_own_process


@in_own_process()
def convert_pdf_extract_pages(input_path, output_path, options=None):
    pages_to_extract = (options or {}).get("pages_to_extract")

    with open_pdf(input_path) as document:
        select_pages_without_leftovers(document, get_extracted_pages(pages_to_extract, document.page_count))
        document.save(output_path, garbage=REMOVE_UNUSED, deflate=True)


def get_extracted_pages(pages_to_extract: str | None, page_count: int) -> list[int]:
    if not re.search(r"\d", pages_to_extract or ""):
        raise ValueError("Digite as páginas que deseja extrair, como 1-3,7.")

    return list(dict.fromkeys(parse_page_list(pages_to_extract, page_count, keep_direction=True)))
