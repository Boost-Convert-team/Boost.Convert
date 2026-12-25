import pymupdf


OutlineEntry = list
FIRST_LEVEL = 1


def set_outline(document: pymupdf.Document, entries: list[OutlineEntry]) -> None:
    if entries:
        document.set_toc(close_level_gaps(entries))


def close_level_gaps(entries: list[OutlineEntry]) -> list[OutlineEntry]:
    fixed_entries = []
    previous_level = 0

    for level, title, page_number in entries:
        previous_level = max(FIRST_LEVEL, min(level, previous_level + 1))
        fixed_entries.append([previous_level, title, page_number])

    return fixed_entries


def shift_outline(entries: list[OutlineEntry], page_offset: int) -> list[OutlineEntry]:
    return [
        [level, title, page_number + page_offset if page_number > 0 else page_number]
        for level, title, page_number in entries
    ]


def select_outline(entries: list[OutlineEntry], page_indexes: list[int]) -> list[OutlineEntry]:
    new_page_numbers = {page_index + 1: position for position, page_index in enumerate(page_indexes, start=1)}

    return [
        [level, title, new_page_numbers[page_number]]
        for level, title, page_number in entries
        if page_number in new_page_numbers
    ]
