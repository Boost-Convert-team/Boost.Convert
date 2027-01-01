import json
import os
import shutil
import zipfile

MAX_ZIP_ENTRIES = 10_000
MAX_ZIP_UNCOMPRESSED_BYTES = 512 * 1024 * 1024
MAX_ZIP_RATIO_ENTRY_BYTES = 10 * 1024 * 1024
MAX_ZIP_COMPRESSION_RATIO = 100
MAX_JSON_PRECHECK_BYTES = 10 * 1024 * 1024
SIGNATURE_BYTES = 8192
PDF_HEADER_SEARCH_BYTES = 1024
OLE_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
MATROSKA_SIGNATURE = b"\x1a\x45\xdf\xa3"
HEIC_BRANDS = (b"heic", b"heix", b"heim", b"heis", b"hevc", b"hevx", b"mif1", b"msf1")
QUICKTIME_ATOMS = (b"ftyp", b"moov", b"mdat", b"wide", b"free", b"skip")
PROTECTED_OFFICE_MESSAGE = "O arquivo está protegido por senha. Remova a senha e envie novamente."


def has_aac_signature(data: bytes) -> bool:
    return data.startswith((b"ID3", b"ADIF")) or (len(data) >= 2 and data[0] == 0xFF and data[1] & 0xF6 == 0xF0)


def has_zip_signature(data: bytes) -> bool:
    return data.startswith(b"PK")


def has_ole_signature(data: bytes) -> bool:
    return data.startswith(OLE_SIGNATURE)


SIGNATURES = {
    "aac": has_aac_signature,
    "avi": lambda data: data.startswith(b"RIFF") and data[8:12] == b"AVI ",
    "doc": lambda data: has_ole_signature(data) or data.startswith(b"{\\rtf"),
    "docx": lambda data: has_zip_signature(data) or has_ole_signature(data),
    "flac": lambda data: data.startswith(b"fLaC"),
    "heic": lambda data: data[4:8] == b"ftyp" and data[8:12] in HEIC_BRANDS,
    "jpg": lambda data: data.startswith(b"\xff\xd8\xff"),
    "jpeg": lambda data: data.startswith(b"\xff\xd8\xff"),
    "mkv": lambda data: data.startswith(MATROSKA_SIGNATURE),
    "mov": lambda data: data[4:8] in QUICKTIME_ATOMS,
    "mp3": lambda data: data.startswith(b"ID3") or (len(data) >= 2 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0),
    "mp4": lambda data: data[4:8] == b"ftyp",
    "odp": has_zip_signature,
    "ods": has_zip_signature,
    "odt": has_zip_signature,
    "ogg": lambda data: data.startswith(b"OggS"),
    "pdf": lambda data: b"%PDF-" in data[:PDF_HEADER_SEARCH_BYTES],
    "png": lambda data: data.startswith(b"\x89PNG\r\n\x1a\n"),
    "ppt": has_ole_signature,
    "pptx": lambda data: has_zip_signature(data) or has_ole_signature(data),
    "rtf": lambda data: data.lstrip().startswith(b"{\\rtf"),
    "svg": lambda data: b"<svg" in data.lower(),
    "wav": lambda data: data.startswith(b"RIFF") and data[8:12] == b"WAVE",
    "webm": lambda data: data.startswith(MATROSKA_SIGNATURE),
    "webp": lambda data: data.startswith(b"RIFF") and data[8:12] == b"WEBP",
    "wma": lambda data: data.startswith(b"\x30\x26\xb2\x75\x8e\x66\xcf\x11"),
    "xls": has_ole_signature,
    "xlsx": lambda data: has_zip_signature(data) or has_ole_signature(data),
    "zip": has_zip_signature,
}
ZIP_ROOTS = {"docx": "word/", "pptx": "ppt/", "xlsx": "xl/"}
OPEN_DOCUMENT_EXTENSIONS = {"odp", "ods", "odt"}
TEXT_EXTENSIONS = {"csv", "html", "htm", "json", "md", "rtf", "svg", "txt", "xml"}
AUDIO_EXTENSIONS = {"aac", "flac", "mp3", "ogg", "wav", "wma"}
VIDEO_EXTENSIONS = {"avi", "mkv", "mov", "mp4", "webm"}
IMAGE_EXTENSIONS = {"heic", "jpeg", "jpg", "png", "svg", "webp"}
MIME_FAMILIES = (
    (TEXT_EXTENSIONS, ("text/",)),
    (AUDIO_EXTENSIONS | VIDEO_EXTENSIONS, ("audio/", "video/")),
    (IMAGE_EXTENSIONS, ("image/",)),
)
GENERIC_MIME_TYPES = {
    "",
    "application/download",
    "application/force-download",
    "application/octet-stream",
    "application/unknown",
    "application/x-download",
    "binary/octet-stream",
}
ZIP_MIME_TYPES = {
    "application/x-compressed",
    "application/x-zip",
    "application/x-zip-compressed",
    "application/zip",
    "multipart/x-zip",
}
WORD_MIME_TYPES = {"application/msword", "application/vnd.ms-word", "application/x-msword"}
EXCEL_MIME_TYPES = {
    "application/excel",
    "application/msexcel",
    "application/vnd.ms-excel",
    "application/x-excel",
    "application/x-msexcel",
}
POWERPOINT_MIME_TYPES = {
    "application/mspowerpoint",
    "application/powerpoint",
    "application/vnd.ms-powerpoint",
    "application/x-mspowerpoint",
}
RTF_MIME_TYPES = {"application/rtf", "application/x-rtf", "text/rtf", "text/richtext"}
OPEN_DOCUMENT_MIME_PREFIXES = ("application/vnd.oasis.opendocument.", "application/x-vnd.oasis.opendocument.")
OPEN_XML_MIME_PREFIX = "application/vnd.openxmlformats-officedocument."
ALLOWED_MIME_TYPES = {
    "avi": {"application/x-troff-msvideo"},
    "csv": {"application/csv", "application/x-csv", *EXCEL_MIME_TYPES},
    "doc": {*WORD_MIME_TYPES, *RTF_MIME_TYPES},
    "docx": {f"{OPEN_XML_MIME_PREFIX}wordprocessingml.document", *WORD_MIME_TYPES, *ZIP_MIME_TYPES},
    "html": {"application/xhtml+xml"},
    "htm": {"application/xhtml+xml"},
    "json": {"application/json", "application/ld+json", "application/x-json"},
    "md": {"application/markdown", "application/x-markdown"},
    "mkv": {"application/x-matroska"},
    "mp4": {"application/mp4"},
    "odp": {f"{prefix}presentation" for prefix in OPEN_DOCUMENT_MIME_PREFIXES} | ZIP_MIME_TYPES,
    "ods": {f"{prefix}spreadsheet" for prefix in OPEN_DOCUMENT_MIME_PREFIXES} | ZIP_MIME_TYPES,
    "odt": {f"{prefix}text" for prefix in OPEN_DOCUMENT_MIME_PREFIXES} | ZIP_MIME_TYPES,
    "ogg": {"application/ogg", "application/x-ogg"},
    "pdf": {"application/acrobat", "application/pdf", "application/x-pdf"},
    "ppt": POWERPOINT_MIME_TYPES,
    "pptx": {f"{OPEN_XML_MIME_PREFIX}presentationml.presentation", *POWERPOINT_MIME_TYPES, *ZIP_MIME_TYPES},
    "rtf": {*RTF_MIME_TYPES, *WORD_MIME_TYPES},
    "svg": {"application/xml", "application/svg+xml"},
    "xls": EXCEL_MIME_TYPES,
    "xlsx": {f"{OPEN_XML_MIME_PREFIX}spreadsheetml.sheet", *EXCEL_MIME_TYPES, *ZIP_MIME_TYPES},
    "xml": {"application/xml", "application/x-xml"},
    "zip": ZIP_MIME_TYPES,
}

