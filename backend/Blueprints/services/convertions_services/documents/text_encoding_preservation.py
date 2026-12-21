from os import PathLike
from pathlib import Path
from typing import Union


TextPath = Union[str, PathLike[str]]
TEXT_ENCODINGS = ("utf-8-sig", "cp1252")


def read_utf8_lines_preserving_text(input_path: TextPath) -> list[str]:
    data = Path(input_path).read_bytes()

    for encoding in TEXT_ENCODINGS:
        try:
            text = data.decode(encoding)
        except UnicodeDecodeError:
            continue

        return normalize_line_breaks(text).splitlines(keepends=True)

    raise ValueError(f"Texto invalido: {Path(input_path).name}; esperado UTF-8 ou Windows-1252.")


def normalize_line_breaks(text: str) -> str:
    return text.replace("\r\n", "\n").replace("\r", "\n")
