import re
import smtplib
import threading
import unittest
from datetime import timedelta
from unittest.mock import patch

from browser_launcher import launch_available_browser
from flask import request
from playwright.sync_api import Page, expect, sync_playwright
from qa_seguranca_app import CSRF_TOKEN, QaApp
from werkzeug.serving import make_server

from Blueprints.auth import account_email, password_reset
from Blueprints.auth.authentication import create_local_user
from Blueprints.auth.mail_settings import MailSettings
from extensions import db
from models import Usuario
from security import CSRF_FIELD_NAME, clear_rate_limit_state

EMAIL = "ana@example.com"
OLD_PASSWORD = "senha-antiga"
NEW_PASSWORD = "senha-nova-da-ana"
MAIL = MailSettings(username="suporte@example.com", password="segredo")


class PasswordResetTests(unittest.TestCase):
    def setUp(self) -> None:
        self.qa = QaApp()
        self.addCleanup(self.qa.close)
        self.qa.app.config["MAIL"] = MAIL
        self.client = self.qa.visitor()
        self.messages = []
        sender = patch.object(
            password_reset,
            "send_in_background",
            side_effect=lambda settings, message: self.messages.append(message),
        )
        sender.start()
        self.addCleanup(sender.stop)

        with self.qa.app.app_context():
            self.user_id = create_local_user(EMAIL, OLD_PASSWORD).id

    def post(self, path: str, client=None, **data):
        return (client or self.client).post(path, data={CSRF_FIELD_NAME: CSRF_TOKEN, **data})

    def ask_for_token(self, email: str = EMAIL) -> str:
        self.post("/esqueci-senha", nomeForm=email)

        return re.search(r"/redefinir-senha#(\S+)", self.messages[-1].get_content())[1]

    def reset(self, token: str, password: str = NEW_PASSWORD):
        return self.post("/redefinir-senha", token=token, senhaForm=password)

    def can_sign_in(self, password: str) -> bool:
        response = self.post("/login", self.qa.visitor("outro"), nomeForm=EMAIL, senhaForm=password)

        return response.location == "/dashboard"

    def test_link_changes_the_password(self) -> None:
        response = self.reset(self.ask_for_token(" ANA@example.com "))

        self.assertEqual("/login", response.location)
        self.assertEqual(EMAIL, self.messages[0]["To"])
        self.assertTrue(self.can_sign_in(NEW_PASSWORD))
        self.assertFalse(self.can_sign_in(OLD_PASSWORD))

    def test_link_works_only_once(self) -> None:
        token = self.ask_for_token()
        self.reset(token)

        response = self.reset(token, "terceira-senha")

        self.assertEqual("/esqueci-senha", response.location)
        self.assertFalse(self.can_sign_in("terceira-senha"))

    def test_expired_or_forged_link_is_refused(self) -> None:
        token = self.ask_for_token()

        for value in ("", "qualquer", token[:-2] + "xx"):
            with self.subTest(value=value):
                self.assertEqual("/esqueci-senha", self.reset(value).location)

        with patch.object(password_reset, "TOKEN_LIFETIME", timedelta(seconds=-1)):
            self.assertEqual("/esqueci-senha", self.reset(token).location)

        self.assertTrue(self.can_sign_in(OLD_PASSWORD))

    def test_short_password_keeps_the_link_usable(self) -> None:
        token = self.ask_for_token()

        response = self.reset(token, "curta")

        self.assertIn(token, response.get_data(as_text=True))
        self.assertEqual("/login", self.reset(token).location)

    def test_unknown_email_gets_the_same_answer(self) -> None:
        known = self.post("/esqueci-senha", nomeForm=EMAIL)
        unknown = self.post("/esqueci-senha", nomeForm="ninguem@example.com")

        self.assertEqual((known.status_code, known.location), (unknown.status_code, unknown.location))
        self.assertEqual(1, len(self.messages))

    def test_reset_signs_out_the_other_devices(self) -> None:
        phone = self.qa.visitor("celular")
        self.post("/login", phone, nomeForm=EMAIL, senhaForm=OLD_PASSWORD)
        self.assertIn(EMAIL, phone.get("/dashboard").get_data(as_text=True))

        self.reset(self.ask_for_token())

        self.assertNotIn(EMAIL, phone.get("/dashboard").get_data(as_text=True))

    def test_google_account_can_create_a_password(self) -> None:
        with self.qa.app.app_context():
            user = db.session.get(Usuario, self.user_id)
            user.google_id = "google-ana"
            user.senha = None
            db.session.commit()

        self.reset(self.ask_for_token())

        self.assertTrue(self.can_sign_in(NEW_PASSWORD))

    def test_one_address_cannot_be_flooded_from_many_networks(self) -> None:
        statuses = [
            self.client.post(
                "/esqueci-senha",
                data={CSRF_FIELD_NAME: CSRF_TOKEN, "nomeForm": EMAIL},
                environ_overrides={"REMOTE_ADDR": f"192.0.2.{index}"},
            ).status_code
            for index in range(4)
        ]

        self.assertEqual([302, 302, 302, 429], statuses)
        clear_rate_limit_state()

    def test_feature_is_hidden_without_a_mail_password(self) -> None:
        self.assertIn("/esqueci-senha", self.client.get("/login").get_data(as_text=True))

        self.qa.app.config["MAIL"] = MailSettings(username="suporte@example.com", password="")

        self.assertNotIn("/esqueci-senha", self.client.get("/login").get_data(as_text=True))
        self.assertEqual(404, self.client.get("/esqueci-senha").status_code)