def validate_upload_mime(file, extension):
    extension = extension.lower()
    mimetype = (getattr(file, "mimetype", "") or "").split(";")[0].strip().lower()

    if mimetype in GENERIC_MIME_TYPES:
        return True, None

    if any(extension in extensions and mimetype.startswith(prefixes) for extensions, prefixes in MIME_FAMILIES):
        return True, None

    if mimetype in ALLOWED_MIME_TYPES.get(extension, set()):
        return True, None

    return False, "O tipo MIME do arquivo nao corresponde ao formato enviado."

def validate_upload_header(file, extension):
    extension = extension.lower()
    current_position = file.stream.tell()
    header = file.stream.read(SIGNATURE_BYTES)
    file.stream.seek(current_position)
    if extension in SIGNATURES and not SIGNATURES[extension](header): return False, "O conteudo do arquivo nao parece bater com a extensao enviada."
    if extension in TEXT_EXTENSIONS and b"\x00" in header: return False, "Arquivo de texto invalido."

    return True, None

def validate_saved_file(path, extension):
    extension = extension.lower()
    if extension in ZIP_ROOTS: return validate_office_file(path, ZIP_ROOTS[extension])
    if extension in OPEN_DOCUMENT_EXTENSIONS: return validate_open_document_file(path)
    if extension == "json": return validate_json_file(path)
    if extension == "svg": return validate_svg_file(path)
    if extension == "zip": return validate_zip_file(path)

    return True, None

def validate_office_file(path, required_root):
    if is_ole_file(path): return False, PROTECTED_OFFICE_MESSAGE

    try:
        with zipfile.ZipFile(path) as archive:
            archive_valid, archive_message = validate_zip_archive(archive)
            if not archive_valid: return False, archive_message

            names = archive.namelist()
    except zipfile.BadZipFile:
        return False, "Arquivo Office invalido."
    
    if "[Content_Types].xml" not in names: return False, "Arquivo Office sem estrutura esperada."
    if not any(name.startswith(required_root) for name in names): return False, "Arquivo Office nao corresponde ao formato esperado."

    return True, None

