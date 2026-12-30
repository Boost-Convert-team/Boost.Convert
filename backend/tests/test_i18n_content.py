import json
import re
import sys
import unicodedata
import unittest
from functools import lru_cache
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch
from urllib.parse import urlsplit

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.auth.account_email import build_password_reset_email, build_team_invite_email
from Blueprints.auth.mail_settings import MailSettings
from Blueprints.main.tool_search import build_tool_search_index
from Blueprints.services.convertions_services.conversion_rules.conversion_options import (
    CONVERSION_OPTIONS_BY_ROUTE,
    get_displayed_conversion_options,
    sanitize_conversion_options,
)
from i18n.catalog import load_catalogs
from i18n.extraction import is_language_neutral
from i18n.languages import LANGUAGES, SOURCE_LANGUAGE, TRANSLATED_LANGUAGES
from i18n.messages import build_message_pattern, localize, translate, translate_message
from qa_seguranca_app import QaApp, with_csrf

MAIL = MailSettings(username="suporte@example.com", password="segredo")
TEXT_ATTRIBUTES = frozenset({"alt", "aria-label", "content", "placeholder", "title"})
TECHNICAL_TEXTS = frozenset(
    {
        "index, follow",
        "noindex, follow",
        "width=device-width, initial-scale=1.0",
    }
)
SPANISH_TWINS = frozenset({"OCR: PDF escaneado"})
SEARCHES = {
    "en": {
        "merge pdf": "pdf-merge",
        "split pdf": "pdf-split",
        "compress pdf": "pdf-compress",
        "sign pdf": "pdf-sign",
        "redact pdf": "pdf-redact",
        "word to pdf": "docx-to-pdf",
        "image to pdf": "images-to-pdf",
        "resize image": "image-resize",
        "page numbers": "pdf-number-pages",
        "watermark": "pdf-watermark",
        "unlock pdf": "pdf-unlock",
    },
    "es": {
        "unir pdf": "pdf-merge",
        "dividir pdf": "pdf-split",
        "comprimir pdf": "pdf-compress",
        "firmar pdf": "pdf-sign",
        "censurar pdf": "pdf-redact",
        "word a pdf": "docx-to-pdf",
        "imagenes a pdf": "images-to-pdf",
        "redimensionar imagen": "image-resize",
        "numerar paginas": "pdf-number-pages",
        "marca de agua": "pdf-watermark",
        "desbloquear pdf": "pdf-unlock",
    },
}
STORED_ERRORS = (
    ("A senha do PDF está incorreta.", "The PDF password is incorrect."),
    ("Texto que ninguém traduziu.", "Texto que ninguém traduziu."),
    ("", ""),
)


class PageTextCollector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.texts: set[str] = set()
        self.schemas: list[object] = []
        self.is_schema = False

    def handle_starttag(self, tag: str, attributes: list[tuple[str, str | None]]) -> None:
        values = dict(attributes)
        self.is_schema = values.get("type") == "application/ld+json"
        self.texts.update(value.strip() for name, value in attributes if value and name in TEXT_ATTRIBUTES)

    def handle_data(self, data: str) -> None:
        if self.is_schema and data.strip():
            self.schemas.append(json.loads(data))
        elif self.lasttag not in {"script", "style"}:
            self.texts.add(re.sub(r"\s+", " ", data).strip())


