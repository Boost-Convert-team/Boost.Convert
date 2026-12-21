import pymupdf

from Blueprints.services.convertions_services.documents.page_ranges import parse_page_ranges


def convert_pdf_organize(input_path, output_path, options=None):
    options = options or {}

    with pymupdf.open(input_path) as document:
        page_order = build_page_order(
            options.get("page_order"),
            options.get("pages_to_delete"),
            document.page_count,
        )
        document.select(page_order)
        document.save(output_path, garbage=4, deflate=True)


def build_page_order(page_order: str | None, pages_to_delete: str | None, page_count: int) -> list[int]:
    ordered_pages = get_ordered_pages(page_order, page_count)
    deleted_pages = get_deleted_pages(pages_to_delete, page_count)
    remaining_pages = [page_index for page_index in ordered_pages if page_index not in deleted_pages]

    if not remaining_pages:
        raise ValueError("Nenhuma pagina sobraria no PDF. Exclua menos paginas.")

    return remaining_pages


def get_ordered_pages(page_order: str | None, page_count: int) -> list[int]:
    chosen_pages = list(dict.fromkeys(flatten_page_groups(page_order, page_count))) if page_order else []
    other_pages = [page_index for page_index in range(page_count) if page_index not in chosen_pages]

    return chosen_pages + other_pages


def get_deleted_pages(pages_to_delete: str | None, page_count: int) -> set[int]:
    if not pages_to_delete:
        return set()

    return set(flatten_page_groups(pages_to_delete, page_count))


def flatten_page_groups(page_ranges: str, page_count: int) -> list[int]:
    page_groups = parse_page_ranges(page_ranges, page_count)

    return [page_index for page_group in page_groups for page_index in page_group]
