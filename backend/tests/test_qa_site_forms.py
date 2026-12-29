import json
import re
import sys
import tempfile
import threading
import unittest
import uuid
from base64 import b64encode
from html import unescape
from pathlib import Path

import pymupdf
from playwright.sync_api import Page, sync_playwright
from werkzeug.serving import make_server

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from browser_launcher import launch_available_browser

from app import create_app
from Blueprints.converter_routes.registry import SIMPLE_CONVERTER_ROUTES
from Blueprints.main.home import find_tool_card_for_job, related_tools_for_job
from Blueprints.main.tools_registry import TOOLS
from config import Config
from extensions import db
from models import ConversionJob
from security import clear_rate_limit_state

UPLOAD_HEADERS = {"X-Boost-Upload": "1"}
VISITOR_ID = "visitante-qa"
ZIP_ROUTE = "/convert/files-to-zip"
IMAGES_ROUTE = "/convert/images-to-pdf"
ZIP_ONLY_FORMATS = {".htm", ".aac", ".flac", ".ogg", ".wma"}
FIRST_TOOL_BY_SEARCH = {
    "tirar página": "Remover páginas do PDF",
    "tirar folhas do pdf": "Remover páginas do PDF",
    "excluir folha": "Remover páginas do PDF",
    "separar páginas": "Extrair páginas do PDF",
    "colocar número": "Numerar páginas do PDF",
    "tarja preta": "Esconder dados do PDF (tarja preta)",
    "tarjar": "Esconder dados do PDF (tarja preta)",
    "faixa preta": "Esconder dados do PDF (tarja preta)",
    "riscar nome": "Esconder dados do PDF (tarja preta)",
    "esconder texto": "Esconder dados do PDF (tarja preta)",
    "apagar texto": "Esconder dados do PDF (tarja preta)",
    "tirar cpf": "Esconder dados do PDF (tarja preta)",
    "remover dados": "Esconder dados do PDF (tarja preta)",
    "segredo de justiça": "Esconder dados do PDF (tarja preta)",
    "assinatura": "Assinar PDF",
    "pdf/a": "Converter PDF para PDF/A",
    "diminuir pdf": "Comprimir PDF",
    "pdf muito grande": "Comprimir PDF",
}
RESTORE_FILES_BEFORE_THE_PAGE_STARTS = """
document.addEventListener("DOMContentLoaded", () => {
    const bytes = Uint8Array.from(atob("%s"), (character) => character.charCodeAt(0));
    const transfer = new DataTransfer();
    transfer.items.add(new File([bytes], "a.pdf"));
    document.querySelector("#files").files = transfer.files;
    document.querySelector("#pages_to_delete").value = "2";
}, true);
"""
COUNT_WAITING_FILES = """
() => new Promise((resolve) => {
    const opening = indexedDB.open("boost-file-handoff", 1);
    opening.onsuccess = () => {
        const counting = opening.result.transaction("chunks").objectStore("chunks").count();
        counting.onsuccess = () => resolve(counting.result);
    };
})
"""


class SiteTestCase(unittest.TestCase):
    def setUp(self) -> None:
        clear_rate_limit_state()
        Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        Config.SQLALCHEMY_ENGINE_OPTIONS = {}
        self.app = create_app()
        self.app.config.update(TESTING=True)

        with self.app.app_context():
            db.create_all()

        self.client = self.app.test_client()

    def tearDown(self) -> None:
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def get_page(self, path: str) -> str:
        return self.client.get(path).get_data(as_text=True)

    def create_job(
        self,
        status: str,
        filename: str,
        has_output: bool = False,
        tool_name: str = "json_to_csv",
        extensions: tuple[str, str] = ("json", "csv"),
    ) -> str:
        job_id = str(uuid.uuid4())
        output_path = Path(self.app.instance_path) / "conversions" / job_id / "output.csv"

        if has_output:
            output_path.parent.mkdir(parents=True)
            output_path.write_text("a", encoding="utf-8")
            self.addCleanup(output_path.parent.rmdir)
            self.addCleanup(output_path.unlink)

        with self.app.app_context():
            db.session.add(
                ConversionJob(
                    id=job_id,
                    session_id=VISITOR_ID,
                    tool_name=tool_name,
                    status=status,
                    original_filename=f"{filename}.{extensions[0]}",
                    output_filename=f"{filename}.{extensions[1]}",
                    input_path=str(output_path),
                    output_path=str(output_path),
                )
            )
            db.session.commit()

        return job_id

    def enter_as_visitor(self) -> None:
        with self.client.session_transaction() as session:
            session["anon_id"] = VISITOR_ID


