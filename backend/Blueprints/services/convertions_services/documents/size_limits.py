import re


# Alguns sistemas contam 1 MB como 1.000.000 bytes: usar o menor valor cabe em todos.
BYTES_PER_LIMIT_MB = 1_000_000
MIN_LIMIT_MB = 0.1
MAX_LIMIT_MB = 500
SIZE_PATTERN = re.compile(r"([0-9]+(?:[.,][0-9]+)?)\s*(?:mbs?|m|mega(?:byte)?s?)?\.?", re.IGNORECASE)


def parse_size_limit(value: str | None) -> int:
    match = SIZE_PATTERN.fullmatch(str(value or "").strip())

    if match is None:
        raise ValueError("Informe o tamanho em MB, como 5 ou 1,5.")

    size_mb = float(match.group(1).replace(",", "."))

    if not MIN_LIMIT_MB <= size_mb <= MAX_LIMIT_MB:
        raise ValueError("O tamanho precisa ficar entre 0,1 MB e 500 MB.")

    return int(size_mb * BYTES_PER_LIMIT_MB)
