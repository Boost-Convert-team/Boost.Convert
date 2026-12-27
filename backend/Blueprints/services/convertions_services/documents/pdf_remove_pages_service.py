import re

from Blueprints.services.convertions_services.documents.page_ranges import parse_page_list
from Blueprints.services.convertions_services.documents.pdf_document import choose_garbage_level, open_pdf
from Blueprints.services.convertions_services.documents.pdf_form_fields import select_pages_keeping_form
from Blueprints.services.convertions_services.documents.pdf_process import in_own_process


@in_own_process()
def convert_pdf_remove_pages(input_path, output_path, options=None):
    pages_to_delete = (options or {}).get("pages_to_delete")

    with open_pdf(input_path) as document:
        select_pages_keeping_form(document, get_remaining_pages(pages_to_delete, document.page_count))
        document.save(output_path, garbage=choose_garbage_level(document), deflate=True)


def get_remaining_pages(pages_to_delete: str | None, page_count: int) -> list[int]:
    if not re.search(r"\d", pages_to_delete or ""):
        raise ValueError("Informe as paginas que deseja remover.")

    removed_pages = set(parse_page_list(pages_to_delete, page_count))
    remaining_pages = [page_index for page_index in range(page_count) if page_index not in removed_pages]

    if not remaining_pages:
        raise ValueError("Nenhuma pagina sobraria no PDF. Remova menos paginas.")

    return remaining_pages