class ToolFormTests(SiteTestCase):
    def test_accept_matches_the_formats_the_backend_takes(self) -> None:
        accepted_by_route = {route.url_rule: route.allowed_extensions for route in SIMPLE_CONVERTER_ROUTES}

        for category_tools in TOOLS.values():
            for tool in category_tools:
                expected = accepted_by_route.get(tool["route"])

                if expected is None:
                    continue

                with self.subTest(route=tool["route"]):
                    self.assertEqual({f".{item}" for item in expected}, set(tool["accept"].split(",")))

    def test_zip_offers_every_format_it_takes(self) -> None:
        page = self.get_page("/tools/files-to-zip")
        accept = re.search(r'accept="([^"]+)"', page).group(1)

        self.assertTrue(ZIP_ONLY_FORMATS <= set(accept.split(",")))

    def test_only_tools_that_keep_the_format_require_a_single_one(self) -> None:
        keeps_format = {route.url_rule for route in SIMPLE_CONVERTER_ROUTES if route.output_extension is None}
        marked = {
            tool["route"]
            for category_tools in TOOLS.values()
            for tool in category_tools
            if tool.get("same_format")
        }

        self.assertEqual(keeps_format, marked)
        self.assertIn("data-same-format", self.get_page("/tools/image-compress"))
        self.assertNotIn("data-same-format", self.get_page("/tools/images-to-pdf"))

    def test_password_and_text_are_required_before_sending(self) -> None:
        required_fields = {
            "pdf-protect": "pdf_password",
            "pdf-unlock": "pdf_password",
            "pdf-edit": "edit_text",
            "pdf-watermark": "watermark_text",
        }

        for slug, name in required_fields.items():
            with self.subTest(slug=slug):
                field = re.search(rf'<input id="{name}"[^>]*>', self.get_page(f"/tools/{slug}")).group(0)

                self.assertIn(" required", field)

        split_field = re.search(r'<input id="page_ranges"[^>]*>', self.get_page("/tools/pdf-split")).group(0)

        self.assertNotIn(" required", split_field)

    def test_merge_tells_the_minimum_and_the_total_size(self) -> None:
        page = self.get_page("/tools/pdf-merge")

        self.assertIn('data-min-files="2"', page)
        self.assertIn("data-total-size-limit", page)
        self.assertIn("50 MB no total", page)

    def test_resize_shows_only_the_fields_of_the_chosen_mode(self) -> None:
        page = self.get_page("/tools/image-resize")

        self.assertIn('data-visible-when="resize_mode=percent"', page)
        self.assertEqual(2, page.count('data-visible-when="resize_mode=dimensions"'))

    def test_dashboard_upload_knows_the_limits_before_sending(self) -> None:
        tools = self.client.get("/api/conversion-options?extension=jpg").get_json()["tools"]
        limits = {tool["route"]: tool["limits"] for tool in tools}

        self.assertEqual(2, limits["/convert/jpg-to-png"]["maxFiles"])
        self.assertEqual(25, limits[IMAGES_ROUTE]["maxFiles"])
        self.assertTrue(limits[IMAGES_ROUTE]["isTotal"])
        self.assertFalse(limits[ZIP_ROUTE]["isTotal"])

    def test_tools_page_has_no_escaped_entities(self) -> None:
        page = self.get_page("/tools")

        self.assertNotRegex(page, r"&amp;[a-z]+;")
        self.assertIn("conteúdo de PDFs", page)


