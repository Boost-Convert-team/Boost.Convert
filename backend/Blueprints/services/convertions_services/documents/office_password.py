import os
import zipfile
from pathlib import Path


OLE_SIGNATURE = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
SECTOR_BYTES = 512
SCAN_BYTES = 64 * 1024 * 1024
WORD_FIB_MAGIC = b"\xec\xa5"
WORD_FLAGS_OFFSET = 10
WORD_ENCRYPTED_FLAG = 0x01
EXCEL_BOF_MARKERS = (b"\x09\x08\x10\x00\x00\x06\x05\x00", b"\x09\x08\x08\x00\x00\x05\x05\x00")
EXCEL_FILE_PASSWORD_RECORD = 0x002F
EXCEL_RECORDS_TO_SCAN = 8
OLE_ENCRYPTED_STREAMS = tuple(
    name.encode("utf-16-le") for name in ("EncryptedPackage", "EncryptedSummary")
)
ODF_ENCRYPTION_TAG = b"encryption-data"


class ProtectedOfficeFileError(RuntimeError):
    def __init__(self) -> None:
        super().__init__(
            "Este arquivo está protegido por senha. Abra no seu computador, "
            "salve uma cópia sem senha e envie novamente."
        )


def has_office_password(input_path: str | os.PathLike[str]) -> bool:
    path = Path(input_path)

    try:
        with path.open("rb") as file:
            data = file.read(SCAN_BYTES)
    except OSError:
        return False

    if data.startswith(OLE_SIGNATURE):
        return has_ole_password(data)

    return has_odf_password(path)


def has_ole_password(data: bytes) -> bool:
    if any(stream in data for stream in OLE_ENCRYPTED_STREAMS):
        return True

    return any(
        is_encrypted_stream_start(data, offset)
        for offset in range(SECTOR_BYTES, len(data), SECTOR_BYTES)
    )


def is_encrypted_stream_start(data: bytes, offset: int) -> bool:
    if data.startswith(WORD_FIB_MAGIC, offset):
        flags = data[offset + WORD_FLAGS_OFFSET + 1 : offset + WORD_FLAGS_OFFSET + 2]
        return bool(flags) and bool(flags[0] & WORD_ENCRYPTED_FLAG)

    if data.startswith(EXCEL_BOF_MARKERS, offset):
        return has_excel_password_record(data, offset)

    return False


def has_excel_password_record(data: bytes, offset: int) -> bool:
    for _record in range(EXCEL_RECORDS_TO_SCAN):
        record_type = int.from_bytes(data[offset : offset + 2], "little")

        if record_type == EXCEL_FILE_PASSWORD_RECORD:
            return True

        offset += 4 + int.from_bytes(data[offset + 2 : offset + 4], "little")

    return False


def has_odf_password(path: Path) -> bool:
    try:
        with zipfile.ZipFile(path) as archive:
            return ODF_ENCRYPTION_TAG in archive.read("META-INF/manifest.xml")
    except (KeyError, OSError, zipfile.BadZipFile):
        return False
