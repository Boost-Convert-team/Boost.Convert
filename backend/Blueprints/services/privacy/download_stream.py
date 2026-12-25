from typing import BinaryIO, Callable
from urllib.parse import quote
import os

from flask import Response

from Blueprints.services.convertions_services.validation.filenames import (
    DEFAULT_FILENAME,
    get_ascii_filename,
    get_readable_filename,
)


DOWNLOAD_CHUNK_SIZE = 1024 * 1024


class PrivateFileStream:
    def __init__(self, file: BinaryIO, size: int, on_close: Callable[[bool], None]) -> None:
        self._file = file
        self._remaining = size
        self._on_close = on_close
        self._closed = False

    def __iter__(self) -> "PrivateFileStream":
        return self

    def __next__(self) -> bytes:
        chunk = self._file.read(DOWNLOAD_CHUNK_SIZE)

        if not chunk:
            raise StopIteration

        self._remaining -= len(chunk)

        return chunk

    def close(self) -> None:
        if self._closed:
            return

        self._closed = True
        self._file.close()
        self._on_close(self._remaining <= 0)


def stream_private_download(
    path: str,
    download_name: str,
    on_close: Callable[[bool], None],
) -> Response:

    file = open(path, "rb")
    file_size = os.fstat(file.fileno()).st_size
    response = Response(
        PrivateFileStream(file, file_size, on_close),
        mimetype="application/octet-stream",
    )
    response.headers["Content-Disposition"] = build_content_disposition(download_name)
    response.content_length = file_size
    response.headers["Cache-Control"] = "private, no-store"
    response.headers["X-Content-Type-Options"] = "nosniff"

    return response


def build_content_disposition(download_name: str) -> str:
    filename = get_readable_filename(download_name) or DEFAULT_FILENAME
    ascii_filename = get_ascii_filename(filename)
    encoded_filename = quote(filename, safe="")

    return f"attachment; filename=\"{ascii_filename}\"; filename*=UTF-8''{encoded_filename}"
