import io
import re
import sys
import zipfile
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import patch
from urllib.parse import unquote

import pymupdf
import pytest
from PIL import Image
from werkzeug.http import parse_options_header

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from Blueprints.converter_routes.registry import SIMPLE_CONVERTER_ROUTES
from Blueprints.services.convertions_services.naming.name_words import TOOL_SUFFIXES
from Blueprints.services.convertions_services.naming.output_names import (
    MAX_ARCHIVE_ENTRY_BYTES,
    MAX_ARCHIVE_NAME_BYTES,
    get_archive_filename,
    get_output_filename,
    get_page_filename,
    get_part_filename,
)
from Blueprints.services.convertions_services.runtime.converter_catalog import (
    COLLECTION_CONVERTERS,
    converters_by_tool,
)
from Blueprints.services.convertions_services.runtime.job_queue import process_conversion_job
from Blueprints.services.convertions_services.validation.filenames import MAX_FILENAME_BYTES
from extensions import db
from models import ConversionJob, Usuario
from qa_seguranca_app import QaApp, with_csrf

HTML_RENDERER = (
    "Blueprints.services.convertions_services.documents.html_conversion.render_html_pdf_with_playwright"
)
SUBMIT_JOB = "Blueprints.services.convertions_services.upload_flow.job_submission.submit_conversion_job"
CONTRACT = "Contrato João (versão 1.2)"
LONG_NAME = "Petição inicial de ação indenizatória " * 6
GENERIC_NAME = re.compile(
    r"boost|convertido|pdf_merge|^(arquivo|arquivos|documento|imagens|input|output|page|pdf|saida)\b",
    re.IGNORECASE,
)
SAMPLES = {
    "aac": b"ID3",
    "avi": b"RIFF\x00\x00\x00\x00AVI ",
    "doc": b"{\\rtf",
    "flac": b"fLaC",
    "heic": b"\x00\x00\x00\x18ftypheic",
    "jpg": b"\xff\xd8\xff",
    "jpeg": b"\xff\xd8\xff",
    "json": b"[]",
    "mkv": b"\x1a\x45\xdf\xa3",
    "mov": b"\x00\x00\x00\x18ftyp",
    "mp3": b"ID3",
    "mp4": b"\x00\x00\x00\x18ftyp",
    "ogg": b"OggS",
    "pdf": b"%PDF-1.7",
    "png": b"\x89PNG\r\n\x1a\n",
    "ppt": b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",
    "svg": b"<svg/>",
    "wav": b"RIFF\x00\x00\x00\x00WAVE",
    "webm": b"\x1a\x45\xdf\xa3",
    "webp": b"RIFF\x00\x00\x00\x00WEBP",
    "wma": b"\x30\x26\xb2\x75\x8e\x66\xcf\x11",
    "xls": b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1",
}
ZIP_CONTENTS = {
    "docx": ("[Content_Types].xml", "word/document.xml"),
    "odp": ("content.xml",),
    "ods": ("content.xml",),
    "odt": ("content.xml",),
    "pptx": ("[Content_Types].xml", "ppt/presentation.xml"),
    "xlsx": ("[Content_Types].xml", "xl/workbook.xml"),
}
Upload = tuple[str, bytes]


@pytest.fixture
def qa() -> Iterator[QaApp]:
    qa_app = QaApp()
    yield qa_app
    qa_app.close()


@pytest.fixture
def client(qa: QaApp):
    with qa.app.app_context():
        user = Usuario(email="pro@example.com", plano="pro")
        db.session.add(user)
        db.session.commit()
        user_id = user.id

    return qa.visitor(user_id=user_id)


def build_sample(extension: str) -> bytes:
    if extension not in ZIP_CONTENTS:
        return SAMPLES.get(extension, b"texto")

    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w") as archive:
        for name in ZIP_CONTENTS[extension]:
            archive.writestr(name, "<x/>")

    return buffer.getvalue()


def build_pdf(page_count: int) -> bytes:
    with pymupdf.open() as document:
        for page_number in range(1, page_count + 1):
            page = document.new_page()
            page.insert_text((72, 72), f"Folha {page_number}")
            page.insert_image((72, 100, 172, 200), stream=build_png(page_number))

        return document.tobytes()


def build_png(shade: int = 0) -> bytes:
    buffer = io.BytesIO()
    Image.new("RGB", (20, 20), (shade, 20, 30)).save(buffer, "PNG")

    return buffer.getvalue()


def send(
    qa: QaApp,
    client,
    route: str,
    uploads: list[Upload],
    options: dict[str, str] | None = None,
    convert: bool = False,
) -> list[str]:
    files = [(io.BytesIO(content), name) for name, content in uploads]

    with patch(SUBMIT_JOB) as submit:
        response = client.post(
            route,
            data=with_csrf({**(options or {}), "file": files}),
            content_type="multipart/form-data",
        )

    assert response.status_code == 302, response.get_data(as_text=True)
    assert "/conversions/" in response.location, response.location
    job_ids = response.location.rsplit("/", 1)[-1].split(",")

    for call in submit.call_args_list if convert else []:
        process_conversion_job(*call.args)

    if not convert:
        finish_without_converting(qa, job_ids)

    return job_ids


