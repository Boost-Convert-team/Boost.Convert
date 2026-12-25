import os
import re
import unicodedata
import zipfile


COMPRESSED_EXTENSIONS = {
    ".aac", ".avi", ".docx", ".flac", ".heic", ".jpeg", ".jpg", ".mkv", ".mov", ".mp3", ".mp4",
    ".odp", ".ods", ".odt", ".ogg", ".png", ".pptx", ".webm", ".webp", ".wma", ".xlsx", ".zip",
}
UNSAFE_CHARACTERS = re.compile(r'[\x00-\x1f\x7f<>:"|?*\u200e\u200f\u202a-\u202e\u2066-\u2069]')
RESERVED_WINDOWS_NAMES = re.compile(r"(con|prn|aux|nul|com\d|lpt\d)", re.IGNORECASE)
MAX_FILENAME_CHARACTERS = 150


def convert_files_zip(input_path, output_path, options=None):
    archive_filenames = (options or {}).get("archive_filenames", {})
    used_names: set[str] = set()

    with zipfile.ZipFile(output_path, "w") as archive:
        for filename in sorted(os.listdir(input_path)):
            path = os.path.join(input_path, filename)

            if not os.path.isfile(path) or os.path.abspath(path) == os.path.abspath(output_path):
                continue

            archive_name = get_unique_name(get_archive_filename(filename, archive_filenames), used_names)
            used_names.add(archive_name.casefold())
            archive.write(path, archive_name, compress_type=get_compression(archive_name))


def get_compression(filename: str) -> int:
    if os.path.splitext(filename)[1].lower() in COMPRESSED_EXTENSIONS:
        return zipfile.ZIP_STORED

    return zipfile.ZIP_DEFLATED


def get_unique_name(filename: str, used_names: set[str]) -> str:
    name, extension = os.path.splitext(filename)
    candidate = filename
    copy_number = 2

    while candidate.casefold() in used_names:
        candidate = f"{name} ({copy_number}){extension}"
        copy_number += 1

    return candidate


def get_archive_filename(filename, archive_filenames):
    if filename in archive_filenames:
        return secure_archive_filename(archive_filenames[filename])

    if len(filename) > 4 and filename[:3].isdigit() and filename[3] == "_":
        return secure_archive_filename(filename[4:])

    return secure_archive_filename(filename)


def secure_archive_filename(filename: object) -> str:
    """Return a ZIP member name without user-controlled path segments.

    Example: secure_archive_filename("../report.pdf")
    """
    basename = unicodedata.normalize("NFC", str(filename or "")).replace("\\", "/").rsplit("/", 1)[-1]
    name, extension = os.path.splitext(UNSAFE_CHARACTERS.sub("_", basename).strip(" ."))

    if RESERVED_WINDOWS_NAMES.fullmatch(name):
        name = f"_{name}"

    return f"{name[:MAX_FILENAME_CHARACTERS]}{extension[:20]}" or "arquivo"
