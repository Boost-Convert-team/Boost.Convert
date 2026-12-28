import json
import stat
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest.mock import patch
from urllib.parse import parse_qs, urlsplit

import pymupdf
from playwright.sync_api import Browser, Error as BrowserError, Playwright, Route, expect, sync_playwright
from werkzeug.serving import make_server

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app import create_app
from Blueprints.main.drive_settings import DrivePickerSettings
from config import Config
from extensions import db
from scripts import configurar_google_drive
from scripts.configurar_google_drive import is_api_key, save_api_key
from security import clear_rate_limit_state

CLIENT_ID = "123456789-exemplo.apps.googleusercontent.com"
API_KEY = f"AIza{'x' * 35}"
ENABLED = DrivePickerSettings(client_id=CLIENT_ID, api_key=API_KEY, app_id="123456789")
DISABLED = DrivePickerSettings(client_id=CLIENT_ID, api_key="", app_id="123456789")
UPLOAD_PAGES = ("/", "/tools/pdf-merge")
GOOGLE_DOC = "application/vnd.google-apps.document"
GOOGLE_FORM = "application/vnd.google-apps.form"
PDF_TYPE = "application/pdf"
DOCX_TYPE = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
IDENTITY_URL = "https://accounts.google.com/gsi/client"
LOADER_URL = "https://apis.google.com/js/api.js"
MEGABYTE = 1024 * 1024
FAKE_IDENTITY_SCRIPT = """
window.fakeAuth = window.fakeAuth || { result: "ok", requests: [] };
window.google = Object.assign(window.google || {}, { accounts: { oauth2: {
    initTokenClient: (config) => ({
        requestAccessToken() {
            fakeAuth.requests.push({ scope: config.scope, hasActivation: navigator.userActivation.isActive });
            setTimeout(() => {
                if (fakeAuth.result === "ok") config.callback({ access_token: "token-de-teste", expires_in: 3600, scope: config.scope });
                if (fakeAuth.result === "access_denied") config.callback({ error: "access_denied" });
                if (fakeAuth.result === "unchecked") config.callback({ access_token: "t", expires_in: 3600, scope: "" });
                if (fakeAuth.result.startsWith("popup")) config.error_callback({ type: fakeAuth.result });
            });
        }
    }),
    hasGrantedAllScopes: (response, scope) => response.scope.includes(scope)
} } });
"""
FAKE_LOADER_SCRIPT = """
window.fakePicker = window.fakePicker || { documents: null, settings: [], staysOpen: false, open: 0 };
window.gapi = { load(name, { callback }) {
    class DocsView {
        constructor() { this.types = ""; }
        setEnableDrives(enabled) { this.drives = enabled; return this; }
        setIncludeFolders() { return this; }
        setSelectFolderEnabled() { return this; }
        setMode() { return this; }
        setMimeTypes(types) { this.types = types; return this; }
    }
    class PickerBuilder {
        constructor() { this.settings = { views: [], features: [] }; }
        addView(view) { this.settings.views.push({ types: view.types, drives: Boolean(view.drives) }); return this; }
        setOAuthToken(value) { this.settings.token = value; return this; }
        setDeveloperKey(value) { this.settings.key = value; return this; }
        setAppId(value) { this.settings.appId = value; return this; }
        setOrigin() { return this; }
        setLocale(value) { this.settings.locale = value; return this; }
        setCallback(value) { this.callback = value; return this; }
        enableFeature(value) { this.settings.features.push(value); return this; }
        setMaxItems(value) { this.settings.maxItems = value; return this; }
        build() {
            fakePicker.settings.push(this.settings);
            return {
                setVisible: (visible) => {
                    fakePicker.open += visible ? 1 : -1;
                    if (!visible || fakePicker.staysOpen) return;

                    setTimeout(() => this.callback(
                        fakePicker.documents ? { action: "picked", docs: fakePicker.documents } : { action: "cancel" }
                    ));
                },
                dispose() {}
            };
        }
    }
    window.google = Object.assign(window.google || {}, { picker: {
        Action: { PICKED: "picked", CANCEL: "cancel", ERROR: "error" },
        DocsView,
        DocsViewMode: { LIST: "list" },
        Feature: { MULTISELECT_ENABLED: "multiselect" },
        PickerBuilder,
        ViewId: { DOCS: "all" }
    } });
    callback();
} };
"""


