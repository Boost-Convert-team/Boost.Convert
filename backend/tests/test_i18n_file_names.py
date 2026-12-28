import re
import sys
from collections.abc import Iterator
from pathlib import Path

import pytest

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from Blueprints.services.convertions_services.naming.name_words import (
    PORTUGUESE_WORDS,
    WORDS_BY_LANGUAGE,
)
from Blueprints.services.convertions_services.naming.output_names import get_output_filename
from extensions import db
from i18n.languages import LANGUAGES
from models import ConversionJob, Usuario
from qa_seguranca_app import QaApp
from test_output_names import build_pdf, download, read_entries, send

PDF = b"%PDF-1.7"
FILE_NAME_PATTERN = re.compile(r"[a-z]+(?:_[a-z]+)*")


@pytest.fixture
def qa() -> Iterator[QaApp]:
    qa_app = QaApp()
    yield qa_app
    qa_app.close()


def open_browser(qa: QaApp, language: str):
    with qa.app.app_context():
        user = Usuario(email="pro@example.com", plano="pro")
        db.session.add(user)
        db.session.commit()
        user_id = user.id

    client = qa.visitor(user_id=user_id)
    client.environ_base["HTTP_ACCEPT_LANGUAGE"] = language

    return client


def test_every_language_names_every_tool() -> None:
    assert set(WORDS_BY_LANGUAGE) == set(LANGUAGES)

    for words in WORDS_BY_LANGUAGE.values():
        suffixes = words.tool_suffixes

        assert set(suffixes) == set(PORTUGUESE_WORDS.tool_suffixes)
        assert all(FILE_NAME_PATTERN.fullmatch(suffix) for suffix in suffixes.values())
        assert all(FILE_NAME_PATTERN.fullmatch(word) for word in (words.part, words.page, words.image))
        assert words.more_files.format(count=4).isascii()


@pytest.mark.parametrize(
    ("language", "route", "file_count", "expected"),
    [
        ("en-US", "/convert/pdf-merge", 2, "Contract_merged.pdf"),
        ("es-MX", "/convert/pdf-merge", 2, "Contract_unido.pdf"),
        ("en-US", "/convert/pdf-protect", 1, "Contract_protected.pdf"),
        ("en-US", "/convert/files-to-zip", 5, "Contract_and_4_more.zip"),
        ("es-MX", "/convert/files-to-zip", 5, "Contract_y_4_mas.zip"),
    ],
)
def test_download_name_follows_the_language(
    qa: QaApp,
    language: str,
    route: str,
    file_count: int,
    expected: str,
) -> None:
    client = open_browser(qa, language)
    options = {"pdf_password": "segredo123"}

    assert download(client, send(qa, client, route, [("Contract.pdf", PDF)] * file_count, options))[0] == expected


@pytest.mark.parametrize(
    ("language", "route", "zip_name", "first_entry"),
    [
        ("en-US", "/convert/pdf-split", "Contract_split.zip", "Contract_part_01.pdf"),
        ("en-US", "/convert/pdf-split-size", "Contract_split.zip", "Contract_part_01.pdf"),
        ("en-US", "/convert/pdf-to-jpg", "Contract_pages_jpg.zip", "Contract_page_01.jpg"),
        ("en-US", "/convert/pdf-to-png", "Contract_pages_png.zip", "Contract_page_01.png"),
        ("en-US", "/convert/pdf-extract-images", "Contract_images.zip", "Contract_page_01_image_01.png"),
        ("es-MX", "/convert/pdf-extract-images", "Contract_imagenes.zip", "Contract_pagina_01_imagen_01.png"),
        ("pt-BR", "/convert/pdf-extract-images", "Contract_imagens.zip", "Contract_pagina_01_imagem_01.png"),
    ],
)
def test_names_inside_the_zip_follow_the_language_of_the_upload(
    qa: QaApp,
    language: str,
    route: str,
    zip_name: str,
    first_entry: str,
) -> None:
    client = open_browser(qa, language)
    options = {"page_ranges": "1,2", "max_size_mb": "5"}
    job_ids = send(qa, client, route, [("Contract.pdf", build_pdf(page_count=2))], options, convert=True)
    name, content = download(client, job_ids)

    assert name == zip_name
    assert read_entries(content)[0] == first_entry


def test_batch_zip_uses_the_language_of_the_download(qa: QaApp) -> None:
    client = open_browser(qa, "pt-BR")
    job_ids = send(qa, client, "/convert/pdf-to-docx", [("Contract.pdf", PDF)] * 2)
    client.environ_base["HTTP_ACCEPT_LANGUAGE"] = "en-US"

    assert download(client, job_ids)[0] == "Contract_and_1_more.zip"


@pytest.mark.parametrize("filename", ["Contrato_assinado.pdf", "Contract_signed.pdf", "Contrato_firmado (2).pdf"])
@pytest.mark.parametrize("language", list(LANGUAGES))
def test_suffix_is_recognised_in_every_language(qa: QaApp, language: str, filename: str) -> None:
    with qa.app.test_request_context("/", headers={"Accept-Language": language}):
        assert get_output_filename("pdf_sign", [filename], "pdf") == filename


def test_portuguese_job_keeps_its_options_unchanged(qa: QaApp) -> None:
    saved = {}

    client = open_browser(qa, "pt")

    for language in LANGUAGES:
        client.environ_base["HTTP_ACCEPT_LANGUAGE"] = language
        job_id = send(qa, client, "/convert/pdf-to-docx", [("Contract.pdf", PDF)])[0]

        with qa.app.app_context():
            saved[language] = db.session.get(ConversionJob, job_id).options.get("name_language")

    assert saved == {"pt": None, "en": "en", "es": "es"}
