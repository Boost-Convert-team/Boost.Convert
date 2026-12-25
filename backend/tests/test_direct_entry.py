import sys
import unittest
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app import create_app
from Blueprints.auth.authentication import create_local_user
from config import Config
from extensions import db
from security import clear_rate_limit_state

EMAIL = "ana@example.com"
PASSWORD = "senha-da-ana"
WIFI = {"REMOTE_ADDR": "192.0.2.10"}
MOBILE_NETWORK = {"REMOTE_ADDR": "198.51.100.77"}


class DirectEntryTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_rate_limit_state()
        Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        Config.SQLALCHEMY_ENGINE_OPTIONS = {}
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            CSRF_ENABLED=False,
            SESSION_COOKIE_SECURE=False,
        )

        with self.app.app_context():
            db.create_all()
            create_local_user(EMAIL, PASSWORD)

        self.client = self.app.test_client()

    def tearDown(self) -> None:
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def sign_in(self):
        return self.client.post(
            "/login",
            data={"nomeForm": EMAIL, "senhaForm": PASSWORD},
            environ_overrides=WIFI,
        )

    def cookie_lifetime(self, response) -> timedelta:
        cookie = next(value for value in response.headers.getlist("Set-Cookie") if value.startswith("session="))
        expires = cookie.split("Expires=")[1].split(";")[0]

        return parsedate_to_datetime(expires) - datetime.now(timezone.utc)

    def test_signed_in_user_opens_the_site_at_the_dashboard(self) -> None:
        self.sign_in()

        for path in ("/", "/login", "/registrar", "/cadastro"):
            with self.subTest(path=path):
                response = self.client.get(path, environ_overrides=WIFI)

                self.assertEqual(302, response.status_code)
                self.assertEqual("/dashboard", response.location)

    def test_visitor_still_sees_home_and_auth_pages(self) -> None:
        for path in ("/", "/login", "/registrar"):
            with self.subTest(path=path):
                self.assertEqual(200, self.client.get(path).status_code)

    def test_changing_network_does_not_sign_out(self) -> None:
        self.sign_in()

        response = self.client.get("/", environ_overrides=MOBILE_NETWORK)

        self.assertEqual("/dashboard", response.location)
        self.assertIn(EMAIL, self.client.get("/conta", environ_overrides=MOBILE_NETWORK).get_data(as_text=True))

    def test_each_visit_renews_the_sixty_day_session(self) -> None:
        self.sign_in()

        lifetime = self.cookie_lifetime(self.client.get("/conta", environ_overrides=WIFI))

        self.assertAlmostEqual(60, lifetime / timedelta(days=1), delta=0.1)

    def test_visitor_session_stays_short(self) -> None:
        lifetime = self.cookie_lifetime(self.client.get("/"))

        self.assertAlmostEqual(2, lifetime / timedelta(hours=1), delta=0.1)

    def test_sign_out_returns_to_the_home_page(self) -> None:
        self.sign_in()

        response = self.client.get("/logout", follow_redirects=True)

        self.assertEqual("/", response.request.path)
        self.assertEqual(200, self.client.get("/").status_code)

    def test_dashboard_has_the_file_upload(self) -> None:
        self.sign_in()

        dashboard = self.client.get("/conta", environ_overrides=WIFI).get_data(as_text=True)

        self.assertIn('id="upload"', dashboard)
        self.assertEqual(1, dashboard.count("data-hero-upload-form"))


if __name__ == "__main__":
    unittest.main()