class PasswordResetLanguageTests(unittest.TestCase):
    TOKEN = "token.de-teste_123"

    def setUp(self) -> None:
        self.qa = QaApp()
        self.addCleanup(self.qa.close)
        self.qa.app.config.update(MAIL=MAIL, SESSION_COOKIE_SECURE=False)
        self.requested_urls = []
        self.page = self.open_page()

    def open_page(self) -> Page:
        server = make_server("127.0.0.1", 0, self.qa.app, threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.address = f"http://127.0.0.1:{server.server_port}/redefinir-senha"

        playwright = sync_playwright().start()
        self.addCleanup(playwright.stop)
        browser = launch_available_browser(playwright)

        if browser is None:
            self.skipTest("Nenhum Chromium disponível")

        self.addCleanup(browser.close)
        self.qa.app.before_request(self.remember_url)

        return browser.new_context(locale="pt-BR").new_page()

    def remember_url(self) -> None:
        self.requested_urls.append(request.url)

    def choose_language(self, code: str, html_tag: str) -> None:
        self.page.locator(f".language-switcher [value={code}]").click()
        expect(self.page.locator("html")).to_have_attribute("lang", html_tag)

    def test_changing_the_language_keeps_the_link(self) -> None:
        token = self.page.locator("[data-reset-token]")
        self.page.goto(f"{self.address}#{self.TOKEN}")

        for code, html_tag in (("en", "en"), ("es", "es"), ("pt", "pt-BR")):
            with self.subTest(language=code):
                self.choose_language(code, html_tag)

                expect(token).to_have_value(self.TOKEN)
                self.assertEqual(self.address, self.page.url)

        self.assertFalse([url for url in self.requested_urls if self.TOKEN in url])


class DeliveryTests(unittest.TestCase):
    def setUp(self) -> None:
        self.message = account_email.build_password_reset_email(MAIL, EMAIL, "https://example.com/#abc", 30)

    def test_message_goes_out_over_tls(self) -> None:
        with patch.object(account_email.smtplib, "SMTP") as smtp:
            account_email.deliver(MAIL, self.message)

        connection = smtp.return_value.__enter__.return_value
        steps = [call[0] for call in connection.method_calls]
        self.assertEqual(["starttls", "login", "send_message"], steps)

    def test_refused_login_is_logged_without_the_password(self) -> None:
        refused = smtplib.SMTPAuthenticationError(535, b"segredo")

        with patch.object(account_email.smtplib, "SMTP", side_effect=refused):
            with self.assertLogs(account_email.logger, "ERROR") as logs:
                account_email.deliver(MAIL, self.message)

        self.assertNotIn("segredo", "".join(logs.output))


if __name__ == "__main__":
    unittest.main()
