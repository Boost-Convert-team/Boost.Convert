import io
import unittest
from unittest.mock import patch

from qa_seguranca_app import QaApp, with_csrf

import security
from extensions import db, oauth
from models import Usuario
from Blueprints.auth.authentication import create_local_user
from Blueprints.billing.routes import notified_payment_id
from security import RATE_LIMIT_HITS, clear_rate_limit_state

EMAIL = "ana@example.com"
PASSWORD = "senha-da-ana"


class AccessTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.qa = QaApp()
        self.client = self.qa.visitor()

    def tearDown(self) -> None:
        clear_rate_limit_state()
        self.qa.close()

    def create_user(self) -> int:
        with self.qa.app.app_context():
            return create_local_user(EMAIL, PASSWORD).id

    def login(self, client, email: str = EMAIL, password: str = PASSWORD):
        return client.post("/login", data=with_csrf({"nomeForm": email, "senhaForm": password}))

    def is_signed_in(self, client) -> bool:
        return EMAIL in client.get("/dashboard").get_data(as_text=True)


class RateLimitTests(AccessTestCase):
    def test_expired_addresses_leave_the_memory(self) -> None:
        for index in range(20):
            RATE_LIMIT_HITS[f"10.0.0.{index}:auth.login"] = [-1000.0]

        with patch.object(security, "RATE_LIMIT_PURGE_SIZE", 10):
            self.login(self.client)

        self.assertFalse(any(key.startswith("10.0.0.") for key in RATE_LIMIT_HITS))

    def test_office_behind_one_address_can_sign_in(self) -> None:
        statuses = [
            self.login(self.client, f"pessoa{index}@example.com").status_code
            for index in range(10)
        ]

        self.assertNotIn(429, statuses)

    def test_switching_tools_does_not_reset_the_conversion_limit(self) -> None:
        with patch.object(security, "CONVERSION_RATE_LIMIT", security.RateLimitRule(2, 60)):
            statuses = [
                self.client.post(f"/convert/{tool}", data=with_csrf()).status_code
                for tool in ("pdf-to-txt", "pdf-to-docx", "pdf-rotate")
            ]

        self.assertEqual(429, statuses[-1])


class RequestSizeTests(AccessTestCase):
    def test_large_body_is_refused_outside_the_converters(self) -> None:
        response = self.client.post(
            "/login",
            data=with_csrf({"arquivo": (io.BytesIO(b"x" * (2 * 1024 * 1024)), "a.bin")}),
            content_type="multipart/form-data",
        )

        self.assertEqual(413, response.status_code)

    def test_visitor_cannot_send_the_pro_size(self) -> None:
        with self.qa.app.test_request_context("/convert/mp4-to-mkv", method="POST"):
            security.limit_request_size()
            self.assertEqual(510 * 1024 * 1024, security.request.max_content_length)


class SessionTests(AccessTestCase):
    def test_password_change_ends_the_other_sessions(self) -> None:
        user_id = self.create_user()
        self.login(self.client)
        self.assertTrue(self.is_signed_in(self.client))

        with self.qa.app.app_context():
            db.session.get(Usuario, user_id).senha = "outra"
            db.session.commit()

        self.assertFalse(self.is_signed_in(self.client))

    def test_session_from_before_this_version_still_works(self) -> None:
        client = self.qa.visitor(user_id=self.create_user())

        self.assertTrue(self.is_signed_in(client))
        self.assertTrue(self.is_signed_in(client))


class GoogleTests(AccessTestCase):
    def google_login(self, client) -> None:
        profile = {"sub": "google-ana", "email": EMAIL, "email_verified": True}

        with patch.object(oauth.google, "authorize_access_token", return_value={"userinfo": profile}):
            self.assertEqual(302, client.get("/login/google/callback").status_code)

    def test_who_registered_the_email_first_loses_access_to_the_real_owner(self) -> None:
        intruder = self.client
        self.create_user()
        self.login(intruder)
        owner = self.qa.visitor("dona")

        self.google_login(owner)

        self.assertTrue(self.is_signed_in(owner))
        self.assertFalse(self.is_signed_in(intruder))
        self.assertIn("/login", self.login(self.qa.visitor("outro")).location)

    def test_password_created_after_google_is_kept(self) -> None:
        user_id = self.create_user()

        with self.qa.app.app_context():
            db.session.get(Usuario, user_id).google_id = "google-ana"
            db.session.commit()

        self.google_login(self.client)

        with self.qa.app.app_context():
            self.assertIsNotNone(db.session.get(Usuario, user_id).senha)

    def test_google_outage_goes_back_to_the_login_page(self) -> None:
        with patch.object(oauth.google, "authorize_redirect", side_effect=ConnectionError):
            response = self.client.get("/login/google")

        self.assertEqual("/login", response.location)


class RegistrationTests(AccessTestCase):
    def register(self, email: str, password: str = PASSWORD):
        return self.client.post("/registrar", data=with_csrf({"nomeForm": email, "senhaForm": password}))

    def test_two_registrations_at_the_same_time_do_not_break(self) -> None:
        self.create_user()

        with patch("Blueprints.auth.authentication.Usuario") as usuario:
            usuario.query.filter_by.return_value.first.return_value = None
            usuario.side_effect = Usuario
            response = self.register(EMAIL)

        self.assertIn(response.location, ("/registrar", "/cadastro"))

    def test_control_characters_are_not_accepted_in_the_email(self) -> None:
        self.register("a\x01na@example.com")

        with self.qa.app.app_context():
            self.assertEqual(0, Usuario.query.count())

    def test_unknown_account_costs_the_same_as_a_wrong_password(self) -> None:
        with patch("Blueprints.auth.authentication.spend_password_check_time") as spend:
            self.login(self.client, "ninguem@example.com")

        spend.assert_called_once()


class OddRequestTests(AccessTestCase):
    def test_webhook_ignores_unexpected_json(self) -> None:
        for body in ([1], "texto", {"type": "payment", "data": [1]}, {"type": "payment"}):
            with self.subTest(body=body), self.qa.app.test_request_context(
                "/webhooks/mercado-pago",
                method="POST",
                json=body,
            ):
                self.assertIsNone(notified_payment_id())

    def test_opening_a_converter_address_shows_the_site_page(self) -> None:
        response = self.client.get("/convert/pdf-to-txt")

        self.assertEqual(405, response.status_code)
        self.assertIn("BoostConvert", response.get_data(as_text=True))


if __name__ == "__main__":
    unittest.main()