class DriveSettingsTests(unittest.TestCase):
    def read_settings(self, **environment: str) -> DrivePickerSettings:
        with patch.dict("os.environ", environment, clear=True):
            return DrivePickerSettings.from_env()

    def test_app_id_comes_from_the_login_client(self) -> None:
        settings = self.read_settings(GOOGLE_CLIENT_ID=CLIENT_ID, GOOGLE_PICKER_API_KEY=API_KEY)

        self.assertEqual("123456789", settings.app_id)
        self.assertTrue(settings.enabled)

    def test_app_id_can_be_chosen(self) -> None:
        settings = self.read_settings(
            GOOGLE_CLIENT_ID=CLIENT_ID,
            GOOGLE_PICKER_API_KEY=API_KEY,
            GOOGLE_PICKER_APP_ID="42",
        )

        self.assertEqual("42", settings.app_id)

    def test_stays_off_when_something_is_missing(self) -> None:
        incomplete = (
            {},
            {"GOOGLE_CLIENT_ID": CLIENT_ID},
            {"GOOGLE_PICKER_API_KEY": API_KEY},
            {"GOOGLE_CLIENT_ID": "sem-numero", "GOOGLE_PICKER_API_KEY": API_KEY},
        )

        for environment in incomplete:
            with self.subTest(environment=environment):
                self.assertFalse(self.read_settings(**environment).enabled)


