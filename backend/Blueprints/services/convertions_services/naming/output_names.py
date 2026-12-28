import os
import re
from collections.abc import Sequence

from Blueprints.services.convertions_services.naming.name_words import (
    PORTUGUESE_WORDS,
    WORDS_BY_LANGUAGE,
    NameWords,
)
from Blueprints.services.convertions_services.validation.filenames import (
    DEFAULT_FILENAME,
    MAX_FILENAME_BYTES,
    cut_to_bytes,
)
from i18n.languages import SOURCE_LANGUAGE
from i18n.request_language import current_language


DOCUMENT_NAME_OPTION = "document_name"
NAME_LANGUAGE_OPTION = "name_language"
ARCHIVE_EXTENSION = "zip"
MAX_ARCHIVE_NAME_BYTES = 100
MAX_ARCHIVE_ENTRY_BYTES = 120
MIN_NUMBER_WIDTH = 2
WORD_START = r"(^|[\s_-])"
COPY_NUMBER = r"(\s?\(\d+\))?"


def get_output_filename(
    tool_name: str,
    original_filenames: Sequence[str],
    output_extension: str,
) -> str:
    stem = get_document_name(original_filenames[0])
    suffix = get_visitor_words().tool_suffixes.get(tool_name)

    if suffix is None:
        return join_first_name(stem, len(original_filenames), output_extension)

    if has_any_suffix(stem, get_tool_suffixes(tool_name)):
        return build_filename(stem, "", output_extension)

    return build_filename(stem, f"_{suffix}", output_extension)


def get_archive_filename(filenames: Sequence[str]) -> str:
    return join_first_name(get_document_name(filenames[0]), len(filenames), ARCHIVE_EXTENSION)


def get_document_name(filename: str) -> str:
    return os.path.splitext(filename)[0] or DEFAULT_FILENAME


def read_document_name(options: dict | None) -> str:
    return (options or {}).get(DOCUMENT_NAME_OPTION) or DEFAULT_FILENAME


def add_name_language(options: dict) -> dict:
    language = current_language()

    if language is SOURCE_LANGUAGE:
        return options

    return {**(options or {}), NAME_LANGUAGE_OPTION: language.code}


def read_name_words(options: dict | None) -> NameWords:
    return WORDS_BY_LANGUAGE.get((options or {}).get(NAME_LANGUAGE_OPTION), PORTUGUESE_WORDS)


def get_visitor_words() -> NameWords:
    return WORDS_BY_LANGUAGE[current_language().code]


def get_tool_suffixes(tool_name: str) -> set[str]:
    return {words.tool_suffixes[tool_name] for words in WORDS_BY_LANGUAGE.values()}


def get_part_filename(
    document_name: str,
    part_number: int,
    part_count: int,
    words: NameWords = PORTUGUESE_WORDS,
) -> str:
    return build_entry_filename(
        document_name,
        f"_{words.part}_{pad_number(part_number, part_count)}",
        "pdf",
    )


def get_page_filename(
    document_name: str,
    page_number: int,
    page_count: int,
    extension: str,
    words: NameWords = PORTUGUESE_WORDS,
) -> str:
    return build_entry_filename(
        document_name,
        f"_{words.page}_{pad_number(page_number, page_count)}",
        extension,
    )


def get_page_image_filename(
    document_name: str,
    page_number: int,
    page_count: int,
    image_number: int,
    image_count: int,
    extension: str,
    words: NameWords = PORTUGUESE_WORDS,
) -> str:
    page = pad_number(page_number, page_count)
    image = pad_number(image_number, image_count)

    return build_entry_filename(
        document_name,
        f"_{words.page}_{page}_{words.image}_{image}",
        extension,
    )


def join_first_name(stem: str, file_count: int, extension: str) -> str:
    if file_count == 1:
        return build_filename(stem, "", extension)

    more_files = get_visitor_words().more_files.format(count=file_count - 1)

    return build_filename(stem, f"_{more_files}", extension)


def has_any_suffix(stem: str, suffixes: set[str]) -> bool:
    return any(has_suffix(stem, suffix) for suffix in suffixes)


def has_suffix(stem: str, suffix: str) -> bool:
    return re.search(rf"{WORD_START}{re.escape(suffix)}{COPY_NUMBER}$", stem, re.IGNORECASE) is not None


def pad_number(number: int, highest_number: int) -> str:
    width = max(MIN_NUMBER_WIDTH, len(str(highest_number)))

    return f"{number:0{width}d}"


def build_filename(stem: str, ending: str, extension: str) -> str:
    max_bytes = MAX_ARCHIVE_NAME_BYTES if extension == ARCHIVE_EXTENSION else MAX_FILENAME_BYTES

    return fit_filename(stem, f"{ending}.{extension}", max_bytes)


def build_entry_filename(stem: str, ending: str, extension: str) -> str:
    return fit_filename(stem, f"{ending}.{extension}", MAX_ARCHIVE_ENTRY_BYTES)


def fit_filename(stem: str, ending: str, max_bytes: int) -> str:
    return f"{cut_to_bytes(stem, max_bytes - len(ending.encode('utf-8')))}{ending}"