def is_ole_file(path):
    with open(path, "rb") as file:
        return has_ole_signature(file.read(len(OLE_SIGNATURE)))

def validate_open_document_file(path):
    try:
        with zipfile.ZipFile(path) as archive:
            archive_valid, archive_message = validate_zip_archive(archive)
            if not archive_valid: return False, archive_message

            names = archive.namelist()
            manifest = read_open_document_manifest(archive, names)
    except zipfile.BadZipFile:
        return False, "Arquivo Office invalido."

    if "content.xml" not in names: return False, "Arquivo Office sem estrutura esperada."
    if b"encryption-data" in manifest: return False, PROTECTED_OFFICE_MESSAGE

    return True, None

def read_open_document_manifest(archive, names):
    manifest_name = "META-INF/manifest.xml"
    if manifest_name not in names: return b""

    with archive.open(manifest_name) as manifest:
        return manifest.read(MAX_ZIP_RATIO_ENTRY_BYTES)

def validate_json_file(path):
    if os.path.getsize(path) > MAX_JSON_PRECHECK_BYTES: return True, None

    try:
        with open(path, "r", encoding="utf-8-sig") as file: json.load(file)
    except Exception:
        return False, "JSON invalido."

    return True, None

def validate_svg_file(path):
    try:
        with open(path, "r", encoding="utf-8") as file: content = file.read(SIGNATURE_BYTES).lower()
    except UnicodeDecodeError:
        return False, "SVG invalido."
    if "<svg" not in content: return False, "SVG sem tag principal."

    return True, None

def validate_zip_file(path):
    try:
        with zipfile.ZipFile(path) as archive:
            archive_valid, archive_message = validate_zip_archive(archive)
            if not archive_valid: return False, archive_message
            if archive.testzip() is not None: return False, "Arquivo ZIP invalido."
    except zipfile.BadZipFile:
        return False, "Arquivo ZIP invalido."

    return True, None

def validate_zip_archive(archive: zipfile.ZipFile) -> tuple[bool, str | None]:
    """Validate ZIP structure before accepting user-controlled archives.

    Example: validate_zip_archive(archive)
    """
    infos = archive.infolist()
    if len(infos) > MAX_ZIP_ENTRIES: return False, "Arquivo ZIP contem entradas demais."

    paths_valid, paths_message = validate_zip_member_paths(infos)
    if not paths_valid: return False, paths_message

    size_valid, size_message = validate_zip_uncompressed_size(infos)
    if not size_valid: return False, size_message

    return True, None

def validate_zip_member_paths(infos: list[zipfile.ZipInfo]) -> tuple[bool, str | None]:
    for info in infos:
        if is_unsafe_zip_member_name(info.filename):
            return False, "Arquivo ZIP contem caminho inseguro."

    return True, None

def is_unsafe_zip_member_name(filename: object) -> bool:
    normalized = str(filename or "").replace("\\", "/").strip("/")

    if not normalized or ":" in normalized:
        return True

    return any(part in {"", ".", ".."} for part in normalized.split("/"))

def validate_zip_uncompressed_size(infos: list[zipfile.ZipInfo]) -> tuple[bool, str | None]:
    total_size = sum(info.file_size for info in infos)
    if total_size > MAX_ZIP_UNCOMPRESSED_BYTES: return False, "Arquivo ZIP expande alem do limite permitido."
    if any(has_dangerous_zip_ratio(info) for info in infos): return False, "Arquivo ZIP possui compressao suspeita."

    return True, None

def has_dangerous_zip_ratio(info: zipfile.ZipInfo) -> bool:
    if info.file_size < MAX_ZIP_RATIO_ENTRY_BYTES or info.compress_size <= 0:
        return False

    return (info.file_size / info.compress_size) > MAX_ZIP_COMPRESSION_RATIO

def remove_file_quietly(path):
    try:
        if path and os.path.exists(path): os.remove(path)
    except OSError: pass

def remove_job_files_except_output(output_path):
    job_dir = os.path.dirname(output_path or "")
    if not job_dir or not os.path.isdir(job_dir): return

    for entry in os.scandir(job_dir):
        if os.path.abspath(entry.path) == os.path.abspath(output_path): continue

        if entry.is_dir(follow_symlinks=False):
            shutil.rmtree(entry.path, ignore_errors=True)
            continue

        remove_file_quietly(entry.path)

def remove_job_input_quietly(input_path, output_path=None):
    if not input_path: return
    
    if os.path.isfile(input_path):
        remove_file_quietly(input_path)
        return

    if os.path.isdir(input_path):
        for filename in os.listdir(input_path):
            file_path = os.path.join(input_path, filename)

            if output_path and os.path.abspath(file_path) == os.path.abspath(output_path): continue

            remove_file_quietly(file_path)