class ConversionStatusTests(SiteTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.enter_as_visitor()

    def test_failure_also_points_to_the_chosen_options(self) -> None:
        job_id = self.create_job("failed", "a")

        self.assertIn("Confira as opções escolhidas", self.get_page(f"/conversions/{job_id}"))

    def test_waiting_title_makes_sense_when_the_format_stays_the_same(self) -> None:
        titles = {
            "pdf_remove_pages": "Processando seu arquivo PDF...",
            "pdf_to_pdfa": "Convertendo PDF para PDF/A...",
        }

        for tool_name, title in titles.items():
            with self.subTest(tool=tool_name):
                job_id = self.create_job("queued", "a", tool_name=tool_name, extensions=("pdf", "pdf"))
                self.assertIn(title, self.get_page(f"/conversions/{job_id}"))

    def test_upload_request_leaves_the_plan_notice_for_the_real_visit(self) -> None:
        with self.client.session_transaction() as session:
            session["_flashes"] = [("plan_limit", "Limite atingido")]

        self.assertEqual(204, self.client.get("/planos", headers=UPLOAD_HEADERS).status_code)
        self.assertIn("Limite atingido", self.get_page("/planos"))

    def test_upload_request_does_not_render_the_status_page(self) -> None:
        job_id = self.create_job("queued", "a")

        for path in (f"/conversions/{job_id}", f"/conversions/batch/{job_id}"):
            with self.subTest(path=path):
                self.assertEqual(204, self.client.get(path, headers=UPLOAD_HEADERS).status_code)
                self.assertEqual(200, self.client.get(path).status_code)

    def test_status_urls_are_valid_json(self) -> None:
        job_ids = [self.create_job("queued", "a"), self.create_job("queued", "b")]
        page = self.get_page(f"/conversions/batch/{','.join(job_ids)}")
        urls = json.loads(unescape(re.search(r"data-status-urls='([^']+)'", page).group(1)))

        self.assertEqual([f"/conversions/{job_id}/status" for job_id in job_ids], urls)

    def test_partial_batch_still_offers_the_files_that_worked(self) -> None:
        done_id = self.create_job("done", "certo", has_output=True)
        failed_id = self.create_job("failed", "errado")
        page = self.get_page(f"/conversions/batch/{done_id},{failed_id}")

        self.assertIn(f"/conversions/{done_id}/download", page)
        self.assertNotIn(f"/conversions/{failed_id}/download", page)
        self.assertIn("errado.json", page)
        self.assertIn("Parte dos arquivos ficou pronta", page)

    def test_batch_already_downloaded_is_not_shown_as_a_failure(self) -> None:
        job_ids = [self.create_job("done", "a"), self.create_job("done", "b")]
        page = self.get_page(f"/conversions/batch/{','.join(job_ids)}")

        self.assertIn("Esse download expirou", page)
        self.assertNotIn("puderam ser processados", page)

    def test_every_tool_has_next_steps(self) -> None:
        with self.app.test_request_context("/"):
            for route in SIMPLE_CONVERTER_ROUTES:
                with self.subTest(tool=route.tool_name):
                    self.assertTrue(related_tools_for_job(ConversionJob(tool_name=route.tool_name)))

    def test_every_tool_can_be_used_again(self) -> None:
        special_tools = ("files_to_zip", "images_to_pdf", "pdf_merge")

        with self.app.test_request_context("/"):
            for tool_name in (*special_tools, *(route.tool_name for route in SIMPLE_CONVERTER_ROUTES)):
                with self.subTest(tool=tool_name):
                    card = find_tool_card_for_job(ConversionJob(tool_name=tool_name))

                    self.assertEqual(200, self.app.test_client().get(card["page_route"]).status_code)

    def test_result_pages_lead_back_to_the_same_tool(self) -> None:
        finished = [self.create_job("done", "a", has_output=True), self.create_job("done", "b", has_output=True)]
        expired = self.create_job("done", "c")
        failed = self.create_job("failed", "errado")

        for path in (finished[0], expired, failed, f"batch/{','.join(finished)}", f"batch/{finished[0]},{failed}"):
            with self.subTest(path=path):
                page = self.get_page(f"/conversions/{path}")

                self.assertIn('href="/tools/json-to-csv">Usar esta ferramenta de novo', page)
                self.assertIn("Escolher outra ferramenta", page)


class ToolBrowserTests(SiteTestCase):
    def setUp(self) -> None:
        super().setUp()
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.base_url = self.start_server()
        self.page = self.open_browser()

    def start_server(self) -> str:
        server = make_server("127.0.0.1", 0, self.app, threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        return f"http://127.0.0.1:{server.server_port}"

    def open_browser(self) -> Page:
        playwright = sync_playwright().start()
        self.addCleanup(playwright.stop)
        browser = launch_available_browser(playwright)

        if browser is None:
            self.skipTest("Nenhum Chromium disponível")

        self.addCleanup(browser.close)
        page = browser.new_page(locale="pt-BR")
        page.set_default_timeout(15000)

        return page

    def create_pdf(self, name: str, pages: int = 3) -> Path:
        path = self.folder / name

        with pymupdf.open() as document:
            for number in range(pages):
                document.new_page().insert_text((72, 72), str(number + 1))

            document.save(path)

        return path

    def open_tool(self, slug: str) -> None:
        self.page.goto(f"{self.base_url}/tools/{slug}")

    def get_focused_label(self) -> str:
        return self.page.evaluate("document.activeElement.getAttribute('aria-label')")

    def test_everyday_words_find_the_right_tool(self) -> None:
        self.open_tool("pdf-merge")
        search = self.page.get_by_placeholder("Buscar ferramenta").first

        for query, expected in FIRST_TOOL_BY_SEARCH.items():
            with self.subTest(query=query):
                search.fill(query)

                self.assertEqual(expected, self.page.locator(".tool-search-result strong").first.text_content())

    def test_pages_come_back_with_the_files_the_browser_restores(self) -> None:
        content = b64encode(self.create_pdf("a.pdf").read_bytes()).decode()
        self.page.add_init_script(RESTORE_FILES_BEFORE_THE_PAGE_STARTS % content)
        self.open_tool("pdf-remove-pages")
        self.page.locator(".page-card").nth(2).wait_for()

        self.assertEqual("2", self.page.locator(".page-card.is-selected").inner_text().strip())

    def test_files_that_disappear_do_not_block_the_next_preview(self) -> None:
        self.open_tool("pdf-merge")
        lost_files = [self.create_pdf("a.pdf"), self.create_pdf("b.pdf")]
        good_file = self.create_pdf("c.pdf")
        self.page.route("**/pdf.min.js", lambda route: (delete_files(lost_files), route.continue_()))
        self.page.set_input_files("#files", lost_files)
        self.page.wait_for_function("() => !document.querySelector('.is-reading')")
        self.page.set_input_files("#files", good_file)

        self.page.locator(".file-thumbnail canvas").wait_for()

    def test_keyboard_keeps_the_place_after_moving_and_removing_files(self) -> None:
        self.open_tool("pdf-merge")
        self.page.set_input_files("#files", [self.create_pdf(name) for name in ("a.pdf", "b.pdf", "c.pdf")])
        self.page.get_by_label("Mover a.pdf para frente").press("Enter")

        self.assertEqual("Mover a.pdf para frente", self.get_focused_label())

        self.page.get_by_label("Remover c.pdf").press("Enter")

        self.assertEqual("Remover a.pdf", self.get_focused_label())

    def choose_on_home(self, files: list[Path], route: str) -> None:
        self.page.goto(self.base_url)
        self.page.set_input_files("#hero-upload-file", files)
        self.page.locator(f'.hero-upload-output-option[data-route="{route}"]').click()
        self.page.wait_for_url("**/tools/*")

    def get_tool_file_names(self) -> list[str]:
        self.page.locator(".upload-zone.has-files").wait_for()

        return self.page.locator(".upload-zone .file-name").all_text_contents()

    def test_files_chosen_on_home_follow_to_every_tool_with_options(self) -> None:
        photo = self.folder / "foto.png"
        photo.write_bytes(pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 8, 8), False).tobytes("png"))

        for file in (self.create_pdf("contrato.pdf"), photo):
            extension = file.suffix.lstrip(".")
            tools = self.client.get(f"/api/conversion-options?extension={extension}").get_json()["tools"]
            routes = [tool["route"] for tool in tools if not tool["submit_directly"]]
            self.assertTrue(routes)

            for route in routes:
                with self.subTest(route=route):
                    self.choose_on_home([file], route)

                    self.assertEqual([file.name], self.get_tool_file_names())
                    self.assertTrue(self.page.locator(".converter-button").is_enabled())

    def test_every_file_chosen_on_home_is_sent_with_the_password(self) -> None:
        files = [self.create_pdf("a.pdf"), self.create_pdf("b.pdf")]
        self.choose_on_home(files, "/convert/pdf-protect")

        self.assertEqual(["a.pdf", "b.pdf"], self.get_tool_file_names())

        self.page.fill("#pdf_password", "segredo123")
        self.page.locator(".converter-button").click()
        self.page.wait_for_url("**/conversions/**")

    def test_file_from_home_is_not_kept_for_the_next_visit(self) -> None:
        self.choose_on_home([self.create_pdf("a.pdf")], "/convert/pdf-protect")
        self.get_tool_file_names()

        self.assertEqual(0, self.page.evaluate(COUNT_WAITING_FILES))

        self.page.goto(f"{self.base_url}/tools/pdf-protect")
        self.page.wait_for_load_state("networkidle")

        self.assertEqual(0, self.page.locator(".upload-zone .file-name").count())

    def test_tool_still_opens_when_the_browser_blocks_storage(self) -> None:
        self.page.add_init_script("IDBFactory.prototype.open = () => { throw new Error('bloqueado'); };")
        self.choose_on_home([self.create_pdf("a.pdf")], "/convert/pdf-protect")

        self.assertTrue(self.page.locator(".converter-button").is_disabled())


def delete_files(paths: list[Path]) -> None:
    for path in paths:
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    unittest.main()
