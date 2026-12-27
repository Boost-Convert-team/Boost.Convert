import re


SEPARATORS = re.compile(r"[,;\n]")
LONG_DASHES = re.compile(r"[\u2010-\u2015\u2212]")


def parse_page_ranges(
    page_ranges: str | None,
    page_count: int,
    keep_direction: bool = False,
) -> list[list[int]]:
    if not page_ranges:
        return all_pages(page_count)

    ranges = [
        parse_range_part(part.strip(), page_count, keep_direction)
        for part in SEPARATORS.split(LONG_DASHES.sub("-", page_ranges))
        if part.strip()
    ]
    return ranges or all_pages(page_count)


def parse_page_list(page_ranges: str, page_count: int, keep_direction: bool = False) -> list[int]:
    page_groups = parse_page_ranges(page_ranges, page_count, keep_direction)

    return [page_index for page_group in page_groups for page_index in page_group]


def all_pages(page_count: int) -> list[list[int]]:
    return [[page_index] for page_index in range(page_count)]


def parse_range_part(part: str, page_count: int, keep_direction: bool = False) -> list[int]:
    if "-" not in part:
        return [parse_page_number(part, part, page_count)]

    start_text, end_text = part.split("-", 1)
    start = parse_page_number(start_text, part, page_count)
    end = parse_page_number(end_text, part, page_count)

    if keep_direction and start > end:
        return list(range(start, end - 1, -1))

    first, last = sorted((start, end))
    return list(range(first, last + 1))


def parse_page_number(value: str, part: str, page_count: int) -> int:
    try:
        page_number = int(value.strip())
    except ValueError as exc:
        raise ValueError(f"Intervalo invalido: {part[:40]}") from exc

    if page_number < 1 or page_number > page_count:
        raise ValueError(f"Pagina fora do intervalo permitido: {page_number}")

    return page_number - 1