class DriveKeyScriptTests(unittest.TestCase):
    def save(self, content: str) -> str:
        with tempfile.TemporaryDirectory() as folder:
            env_path = Path(folder) / ".env"
            env_path.write_bytes(content.encode("utf-8"))
            env_path.chmod(0o640)
            mode = stat.S_IMODE(env_path.stat().st_mode)
            save_api_key(env_path, API_KEY)

            self.assertEqual(mode, stat.S_IMODE(env_path.stat().st_mode))
            self.assertEqual([env_path], list(Path(folder).iterdir()))

            return env_path.read_bytes().decode("utf-8")

    def test_other_lines_stay_the_same(self) -> None:
        others = "# Ação\nSECRET_KEY=a=b#c\r\n\nMAIL_PASSWORD='x y'\n"

        self.assertEqual(f"{others}GOOGLE_PICKER_API_KEY={API_KEY}\n", self.save(others))

    def test_old_key_is_replaced(self) -> None:
        content = "A=1\nGOOGLE_PICKER_API_KEY=velha\nGOOGLE_PICKER_APP_ID=42\nB=2"

        self.assertEqual(f"A=1\nGOOGLE_PICKER_APP_ID=42\nB=2\nGOOGLE_PICKER_API_KEY={API_KEY}\n", self.save(content))

    def run_script(self, content: str, answer: str) -> tuple[str, int]:
        with tempfile.TemporaryDirectory() as folder:
            env_path = Path(folder) / ".env"
            env_path.write_text(content, encoding="utf-8")

            with (
                patch.object(configurar_google_drive, "ENV_PATH", env_path),
                patch.object(configurar_google_drive.subprocess, "run") as restart,
                patch("builtins.input", return_value=answer),
                patch("builtins.print"),
            ):
                try:
                    configurar_google_drive.main()
                except SystemExit:
                    pass

            return env_path.read_text(encoding="utf-8"), restart.call_count

    def test_service_restarts_only_after_a_valid_key(self) -> None:
        with_client = f"GOOGLE_CLIENT_ID={CLIENT_ID}\n"
        saved = f"{with_client}GOOGLE_PICKER_API_KEY={API_KEY}\n"

        self.assertEqual((saved, 1), self.run_script(with_client, f" {API_KEY} "))
        self.assertEqual((with_client, 0), self.run_script(with_client, "errada"))
        self.assertEqual(("A=1\n", 0), self.run_script("A=1\n", API_KEY))

    def test_only_google_keys_are_accepted(self) -> None:
        self.assertTrue(is_api_key(API_KEY))

        for value in ("", "AIza", f"{API_KEY}x", CLIENT_ID, f"{API_KEY}\nSECRET_KEY=x"):
            with self.subTest(value=value):
                self.assertFalse(is_api_key(value))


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
                self.assertNotIn("google.com/gsi", self.get_policy(path))
                self.assertIn("frame-src 'none'", self.get_policy(path))
                self.assertIn("connect-src 'self';", self.get_policy(path))

        self.assertNotIn("Google Drive", self.get_page("/privacy"))

    def test_with_the_key_only_upload_pages_get_the_button_and_the_origins(self) -> None:
        for path in UPLOAD_PAGES:
            with self.subTest(path=path):
                page = self.get_page(path)
                policy = self.get_policy(path)

                self.assertEqual(1, page.count("data-drive-button"))
                self.assertIn(f'data-api-key="{API_KEY}"', page)
                self.assertNotIn('src="https://apis.google.com', page)
                self.assertIn("frame-src https://docs.google.com;", policy)
                self.assertIn("connect-src 'self' https://www.googleapis.com/drive/v3/files/;", policy)
                self.assertIn("https://accounts.google.com/gsi/client https://apis.google.com;", policy)

        for path in ("/tools", "/planos", "/login"):
            with self.subTest(path=path):
                self.assertIn("frame-src 'none'", self.get_policy(path))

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
        self.page.route(IDENTITY_URL, lambda route: fulfill_script(route, FAKE_IDENTITY_SCRIPT))
        self.page.route(LOADER_URL, lambda route: fulfill_script(route, FAKE_LOADER_SCRIPT))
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

    def answer_drive(self, route: Route) -> None:
        url = urlsplit(route.request.url)
        file_id, _, action = url.path.removeprefix("/drive/v3/files/").partition("/")
        query = parse_qs(url.query)
        file = self.files[file_id]
        is_content = action == "export" or query.get("alt") == ["media"]
        self.requested.append(f"{file_id}:{action or ('media' if is_content else 'details')}")

        self.assertEqual("Bearer token-de-teste", route.request.headers["authorization"])
        self.assertEqual(file.get("resource_key"), route.request.headers.get("x-goog-drive-resource-keys", "/").partition("/")[2] or None)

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
        self.wait_for_google()

    def wait_for_google(self) -> None:
        self.page.evaluate("BoostDriveAccess.load()")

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
        documents = [
            {"id": file_id, "name": self.files[file_id]["name"], "resourceKey": self.files[file_id].get("resource_key", "")}
            for file_id in file_ids
        ]
        self.page.evaluate("(documents) => { fakePicker.documents = documents; }", documents)
        self.button.click()

    def set_auth_result(self, result: str) -> None:
        self.page.evaluate("(result) => { fakeAuth.result = result; }", result)

    def get_picker_settings(self) -> dict[str, object]:
        return self.page.evaluate("fakePicker.settings.at(-1)")

    def expect_files(self, *names: str) -> None:
        expect(self.page.locator(".upload-zone .file-name")).to_have_text(list(names))

    def test_google_is_only_loaded_when_the_person_shows_interest(self) -> None:
        contacted = []
        self.page.on("request", lambda request: contacted.append(request.url) if "google" in urlsplit(request.url).netloc else None)
        self.page.goto(self.base_url)
        self.page.wait_for_load_state("networkidle")

        self.assertEqual([], contacted)

        self.button.focus()
        expect(self.page.locator(f'script[src="{IDENTITY_URL}"]')).to_have_count(1)

    def test_several_files_reach_the_tool_and_are_converted(self) -> None:
        self.add_file("a", "contrato.pdf", resource_key="chave")
        self.add_file("b", "contrato.pdf")
        self.add_file("c", "Procuração", content=create_pdf())
        self.open("/tools/pdf-merge")
        self.choose("a", "b", "c")

        self.expect_files("contrato.pdf", "contrato (2).pdf", "Procuração.pdf")

        settings = self.get_picker_settings()
        request = self.page.evaluate("fakeAuth.requests[0]")

        self.assertEqual({"scope": "https://www.googleapis.com/auth/drive.file", "hasActivation": True}, request)
        self.assertEqual("123456789", settings["appId"])
        self.assertEqual("pt-BR", settings["locale"])
        self.assertEqual(32, settings["maxItems"])
        self.assertEqual([False, True], [view["drives"] for view in settings["views"]])
        self.assertIn(PDF_TYPE, settings["views"][0]["types"])
        self.assertNotIn("image/png", settings["views"][0]["types"])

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
                self.assertIn(GOOGLE_DOC, self.get_picker_settings()["views"][0]["types"])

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
            "não encontrou “a.pdf”": {"details_status": 404, "reason": "notFound"},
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
        messages = {
            "access_denied": "Você não liberou o acesso",
            "unchecked": "Você não liberou o acesso",
            "popup_closed": "foi fechada antes de liberar",
            "popup_failed_to_open": "bloqueou a janela do Google",
        }

        for result, message in messages.items():
            with self.subTest(result=result):
                self.set_auth_result(result)
                self.button.click()

                expect(self.note).to_contain_text(message)

    def test_closing_the_picker_changes_nothing(self) -> None:
        self.open("/tools/pdf-protect")
        default_note = self.note.inner_text()
        self.button.click()
        self.page.wait_for_timeout(300)

        expect(self.note).to_have_text(default_note)
        expect(self.button).to_be_focused()
        self.assertEqual([], self.requested)

    def test_google_panel_leaves_the_screen_after_the_choice(self) -> None:
        self.add_file("a", "contrato.pdf")
        self.open("/tools/pdf-protect")
        self.choose("a")

        self.expect_files("contrato.pdf")
        self.assertEqual(0, self.page.evaluate("fakePicker.open"))
        expect(self.page.locator(".drive-close")).to_have_count(0)

    def test_google_panel_can_be_closed_without_choosing(self) -> None:
        self.open("/tools/pdf-protect")
        self.page.evaluate("fakePicker.staysOpen = true")
        self.button.click()
        close_button = self.page.get_by_role("button", name="Fechar o Google Drive")
        expect(close_button).to_be_visible()
        self.assertEqual(1, self.page.evaluate("fakePicker.open"))

        close_button.click()

        self.assertEqual(0, self.page.evaluate("fakePicker.open"))
        expect(self.page.locator(".drive-close")).to_have_count(0)
        expect(self.button).to_be_focused()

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
        self.assertEqual(2, self.page.evaluate("fakeAuth.requests.length"))

    def test_download_can_be_cancelled(self) -> None:
        self.add_file("a", "a.pdf", hangs=True)
        self.open("/tools/pdf-protect")
        self.choose("a")

        expect(self.button).to_have_accessible_name("Cancelar o download do Google Drive")
        expect(self.note).to_contain_text("Baixando do Google Drive")
        self.button.click()

        expect(self.note).to_contain_text("foi cancelado")
        expect(self.button).to_have_accessible_name("Escolher arquivos do Google Drive")

    def test_google_unavailable_is_explained_and_can_be_retried(self) -> None:
        self.add_file("a", "a.pdf")

        def refuse(route: Route) -> None:
            route.abort()

        self.page.route(LOADER_URL, refuse)
        self.page.goto(f"{self.base_url}/tools/pdf-protect")
        self.button.click()

        expect(self.note).to_contain_text("Não foi possível abrir o Google Drive agora")

        self.page.unroute(LOADER_URL, refuse)
        self.wait_for_google()
        self.choose("a")

        self.expect_files("a.pdf")

    def test_blocked_popup_after_a_slow_load_asks_for_another_click(self) -> None:
        self.page.add_init_script("window.fakeAuth = { result: 'popup_failed_to_open', requests: [] };")
        self.page.goto(f"{self.base_url}/tools/pdf-protect")
        self.button.evaluate("(button) => button.click()")

        expect(self.note).to_contain_text("Clique de novo em Google Drive")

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
        self.page.evaluate("fakePicker.documents = [{ id: 'a', name: 'contrato.pdf' }]")
        self.button.press("Enter")

        expect(self.page.locator("[data-hero-selected-file]")).to_contain_text("contrato.pdf")


def launch_available_browser(playwright: Playwright) -> Browser | None:
    for options in ({"args": ["--no-sandbox"]}, {"channel": "msedge"}):
        try:
            return playwright.chromium.launch(**options)
        except BrowserError:
            continue

    return None


def fulfill_script(route: Route, body: str) -> None:
    route.fulfill(status=200, body=body, content_type="application/javascript")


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
