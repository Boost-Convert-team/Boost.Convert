import json
import re
import sys
import unittest
import uuid
from html import unescape
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app import create_app
from Blueprints.converter_routes.registry import SIMPLE_CONVERTER_ROUTES
from Blueprints.main.home import related_tools_for_job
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

    def create_job(self, status: str, filename: str, has_output: bool = False) -> str:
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
                    tool_name="json_to_csv",
                    status=status,
                    original_filename=f"{filename}.json",
                    output_filename=f"{filename}.csv",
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


if __name__ == "__main__":
    unittest.main()
