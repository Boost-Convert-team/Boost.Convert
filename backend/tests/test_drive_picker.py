import json
import sys
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlencode, urlsplit

import pymupdf
from playwright.sync_api import Browser, Error as BrowserError, Playwright, Route, expect, sync_playwright
from werkzeug.serving import make_server

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app import create_app
from Blueprints.main.drive_settings import DrivePickerSettings
from config import Config
from extensions import db
from security import clear_rate_limit_state

CLIENT_ID = "123456789-exemplo.apps.googleusercontent.com"
ENABLED = DrivePickerSettings(client_id=CLIENT_ID)
DISABLED = DrivePickerSettings(client_id="")
UPLOAD_PAGES = ("/", "/tools/pdf-merge")
GOOGLE_DOC = "application/vnd.google-apps.document"
GOOGLE_FORM = "application/vnd.google-apps.form"
PDF_TYPE = "application/pdf"
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
AUTHORIZATION_URL = "https://accounts.google.com/o/oauth2/v2/auth"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.file"
MEGABYTE = 1024 * 1024


class DriveSettingsTests(unittest.TestCase):
    def test_follows_the_google_login_client(self) -> None:
        for client_id, enabled in ((CLIENT_ID, True), ("", False)):
            with (
                self.subTest(client_id=client_id),
                patch.dict("os.environ", {"GOOGLE_CLIENT_ID": client_id}, clear=True),
            ):
                self.assertEqual(enabled, DrivePickerSettings.from_env().enabled)


class DriveTestCase(unittest.TestCase):
    def setUp(self) -> None:
        clear_rate_limit_state()
        Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        Config.SQLALCHEMY_ENGINE_OPTIONS = {}
        self.app = create_app()
        self.app.config.update(TESTING=True, DRIVE_PICKER=ENABLED)

        with self.app.app_context():
            db.create_all()

        self.client = self.app.test_client()

    def tearDown(self) -> None:
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def get_policy(self, path: str) -> str:
        return self.client.get(path).headers["Content-Security-Policy"]

    def get_page(self, path: str) -> str:
        return self.client.get(path).get_data(as_text=True)


class DrivePageTests(DriveTestCase):
    def test_without_the_key_nothing_changes(self) -> None:
        self.app.config["DRIVE_PICKER"] = DISABLED

        for path in UPLOAD_PAGES:
            with self.subTest(path=path):
                page = self.get_page(path)

                self.assertNotIn("data-drive-button", page)
                self.assertNotIn("js/drive_", page)
                self.assertNotIn("has-drive", page)
                self.assertIn("connect-src 'self';", self.get_policy(path))

        self.assertNotIn("Google Drive", self.get_page("/privacy"))

    def test_with_the_key_only_upload_pages_get_the_button_and_the_origins(self) -> None:
        for path in UPLOAD_PAGES:
            with self.subTest(path=path):
                page = self.get_page(path)
                policy = self.get_policy(path)

                self.assertEqual(1, page.count("data-drive-button"))
                self.assertIn('data-return-path="/drive/retorno"', page)
                self.assertIn("script-src 'self' 'unsafe-inline';", policy)
                self.assertIn("frame-src 'none'", policy)
                self.assertIn("connect-src 'self' https://www.googleapis.com/drive/v3/files/;", policy)

        for path in ("/tools", "/planos", "/login"):
            with self.subTest(path=path):
                self.assertIn("connect-src 'self';", self.get_policy(path))

    def test_return_page_is_private(self) -> None:
        response = self.client.get("/drive/retorno")

        self.assertEqual(200, response.status_code)
        self.assertEqual("no-store", response.headers["Cache-Control"])
        self.assertIn("noindex", response.headers["X-Robots-Tag"])

    def test_privacy_page_explains_the_use(self) -> None:
        page = self.get_page("/privacy")

        self.assertIn('id="google-drive"', page)
        self.assertIn("https://developers.google.com/terms/api-services-user-data-policy", page)
        self.assertIn("Uso Limitado", page)