def finish_without_converting(qa: QaApp, job_ids: list[str]) -> None:
    with qa.app.app_context():
        for job_id in job_ids:
            job = db.session.get(ConversionJob, job_id)
            job.status = "done"
            Path(job.output_path).write_bytes(b"resultado")

        db.session.commit()


def download(client, job_ids: list[str]) -> tuple[str, bytes]:
    target = job_ids[0] if len(job_ids) == 1 else f"batch/{','.join(job_ids)}"
    response = client.get(f"/conversions/{target}/download")
    content = response.data
    response.close()

    assert response.status_code == 200

    return read_download_name(response.headers["Content-Disposition"]), content


def read_download_name(disposition: str) -> str:
    ascii_name = re.search(r'filename="([^"]+)"', disposition).group(1)
    encoded_name = re.search(r"filename\*=UTF-8''(\S+)", disposition).group(1)
    readable_name = unquote(encoded_name)

    assert disposition.isascii()
    assert Path(ascii_name).suffix == Path(readable_name).suffix
    assert parse_options_header(disposition)[1]["filename"] in (ascii_name, readable_name)

    return readable_name


def read_entries(content: bytes) -> list[str]:
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        return archive.namelist()


@pytest.mark.parametrize("route", SIMPLE_CONVERTER_ROUTES, ids=lambda route: route.tool_name)
def test_every_tool_delivers_the_original_name(qa: QaApp, client, route) -> None:
    for extension in route.allowed_extensions:
        original = f"{CONTRACT}.{extension}"
        job_ids = send(qa, client, route.url_rule, [(original, build_sample(extension))])
        name, _content = download(client, job_ids)
        suffix = TOOL_SUFFIXES.get(route.tool_name)
        output_extension = route.output_extension or extension
        expected_stem = f"{CONTRACT}_{suffix}" if suffix else CONTRACT

        assert name == f"{expected_stem}.{output_extension}"
        assert name != original
        assert not GENERIC_NAME.search(name)


def test_every_registered_tool_is_covered() -> None:
    simple_tools = {route.tool_name for route in SIMPLE_CONVERTER_ROUTES}

    assert simple_tools | set(COLLECTION_CONVERTERS) == set(converters_by_tool())
    assert set(TOOL_SUFFIXES) <= set(converters_by_tool())


@pytest.mark.parametrize("tool_name", sorted(converters_by_tool()))
@pytest.mark.parametrize("file_count", [1, 12])
def test_long_names_keep_the_ending(tool_name: str, file_count: int) -> None:
    filenames = [f"{LONG_NAME}.pdf"] * file_count

    for extension, max_bytes in (("pdf", MAX_FILENAME_BYTES), ("zip", MAX_ARCHIVE_NAME_BYTES)):
        short_ending = get_output_filename(tool_name, ["a.pdf"] * file_count, extension).removeprefix("a")
        name = get_output_filename(tool_name, filenames, extension)

        assert name.endswith(short_ending)
        assert len(name.encode()) <= max_bytes
        assert name.startswith("Petição inicial")


@pytest.mark.parametrize(
    ("route", "uploads", "expected"),
    [
        ("/convert/pdf-merge", [("Contrato João.pdf", b"%PDF-1.7"), ("Anexo.pdf", b"%PDF-1.7")], "Contrato João_unido.pdf"),
        ("/convert/images-to-pdf", [("RG frente.jpg", b"\xff\xd8\xff")], "RG frente.pdf"),
        ("/convert/images-to-pdf", [("RG frente.jpg", b"\xff\xd8\xff")] * 3, "RG frente_e_mais_2.pdf"),
        ("/convert/files-to-zip", [("Contrato João.pdf", b"%PDF-1.7")], "Contrato João.zip"),
        ("/convert/files-to-zip", [("Contrato João.pdf", b"%PDF-1.7")] * 5, "Contrato João_e_mais_4.zip"),
    ],
)
def test_many_files_into_one_use_the_first_name(
    qa: QaApp,
    client,
    route: str,
    uploads: list[Upload],
    expected: str,
) -> None:
    assert download(client, send(qa, client, route, uploads))[0] == expected


def test_batch_zip_uses_the_first_name_and_keeps_every_file(qa: QaApp, client) -> None:
    uploads = [("Contrato João.pdf", b"%PDF-1.7")] * 2 + [("Anexo.final.pdf", b"%PDF-1.7")]
    name, content = download(client, send(qa, client, "/convert/pdf-to-docx", uploads))

    assert name == "Contrato João_e_mais_2.zip"
    assert read_entries(content) == ["Contrato João.docx", "Contrato João_2.docx", "Anexo.final.docx"]


