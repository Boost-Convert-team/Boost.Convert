import sys
import unittest
from pathlib import Path

from flask import Flask


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.auth.authentication import (
    authenticate_local_user,
    create_local_user,
    get_or_create_google_user,
    get_registration_error,
)
from Blueprints.auth.passwords import legacy_sha256, needs_password_rehash, verify_password
from app import create_app
from config import Config
from extensions import db
from models import Usuario


class AuthSecurityTests(unittest.TestCase):
    def setUp(self) -> None:
        self.app = Flask(__name__)
        self.app.config.update(
            SECRET_KEY="test-secret-with-enough-length-123",
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
        )
        db.init_app(self.app)
        with self.app.app_context():
            db.create_all()

    def tearDown(self) -> None:
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def test_sql_injection_payload_does_not_authenticate_user(self) -> None:
        with self.app.app_context():
            create_local_user("owner@example.com", "correct-password")

            user = authenticate_local_user("' OR 1=1 --", "irrelevant")

        self.assertIsNone(user)

    def test_google_login_with_unverified_email_does_not_take_over_account(self) -> None:
        with self.app.app_context():
            owner = create_local_user("owner@example.com", "correct-password")

            user = get_or_create_google_user(
                {
                    "sub": "google-attacker",
                    "email": "owner@example.com",
                    "email_verified": False,
                }
            )

            self.assertIsNone(user)
            self.assertIsNone(db.session.get(Usuario, owner.id).google_id)

    def test_google_login_with_verified_email_links_existing_account(self) -> None:
        with self.app.app_context():
            owner = create_local_user("owner@example.com", "correct-password")

            user = get_or_create_google_user(
                {
                    "sub": "google-owner",
                    "email": "Owner@Example.com",
                    "email_verified": True,
                }
            )

            self.assertEqual(owner.id, user.id)
            self.assertEqual("google-owner", user.google_id)

    def test_google_login_keeps_the_profile_picture_up_to_date(self) -> None:
        profile = {
            "sub": "google-ana",
            "email": "ana@example.com",
            "email_verified": True,
            "name": "Ana",
            "picture": "https://lh3.googleusercontent.com/a/foto-1",
        }

        with self.app.app_context():
            first = get_or_create_google_user(profile)
            again = get_or_create_google_user({**profile, "picture": "https://lh3.googleusercontent.com/a/foto-2"})

            self.assertEqual(first.id, again.id)
            self.assertEqual("https://lh3.googleusercontent.com/a/foto-2", again.picture_url)

    def test_google_picture_from_another_host_is_ignored(self) -> None:
        with self.app.app_context():
            user = get_or_create_google_user(
                {
                    "sub": "google-bia",
                    "email": "bia@example.com",
                    "email_verified": True,
                    "picture": "https://evil.example/tracker.png",
                }
            )

            self.assertIsNone(user.picture_url)

    def test_registration_rejects_invalid_email_and_short_password(self) -> None:
        self.assertIsNotNone(get_registration_error("sem-arroba", "senha-boa"))
        self.assertIsNotNone(get_registration_error(f"{'a' * 200}@example.com", "senha-boa"))
        self.assertIsNotNone(get_registration_error("pessoa@example.com", "1234567"))
        self.assertIsNone(get_registration_error("pessoa@example.com", "12345678"))

    def test_legacy_sha256_password_still_verifies(self) -> None:
        stored_hash = legacy_sha256("senha-antiga")

        self.assertTrue(verify_password(stored_hash, "senha-antiga"))
        self.assertFalse(verify_password(stored_hash, "senha-errada"))
        self.assertTrue(needs_password_rehash(stored_hash))


class GoogleProfilePageTests(unittest.TestCase):
    def setUp(self) -> None:
        Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        Config.SQLALCHEMY_ENGINE_OPTIONS = {}
        self.app = create_app()
        self.app.config.update(TESTING=True)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()

    def tearDown(self) -> None:
        db.session.remove()
        db.drop_all()
        self.context.pop()

    def test_account_page_shows_the_google_picture(self) -> None:
        user = get_or_create_google_user(
            {
                "sub": "google-caio",
                "email": "caio@example.com",
                "email_verified": True,
                "picture": "https://lh3.googleusercontent.com/a/caio",
            }
        )
        client = self.app.test_client()

        with client.session_transaction() as session:
            session["_user_id"] = str(user.id)
            session["_fresh"] = True

        html = client.get("/dashboard").get_data(as_text=True)

        self.assertIn('src="https://lh3.googleusercontent.com/a/caio"', html)
        self.assertIn("Foto da sua conta Google", html)


if __name__ == "__main__":
    unittest.main()
