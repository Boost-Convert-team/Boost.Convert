import sys
import unittest
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app import create_app
from config import Config
from extensions import db
from models import Usuario
from security import clear_rate_limit_state


NEW_TOOL_ROUTES = {
    "pdf": {"/convert/pdf-organize", "/convert/pdf-remove-pages", "/convert/pdf-extract-pages", "/convert/pdf-split-size", "/convert/pdf-compress-target", "/convert/pdf-number-pages", "/convert/pdf-redact", "/convert/pdf-to-pdfa", "/convert/pdf-sign", "/convert/pdf-watermark", "/convert/pdf-ocr", "/convert/pdf-ocr-docx", "/convert/pdf-ocr-txt"},
    "png": {"/convert/image-compress", "/convert/image-resize"},
}


class SmartDropApiTests(unittest.TestCase):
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

    def get_tools(self, extension: str) -> dict[str, dict]:
        data = self.client.get(f"/api/conversion-options?extension={extension}").get_json()

        return {tool["route"]: tool for tool in data["tools"]}

    def login_as_pro(self) -> None:
        with self.app.app_context():
            user = Usuario(email="pro@example.com", plano="pro")
            db.session.add(user)
            db.session.commit()
            user_id = user.id

        with self.client.session_transaction() as session:
            session["_user_id"] = str(user_id)
            session["_fresh"] = True

    def test_new_tools_are_offered_for_their_extensions(self) -> None:
        for extension, routes in NEW_TOOL_ROUTES.items():
            with self.subTest(extension=extension):
                self.assertTrue(routes <= set(self.get_tools(extension)))

    def test_most_used_tools_come_first(self) -> None:
        pdf_routes = list(self.get_tools("pdf"))
        jpg_routes = list(self.get_tools("jpg"))

        self.assertEqual("/convert/pdf-to-docx", pdf_routes[0])
        self.assertEqual("/convert/images-to-pdf", jpg_routes[0])

    def test_tools_with_required_choices_open_their_page(self) -> None:
        pdf_tools = self.get_tools("pdf")

        for route in ("/convert/pdf-watermark", "/convert/pdf-organize", "/convert/pdf-remove-pages", "/convert/pdf-sign", "/convert/pdf-extract-pages", "/convert/pdf-protect", "/convert/pdf-edit"):
            with self.subTest(route=route):
                self.assertFalse(pdf_tools[route]["submit_directly"])

        self.assertTrue(pdf_tools["/convert/pdf-to-docx"]["submit_directly"])
        self.assertFalse(self.get_tools("png")["/convert/image-resize"]["submit_directly"])

    def test_pro_tools_are_marked_and_only_pro_submits_them(self) -> None:
        free_ocr = self.get_tools("pdf")["/convert/pdf-ocr"]

        self.assertTrue(free_ocr["pro_only"])
        self.assertFalse(free_ocr["submit_directly"])

        self.login_as_pro()

        self.assertTrue(self.get_tools("pdf")["/convert/pdf-ocr"]["submit_directly"])

    def test_ocr_outputs_are_not_confused_with_plain_conversions(self) -> None:
        pdf_tools = self.get_tools("pdf")

        self.assertEqual("DOCX", pdf_tools["/convert/pdf-to-docx"]["output"])
        self.assertEqual("DOCX (OCR)", pdf_tools["/convert/pdf-ocr-docx"]["output"])
        self.assertEqual("PDF/A", pdf_tools["/convert/pdf-to-pdfa"]["output"])

    def test_unknown_extension_returns_no_tools_and_the_tools_page(self) -> None:
        data = self.client.get("/api/conversion-options?extension=xyz").get_json()

        self.assertEqual([], data["tools"])
        self.assertEqual("/tools", data["tools_url"])


if __name__ == "__main__":
    unittest.main()
