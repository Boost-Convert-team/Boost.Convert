def parse_page_ranges(page_ranges: str | None, page_count: int) -> list[list[int]]:
    if not page_ranges:
        return all_pages(page_count)

    ranges = [
        parse_range_part(part.strip(), page_count)
        for part in page_ranges.split(",")
        if part.strip()
    ]
    return ranges or all_pages(page_count)


def all_pages(page_count: int) -> list[list[int]]:
    return [[page_index] for page_index in range(page_count)]


def parse_range_part(part: str, page_count: int) -> list[int]:
    if "-" not in part:
        return [parse_page_number(part, part, page_count)]

    start_text, end_text = part.split("-", 1)
    start = parse_page_number(start_text, part, page_count)
    end = parse_page_number(end_text, part, page_count)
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
