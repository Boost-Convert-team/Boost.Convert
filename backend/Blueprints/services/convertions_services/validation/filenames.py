import os
import re
import unicodedata

from werkzeug.utils import secure_filename

MAX_FILENAME_BYTES = 180
MAX_EXTENSION_LENGTH = 10
DEFAULT_FILENAME = "arquivo"
FORBIDDEN_CHARACTERS = re.compile(r'[<>:"|?*]')
WINDOWS_RESERVED_NAMES = re.compile(r"^(con|prn|aux|nul|com\d|lpt\d)$", re.IGNORECASE)


def get_readable_filename(filename: object) -> str:
    text = unicodedata.normalize("NFC", str(filename or "")).replace("\\", "/")
    basename = text.rsplit("/", 1)[-1]
    printable = "".join(character for character in basename if is_printable(character))
    cleaned = FORBIDDEN_CHARACTERS.sub("_", printable)
    collapsed = " ".join(cleaned.split()).strip(". ")

    if not collapsed:
        return ""

    return shorten_filename(collapsed)


def is_printable(character: str) -> bool:
    return character.isspace() or not unicodedata.category(character).startswith("C")


def shorten_filename(filename: str) -> str:
    stem, extension = os.path.splitext(filename)

    if len(extension) > MAX_EXTENSION_LENGTH:
        stem, extension = filename, ""

    if WINDOWS_RESERVED_NAMES.match(stem):
        stem = f"{stem}_"

    available_bytes = MAX_FILENAME_BYTES - len(extension.encode("utf-8"))

    return f"{cut_to_bytes(stem, available_bytes)}{extension}"


def cut_to_bytes(text: str, max_bytes: int) -> str:
    return text.encode("utf-8")[:max_bytes].decode("utf-8", errors="ignore").rstrip()


def get_ascii_filename(filename: str) -> str:
    stem, extension = os.path.splitext(filename)
    ascii_stem = secure_filename(stem) or DEFAULT_FILENAME

    return f"{ascii_stem}{secure_extension(extension)}"


def secure_extension(extension: str) -> str:
    cleaned = secure_filename(extension)

    return f".{cleaned}" if cleaned else ""


def get_unique_filename(filename: object, used_filenames: set[str]) -> str:
    readable = get_readable_filename(filename) or DEFAULT_FILENAME
    stem, extension = os.path.splitext(readable)
    candidate = readable
    counter = 2

    while candidate.casefold() in used_filenames:
        candidate = f"{stem}_{counter}{extension}"
        counter += 1

    used_filenames.add(candidate.casefold())

    return candidate