class DriveBrowserTests(DriveTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.base_url = self.start_server()
        self.files: dict[str, dict[str, object]] = {}
        self.requested: list[str] = []
        self.violations: list[str] = []
        self.page = self.open_browser().new_page(locale="pt-BR")
        self.page.set_default_timeout(15000)
        self.page.on("console", self.collect_violation)
        self.google_answer: dict[str, str] | None = None
        self.google_requests: list[dict[str, str]] = []
        self.page.context.route(f"{AUTHORIZATION_URL}**", self.answer_authorization)
        self.page.route("https://www.googleapis.com/drive/v3/files/**", self.answer_drive)

    def start_server(self) -> str:
        server = make_server("127.0.0.1", 0, self.app, threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        return f"http://127.0.0.1:{server.server_port}"

    def open_browser(self) -> Browser:
        playwright = sync_playwright().start()
        self.addCleanup(playwright.stop)
        browser = launch_available_browser(playwright)

        if browser is None:
            self.skipTest("Nenhum Chromium disponível")

        self.addCleanup(browser.close)

        return browser

    def collect_violation(self, message) -> None:
        if "Content Security Policy" in message.text:
            self.violations.append(message.text)

    def answer_authorization(self, route: Route) -> None:
        request = {name: values[0] for name, values in parse_qs(urlsplit(route.request.url).query).items()}
        self.google_requests.append(request)
        script = ""

        if self.google_answer is not None:
            answer = urlencode({"state": request["state"], **self.google_answer})
            script = f"<script>location.replace({json.dumps(request['redirect_uri'] + '#' + answer)})</script>"

        route.fulfill(
            status=200,
            body=f"<!DOCTYPE html><title>Google</title>{script}",
            content_type="text/html",
            headers={"Cross-Origin-Opener-Policy": "same-origin"},
        )

    def answer_drive(self, route: Route) -> None:
        url = urlsplit(route.request.url)
        file_id, _, action = url.path.removeprefix("/drive/v3/files/").partition("/")
        query = parse_qs(url.query)
        file = self.files[file_id]
        is_content = action == "export" or query.get("alt") == ["media"]
        self.requested.append(f"{file_id}:{action or ('media' if is_content else 'details')}")

        self.assertEqual("Bearer token-de-teste", route.request.headers["authorization"])

        if not is_content:
            self.answer_details(route, file_id, file)
            return

        if action == "export":
            file["export_type"] = query["mimeType"][0]

        self.answer_content(route, file)

    def answer_details(self, route: Route, file_id: str, file: dict[str, object]) -> None:
        if file.get("details_status"):
            fulfill_drive_error(route, file["details_status"], file.get("reason", ""))
            return

        details = {
            "id": file_id,
            "name": file["name"],
            "mimeType": file["type"],
            "size": str(file.get("size", len(file.get("content", b"")))),
            "modifiedTime": "2026-12-01T10:00:00Z",
            "capabilities": {"canDownload": file.get("can_download", True)},
        }
        route.fulfill(status=200, json=details, headers={"Access-Control-Allow-Origin": "*"})

    def answer_content(self, route: Route, file: dict[str, object]) -> None:
        if file.get("hangs"):
            return

        if file.get("drops"):
            route.abort("connectionreset")
            return

        if file.get("content_status"):
            fulfill_drive_error(route, file["content_status"], file.get("reason", ""))
            return

        route.fulfill(status=200, body=file["content"], headers={"Access-Control-Allow-Origin": "*"})

    def add_file(self, file_id: str, name: str, mime_type: str = PDF_TYPE, **details: object) -> None:
        self.files[file_id] = {"name": name, "type": mime_type, "content": create_pdf(), **details}

    def open(self, path: str) -> None:
        self.page.goto(f"{self.base_url}{path}")

    @property
    def button(self):
        return self.page.locator("[data-drive-button]")

    @property
    def note(self):
        return self.page.locator(".upload-note")

    @property
    def hero_message(self):
        return self.page.locator("[data-hero-upload-message]")

    def choose(self, *file_ids: str) -> None:
        self.google_answer = {
            "access_token": "token-de-teste",
            "scope": DRIVE_SCOPE,
            "picked_file_ids": ",".join(file_ids),
        }
        self.button.click()

    def expect_google_closed(self) -> None:
        self.page.wait_for_timeout(300)
        self.assertEqual([self.page], self.page.context.pages)

    def expect_files(self, *names: str) -> None:
        expect(self.page.locator(".upload-zone .file-name")).to_have_text(list(names))

    def test_google_is_only_contacted_after_the_click(self) -> None:
        contacted = []
        self.page.on("request", lambda request: contacted.append(request.url) if "google" in urlsplit(request.url).netloc else None)
        self.page.goto(self.base_url)
        self.button.focus()
        self.page.wait_for_load_state("networkidle")

        self.assertEqual([], contacted)

    def test_several_files_reach_the_tool_and_are_converted(self) -> None:
        self.add_file("a", "contrato.pdf")
        self.add_file("b", "contrato.pdf")
        self.add_file("c", "Procuração", content=create_pdf())
        self.open("/tools/pdf-merge")
        self.choose("a", "b", "c")

        self.expect_files("contrato.pdf", "contrato (2).pdf", "Procuração.pdf")

        request = self.google_requests[0]

        self.assertEqual(CLIENT_ID, request["client_id"])
        self.assertEqual(DRIVE_SCOPE, request["scope"])
        self.assertEqual(f"{self.base_url}/drive/retorno", request["redirect_uri"])
        self.assertEqual("true", request["trigger_onepick"])
        self.assertEqual("true", request["allow_multiple"])
        self.assertIn(PDF_TYPE, request["mimetypes"].split(","))
        self.assertNotIn("image/png", request["mimetypes"])

        self.page.locator(".converter-button").click()
        self.page.wait_for_url("**/conversions/**")
        self.assertEqual([], self.violations)

    def test_home_shows_the_tools_and_hands_the_file_over(self) -> None:
        self.add_file("a", "contrato.pdf")
        self.page.on("filechooser", lambda _chooser: self.fail("abriu o seletor do computador"))
        self.open("/")
        self.choose("a")
        self.page.locator('.hero-upload-output-option[data-route="/convert/pdf-protect"]').click()
        self.page.wait_for_url("**/tools/pdf-protect")

        self.expect_files("contrato.pdf")

    def test_google_doc_becomes_the_format_the_tool_takes(self) -> None:
        for path, extension, mime_type in (("/tools/docx-to-pdf", "docx", DOCX_TYPE), ("/tools/pdf-protect", "pdf", PDF_TYPE)):
            with self.subTest(path=path):
                self.add_file("doc", "Petição v1.2", GOOGLE_DOC)
                self.open(path)
                self.choose("doc")

                self.expect_files(f"Petição v1.2.{extension}")
                self.assertEqual(mime_type, self.files["doc"]["export_type"])
                self.assertIn(GOOGLE_DOC, self.google_requests[-1]["mimetypes"])

    def test_home_exports_google_docs_and_follows_the_format_already_there(self) -> None:
        self.add_file("doc", "Petição", GOOGLE_DOC)
        self.add_file("pdf", "contrato.pdf")
        self.open("/")
        self.choose("doc")

        expect(self.page.locator("[data-hero-selected-file]")).to_contain_text("Petição.docx")

        self.open("/")
        self.choose("pdf")
        expect(self.page.locator("[data-hero-selected-file]")).to_contain_text("contrato.pdf")
        self.choose("doc")

        expect(self.page.locator("[data-hero-selected-file]")).to_contain_text("2 arquivos")
        self.assertEqual(PDF_TYPE, self.files["doc"]["export_type"])

    def test_file_over_the_plan_is_refused_before_the_download(self) -> None:
        self.add_file("big", "enorme.pdf", size=51 * MEGABYTE)
        self.add_file("ok", "contrato.pdf")
        self.open("/tools/pdf-protect")
        self.choose("big", "ok")

        self.expect_files("contrato.pdf")
        expect(self.note).to_contain_text("passam de 50 MB")
        expect(self.page.locator("[data-upload-upgrade]")).to_be_visible()
        self.assertNotIn("big:media", self.requested)

        self.open("/")
        self.choose("big")

        expect(self.hero_message).to_contain_text("passam de 50 MB")
        self.assertNotIn("big:media", self.requested)

    def test_formats_the_site_does_not_take_are_refused_before_the_download(self) -> None:
        self.add_file("exe", "programa.exe", "application/octet-stream")
        self.add_file("form", "Pesquisa", GOOGLE_FORM)
        self.open("/")

        self.choose("exe")
        expect(self.hero_message).to_have_text("Ainda não convertemos .exe.")

        self.choose("form")
        expect(self.hero_message).to_contain_text("Este tipo de arquivo do Google não pode ser usado aqui: “Pesquisa”")
        self.assertEqual({"exe:details", "form:details"}, set(self.requested))

    def test_drive_refusals_are_explained_and_do_not_stop_the_others(self) -> None:
        refusals = {
            "O dono não permite baixar “a.pdf”": {"can_download": False},
            "até 10 MB": {"mime_type": GOOGLE_DOC, "content_status": 403, "reason": "exportSizeLimitExceeded"},
            "não encontrou um dos arquivos": {"details_status": 404, "reason": "notFound"},
            "A conexão caiu ao baixar “a.pdf”": {"drops": True},
            "Não foi possível baixar “a.pdf”": {"content_status": 403, "reason": "accessNotConfigured"},
        }

        for message, details in refusals.items():
            with self.subTest(message=message):
                self.add_file("a", "a.pdf", **details)
                self.add_file("b", "b.pdf")
                self.open("/tools/pdf-protect")
                self.choose("a", "b")

                self.expect_files("b.pdf")
                expect(self.note).to_contain_text(message)
                expect(self.page.locator(".converter-button")).to_be_enabled()

    def test_authorization_failures_are_explained(self) -> None:
        self.open("/tools/pdf-protect")
        answers = {
            "Você não liberou o acesso": {"error": "access_denied"},
            "Não foi possível abrir o Google Drive agora": {"error": "server_error"},
        }

        for message, answer in answers.items():
            with self.subTest(message=message):
                self.google_answer = answer
                self.button.click()

                expect(self.note).to_contain_text(message)
                self.expect_google_closed()

    def test_unchecked_permission_is_explained(self) -> None:
        self.open("/tools/pdf-protect")
        self.google_answer = {"access_token": "token-de-teste", "scope": ""}
        self.button.click()

        expect(self.note).to_contain_text("Você não liberou o acesso")

    def test_blocked_window_is_explained(self) -> None:
        self.page.add_init_script("window.open = () => null;")
        self.open("/tools/pdf-protect")
        self.button.click()

        expect(self.note).to_contain_text("bloqueou a janela do Google")

    def test_google_window_closes_after_the_choice(self) -> None:
        self.add_file("a", "contrato.pdf")
        self.open("/tools/pdf-protect")
        self.choose("a")

        self.expect_files("contrato.pdf")
        self.expect_google_closed()

    def test_choosing_nothing_changes_nothing(self) -> None:
        self.open("/tools/pdf-protect")
        default_note = self.note.inner_text()
        self.choose()

        self.expect_google_closed()
        expect(self.note).to_have_text(default_note)
        self.assertEqual([], self.requested)

    def test_closing_the_google_window_allows_another_try(self) -> None:
        self.add_file("a", "contrato.pdf")
        self.open("/tools/pdf-protect")
        default_note = self.note.inner_text()

        with self.page.expect_popup() as google_window:
            self.button.click()

        google_window.value.close()
        expect(self.note).to_have_text(default_note)

        self.choose("a")
        self.expect_files("contrato.pdf")

    def test_answers_from_another_request_are_ignored(self) -> None:
        self.add_file("a", "contrato.pdf")
        self.open("/tools/pdf-protect")
        self.google_answer = {
            "state": "outro",
            "access_token": "token-de-teste",
            "scope": DRIVE_SCOPE,
            "picked_file_ids": "a",
        }
        self.button.click()
        self.expect_google_closed()

        self.assertEqual([], self.requested)

    def test_tool_pages_show_only_the_drive_logo(self) -> None:
        self.open("/tools/pdf-protect")

        expect(self.button.locator("[data-drive-label]")).to_be_hidden()
        expect(self.button).to_have_accessible_name("Escolher arquivos do Google Drive")

    def test_expired_token_asks_for_access_again(self) -> None:
        self.add_file("a", "a.pdf", details_status=401)
        self.open("/tools/pdf-protect")
        self.choose("a")

        expect(self.note).to_contain_text("O acesso ao Google Drive expirou")

        self.add_file("a", "a.pdf")
        self.choose("a")

        self.expect_files("a.pdf")
        self.assertEqual(2, len(self.google_requests))

    def test_download_can_be_cancelled(self) -> None:
        self.add_file("a", "a.pdf", hangs=True)
        self.open("/tools/pdf-protect")
        self.choose("a")

        expect(self.button).to_have_accessible_name("Cancelar o download do Google Drive")
        expect(self.note).to_contain_text("Baixando do Google Drive")
        self.button.click()

        expect(self.note).to_contain_text("foi cancelado")
        expect(self.button).to_have_accessible_name("Escolher arquivos do Google Drive")

    def test_buttons_fit_the_phone(self) -> None:
        self.page.set_viewport_size({"width": 360, "height": 740})

        for path in UPLOAD_PAGES:
            with self.subTest(path=path):
                self.page.goto(f"{self.base_url}{path}")

                self.assertLess(self.button.bounding_box()["height"], 50)
                self.assertLess(self.button.bounding_box()["width"], 180)
                self.assertLessEqual(self.page.evaluate("document.documentElement.scrollWidth"), 360)

        self.page.goto(self.base_url)

        self.assertLess(self.page.locator(".hero-upload-actions .button-primary").bounding_box()["height"], 50)

    def test_keyboard_opens_the_picker(self) -> None:
        self.add_file("a", "contrato.pdf")
        self.open("/")
        self.google_answer = {"access_token": "token-de-teste", "scope": DRIVE_SCOPE, "picked_file_ids": "a"}
        self.button.press("Enter")

        expect(self.page.locator("[data-hero-selected-file]")).to_contain_text("contrato.pdf")


def launch_available_browser(playwright: Playwright) -> Browser | None:
    for options in ({"args": ["--no-sandbox"]}, {"channel": "msedge"}):
        try:
            return playwright.chromium.launch(**options)
        except BrowserError:
            continue

    return None


def fulfill_drive_error(route: Route, status: int, reason: str) -> None:
    route.fulfill(
        status=status,
        body=json.dumps({"error": {"code": status, "errors": [{"reason": reason}]}}),
        headers={"Access-Control-Allow-Origin": "*"},
    )


def create_pdf() -> bytes:
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), "Contrato")

        return document.tobytes()


if __name__ == "__main__":
    unittest.main()
