import re
import sys
import unittest
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app import create_app
from assets import bundle_stylesheet
from config import Config
from extensions import db
from models import Usuario
from security import clear_rate_limit_state

STYLES_ROOT = BACKEND_ROOT.parent / "frontend" / "static" / "css"


class StylesheetBundleTests(unittest.TestCase):
    def test_bundle_inlines_every_import_once(self) -> None:
        bundle = bundle_stylesheet(STYLES_ROOT / "app.css")

        self.assertNotIn("@import", bundle)
        self.assertIn(".file-preview-list", bundle)
        self.assertIn(".pricing-notice", bundle)

    def test_bundle_is_served_as_one_cached_stylesheet(self) -> None:
        Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        Config.SQLALCHEMY_ENGINE_OPTIONS = {}
        client = create_app().test_client()

        response = client.get("/assets/app.css")
        home = client.get("/").get_data(as_text=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.mimetype, "text/css")
        self.assertIn("max-age=31536000", response.headers["Cache-Control"])
        self.assertIn('href="/assets/app.css?v=', home)

    def test_every_font_in_the_bundle_is_served_by_the_site(self) -> None:
        Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        Config.SQLALCHEMY_ENGINE_OPTIONS = {}
        client = create_app().test_client()
        bundle = bundle_stylesheet(STYLES_ROOT / "app.css")
        font_urls = set(re.findall(r'url\("(/static/fonts/[^"]+)"\)', bundle))

        self.assertTrue(font_urls)

        for font_url in font_urls:
            with self.subTest(font_url=font_url):
                self.assertEqual(200, client.get(font_url).status_code)

    def test_weak_device_detection_loads_before_the_stylesheet(self) -> None:
        Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        Config.SQLALCHEMY_ENGINE_OPTIONS = {}
        client = create_app().test_client()

        for path in ("/", "/tools", "/login"):
            with self.subTest(path=path):
                page = client.get(path).get_data(as_text=True)
                script_position = page.find("/static/js/motion_mode.js?v=")

                self.assertGreater(script_position, 0)
                self.assertLess(script_position, page.index("/assets/app.css?v="))

        self.assertIn("html.motion-lite", bundle_stylesheet(STYLES_ROOT / "app.css"))

    def test_pages_do_not_load_google_fonts(self) -> None:
        Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        Config.SQLALCHEMY_ENGINE_OPTIONS = {}
        response = create_app().test_client().get("/")

        self.assertNotIn("fonts.googleapis.com", response.get_data(as_text=True))
        self.assertNotIn("fonts.gstatic.com", response.headers["Content-Security-Policy"])


class UploadLimitTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_rate_limit_state()
        Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        Config.SQLALCHEMY_ENGINE_OPTIONS = {}
        self.app = create_app()
        self.app.config.update(TESTING=True)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def test_tool_page_tells_the_browser_the_free_limits(self) -> None:
        html = self.client.get("/tools/pdf-merge").get_data(as_text=True)

        self.assertIn('data-plan="free"', html)
        self.assertIn('data-max-files="32"', html)
        self.assertIn(f'data-max-bytes="{50 * 1024 * 1024}"', html)

    def test_pro_user_gets_the_pro_limits(self) -> None:
        user = Usuario(email="pro@example.com", plano="pro")
        db.session.add(user)
        db.session.commit()

        with self.client.session_transaction() as session:
            session["_user_id"] = str(user.id)
            session["_fresh"] = True

        html = self.client.get("/tools/pdf-merge").get_data(as_text=True)

        self.assertIn('data-plan="pro"', html)
        self.assertIn('data-max-files="650"', html)


if __name__ == "__main__":
    unittest.main()
