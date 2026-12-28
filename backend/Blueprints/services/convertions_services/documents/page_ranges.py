import re


SEPARATORS = re.compile(r"[,;\n]")
DASHES = re.compile(r"[-\u2010-\u2015\u2212]+")
PAGE_WORDS = re.compile(r"p[áa]g(?:ina|e)?s?\b\.?", re.IGNORECASE)
RANGE_WORDS = re.compile(r"(?<=[0-9])\s*(?:at[ée]|ao|a|à|to|through|hasta|al)\s*(?=[0-9])", re.IGNORECASE)
AND_WORD = re.compile(r"(?<=[0-9])\s*(?:e|y|and)\s*(?=[0-9])", re.IGNORECASE)
PAGE_NUMBER = re.compile(r"[0-9]{1,9}")


def parse_page_ranges(
    page_ranges: str | None,
    page_count: int,
    keep_direction: bool = False,
) -> list[list[int]]:
    if not page_ranges:
        return all_pages(page_count)

    ranges = [
        parse_range_part(part.strip(), page_count, keep_direction)
        for part in SEPARATORS.split(replace_typed_words(page_ranges))
        if part.strip()
    ]
    return ranges or all_pages(page_count)


def replace_typed_words(page_ranges: str) -> str:
    numbers_only = PAGE_WORDS.sub(" ", page_ranges).strip().removesuffix(".")

    return AND_WORD.sub(",", RANGE_WORDS.sub("-", DASHES.sub("-", numbers_only)))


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
    if PAGE_NUMBER.fullmatch(value.strip()) is None:
        raise ValueError(
            f"Intervalo inválido: {part[:40]}. "
            "Separe as páginas com vírgula e use hífen para intervalos, como 1-3,7."
        )

    page_number = int(value)

    if page_number < 1 or page_number > page_count:
        raise ValueError(f"Página fora do intervalo permitido: {page_number}. {describe_page_count(page_count)}")

    return page_number - 1


def describe_page_count(page_count: int) -> str:
    if page_count == 1:
        return "Este PDF tem só 1 página."

    return f"Este PDF tem {page_count} páginas."