class ContentTests(unittest.TestCase):
    def setUp(self) -> None:
        self.qa = QaApp()
        self.addCleanup(self.qa.close)

    def request_in(self, language: str):
        return self.qa.app.test_request_context("/", headers={"Accept-Language": language})

    def read_page(self, path: str, language: str) -> set[str]:
        response = self.qa.visitor().get(path, headers={"Accept-Language": language})
        collector = PageTextCollector()
        collector.feed(response.text)

        return collector.texts | set(list_schema_texts(collector.schemas))

    def test_public_pages_have_no_portuguese_left(self) -> None:
        sitemap = self.qa.visitor().get("/sitemap.xml").text
        paths = [urlsplit(address).path for address in re.findall(r"<loc>(.*?)</loc>", sitemap)]

        self.assertGreater(len(paths), 100)

        for path in [*paths, "/login", "/cadastro", "/dashboard", "/pagina-que-nao-existe"]:
            portuguese = self.read_page(path, "pt-BR")

            for language in TRANSLATED_LANGUAGES:
                repeated = portuguese & self.read_page(path, language)

                with self.subTest(path=path, language=language):
                    self.assertEqual([], sorted(text for text in repeated if is_untranslated(text, language)))

    def test_option_values_are_the_same_in_every_language(self) -> None:
        for route in CONVERSION_OPTIONS_BY_ROUTE:
            for language in LANGUAGES:
                with self.subTest(route=route, language=language), self.request_in(language):
                    options = get_displayed_conversion_options(route)
                    choices = {option["name"]: list_choice_values(option) for option in options}
                    allowed = CONVERSION_OPTIONS_BY_ROUTE[route]

                    self.assertEqual([option["name"] for option in allowed], list(choices))

                    for option in allowed:
                        self.assertLessEqual(choices[option["name"]], list_choice_values(option))

                    for name, values in choices.items():
                        for value in values:
                            self.assertEqual(value, sanitize_conversion_options(route, {name: value})[name])

    def test_csv_separator_follows_the_excel_of_each_language(self) -> None:
        route = "/convert/xlsx-to-csv"

        for language, separator in {"pt-BR": "semicolon", "es": "semicolon", "en": "comma"}.items():
            with self.subTest(language=language), self.request_in(language):
                self.assertEqual(separator, get_displayed_conversion_options(route)[0]["default"])
                self.assertEqual({"csv_separator": separator}, sanitize_conversion_options(route, {}))

    def test_tools_are_found_in_each_language(self) -> None:
        for language, searches in SEARCHES.items():
            with self.request_in(language):
                index = build_tool_search_index(LANGUAGES[language])

            for query, slug in searches.items():
                with self.subTest(language=language, query=query):
                    found = [item["url"] for item in index if matches(query, item)]

                    self.assertIn(f"/tools/{slug}", found)

    def test_every_tool_keeps_its_address(self) -> None:
        addresses = {}

        for code, language in LANGUAGES.items():
            with self.request_in(code):
                addresses[code] = [item["url"] for item in build_tool_search_index(language)]

        self.assertEqual(addresses["pt"], addresses["en"])
        self.assertEqual(addresses["pt"], addresses["es"])

    def test_stored_errors_are_shown_in_the_language_of_the_visitor(self) -> None:
        for stored, expected in STORED_ERRORS:
            with self.subTest(stored=stored), self.request_in("en"):
                self.assertEqual(expected, translate_message(stored))

        job_id = self.qa.add_job("failed", error_message="A senha do PDF está incorreta.")
        client = self.qa.visitor()

        for language, expected in (
            ("pt-BR", "A senha do PDF está incorreta."),
            ("en", "The PDF password is incorrect."),
            ("es", "La contraseña del PDF es incorrecta."),
        ):
            with self.subTest(language=language):
                headers = {"Accept-Language": language}
                status = client.get(f"/conversions/{job_id}/status", headers=headers).json

                self.assertEqual(expected, status["error_message"])
                self.assertIn(expected, client.get(f"/conversions/{job_id}", headers=headers).text)

    def test_removed_file_names_follow_the_language_but_real_names_do_not(self) -> None:
        self.qa.add_job("done", original_filename="arquivo_removido", output_filename="arquivo_convertido_removido.pdf")
        self.qa.add_job("done", original_filename="Documento.docx", output_filename="Documento.pdf")
        client = self.qa.visitor()

        for language, expected in (
            ("pt-BR", ("arquivo_removido", "arquivo_convertido_removido.pdf")),
            ("en", ("removed_file", "removed_converted_file.pdf")),
            ("es", ("archivo_eliminado", "archivo_convertido_eliminado.pdf")),
        ):
            page = client.get("/conta", headers={"Accept-Language": language}).text

            for name in (*expected, "Documento.docx", "Documento.pdf"):
                with self.subTest(language=language, name=name):
                    self.assertIn(f'title="{name}"', page)

    def test_upload_errors_follow_the_language(self) -> None:
        for language, expected in (("en", "No file"), ("es", "Ningún archivo")):
            with self.subTest(language=language):
                page = self.qa.visitor().post(
                    "/convert/pdf-to-docx",
                    data=with_csrf(),
                    headers={"Accept-Language": language},
                )

                self.assertIn(expected, page.text)

    def test_emails_are_written_in_the_language_of_the_request(self) -> None:
        subjects = {}

        for language in LANGUAGES:
            with self.request_in(language):
                reset = build_password_reset_email(MAIL, "ana@example.com", "https://site/link", 30)
                invite = build_team_invite_email(MAIL, "ana@example.com", "dono@example.com", "https://site/link")

            subjects[language] = (reset["Subject"], invite["Subject"])
            self.assertIn("https://site/link", reset.get_content())
            self.assertIn("dono@example.com", invite.get_content())

        self.assertEqual(3, len(set(subjects.values())))
        self.assertEqual("Create a new password on BoostConvert", subjects["en"][0])

    def test_portuguese_never_reads_the_catalogs(self) -> None:
        record = {"title": "Juntar PDF", "steps": ("Um", "Dois")}

        with self.request_in("pt-BR"), patch("i18n.messages.load_catalogs", side_effect=AssertionError):
            self.assertIs(record, localize(record))
            self.assertEqual("Juntar PDF", translate("Juntar PDF"))
            self.assertEqual("Erro qualquer.", translate_message("Erro qualquer."))

    def test_background_work_without_a_request_uses_portuguese(self) -> None:
        self.assertEqual("Juntar PDF", translate("Juntar PDF"))
        self.assertEqual("pt", SOURCE_LANGUAGE.code)


def list_schema_texts(value: object, key: str = ""):
    if isinstance(value, dict):
        for name, item in value.items():
            yield from list_schema_texts(item, name)
    elif isinstance(value, list):
        for item in value:
            yield from list_schema_texts(item, key)
    elif isinstance(value, str) and key in {"description", "headline", "name", "text"}:
        yield value


def is_untranslated(text: str, language: str) -> bool:
    return (
        " " in text
        and text not in TECHNICAL_TEXTS
        and not all(is_same_on_purpose(part, language) for part in text.split(" -> "))
        and not is_same_on_purpose(text, language)
    )


def is_same_on_purpose(text: str, language: str) -> bool:
    return (
        is_language_neutral(text)
        or (language == "es" and text in SPANISH_TWINS)
        or any(pattern.fullmatch(text) for pattern in get_shared_patterns(language))
    )


@lru_cache(maxsize=len(TRANSLATED_LANGUAGES))
def get_shared_patterns(language: str) -> list[re.Pattern[str]]:
    catalog = load_catalogs()[language]

    return [build_message_pattern(source) for source, text in catalog.items() if source == text]


def list_choice_values(option: dict[str, object]) -> set[str]:
    return {choice["value"] for choice in option.get("choices", ())}


def matches(query: str, item: dict[str, str]) -> bool:
    text = remove_accents(json.dumps(item, ensure_ascii=False))

    return all(word in text for word in query.split())


def remove_accents(text: str) -> str:
    decomposed = unicodedata.normalize("NFD", text.lower())

    return "".join(character for character in decomposed if not unicodedata.combining(character))


if __name__ == "__main__":
    unittest.main()