@pytest.mark.parametrize(
    ("route", "options", "zip_name", "entries"),
    [
        (
            "/convert/pdf-split",
            {"page_ranges": "1,2-3"},
            "_dividido.zip",
            ["_parte_01.pdf", "_parte_02.pdf"],
        ),
        ("/convert/pdf-split-size", {"max_size_mb": "5"}, "_dividido.zip", ["_parte_01.pdf"]),
        (
            "/convert/pdf-to-jpg",
            {},
            "_paginas_jpg.zip",
            ["_pagina_01.jpg", "_pagina_02.jpg", "_pagina_03.jpg"],
        ),
        (
            "/convert/pdf-to-png",
            {},
            "_paginas_png.zip",
            ["_pagina_01.png", "_pagina_02.png", "_pagina_03.png"],
        ),
        (
            "/convert/pdf-extract-images",
            {},
            "_imagens.zip",
            ["_pagina_01_imagem_01.png", "_pagina_02_imagem_01.png", "_pagina_03_imagem_01.png"],
        ),
    ],
)
def test_files_inside_the_zip_carry_the_original_name(
    qa: QaApp,
    client,
    route: str,
    options: dict[str, str],
    zip_name: str,
    entries: list[str],
) -> None:
    uploads = [(f"{CONTRACT}.pdf", build_pdf(page_count=3))]
    name, content = download(client, send(qa, client, route, uploads, options, convert=True))

    assert name == f"{CONTRACT}{zip_name}"
    assert read_entries(content) == [f"{CONTRACT}{entry}" for entry in entries]


def test_files_to_zip_tells_repeated_names_apart(qa: QaApp, client) -> None:
    uploads = [("RG João.png", build_png()), ("RG João.png", build_png(9)), ("Notas.v2.txt", b"texto")]
    name, content = download(client, send(qa, client, "/convert/files-to-zip", uploads, convert=True))

    assert name == "RG João_e_mais_2.zip"
    assert read_entries(content) == ["RG João.png", "RG João_2.png", "Notas.v2.txt"]


@pytest.mark.parametrize(
    ("original", "expected"),
    [
        ("Contrato_comprimido.pdf", "Contrato_comprimido.pdf"),
        ("Contrato_COMPRIMIDO (2).pdf", "Contrato_COMPRIMIDO (2).pdf"),
        ("Contrato_assinado.pdf", "Contrato_assinado_comprimido.pdf"),
        ("Contrato comprimido.pdf", "Contrato comprimido.pdf"),
        ("Contrato descomprimido.pdf", "Contrato descomprimido_comprimido.pdf"),
        ("Contrato.PDF", "Contrato_comprimido.pdf"),
    ],
)
def test_same_suffix_is_not_repeated(original: str, expected: str) -> None:
    assert get_output_filename("pdf_compress", [original], "pdf") == expected


def test_numbers_sort_in_page_order() -> None:
    pages = [get_page_filename("Processo", number, 1200, "jpg") for number in range(1, 1201)]
    parts = [get_part_filename("Processo", number, 100) for number in range(1, 101)]

    assert pages == sorted(pages)
    assert parts == sorted(parts)
    assert parts[0] == "Processo_parte_001.pdf"


def test_long_zip_and_its_files_still_open_on_windows() -> None:
    names = [get_part_filename(LONG_NAME, number, 12) for number in range(1, 13)]
    archive_name = get_archive_filename([f"{LONG_NAME}.pdf"] * 12)

    assert len(set(names)) == 12
    assert max(len(name.encode()) for name in names) <= MAX_ARCHIVE_ENTRY_BYTES
    assert len(archive_name.encode()) <= MAX_ARCHIVE_NAME_BYTES
    assert archive_name.endswith("_e_mais_11.zip")


def test_job_resumed_after_a_restart_still_knows_the_name(qa: QaApp) -> None:
    received = {}
    job_id = qa.add_job(original_filename=f"{CONTRACT}.pdf")

    def convert(_input_path: str, output_path: str, options: dict) -> None:
        received.update(options)
        Path(output_path).write_bytes(b"resultado")

    process_conversion_job(qa.app, job_id, convert)

    assert received["document_name"] == CONTRACT


def test_page_made_from_an_untitled_pdf_uses_the_original_name(qa: QaApp, client) -> None:
    uploads = [(f"{CONTRACT}.pdf", build_pdf(page_count=1))]
    _name, content = download(client, send(qa, client, "/convert/pdf-to-html", uploads, convert=True))

    assert f"<title>{CONTRACT}</title>" in content.decode()


def test_pdf_made_from_a_page_receives_the_original_name(qa: QaApp, client) -> None:
    def render(_content: str, output_path: str, document_name: str) -> None:
        Path(output_path).write_text(document_name, encoding="utf-8")

    with patch(HTML_RENDERER, side_effect=render):
        job_ids = send(qa, client, "/convert/html-to-pdf", [(f"{CONTRACT}.html", b"<p>Oi</p>")], convert=True)

    assert download(client, job_ids)[1].decode() == CONTRACT
