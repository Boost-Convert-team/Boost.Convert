import sys
import unittest
from http.cookies import SimpleCookie
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from extensions import db
from i18n.request_language import LANGUAGE_COOKIE
from models import Usuario
from qa_seguranca_app import CSRF_TOKEN, QaApp, with_csrf

ACCEPT_LANGUAGE_CASES = (
    (None, "pt-BR"),
    ("", "pt-BR"),
    ("*", "pt-BR"),
    ("pt-BR,pt;q=0.9,en-US;q=0.8,en;q=0.7", "pt-BR"),
    ("pt-PT,pt;q=0.8,en;q=0.5", "pt-BR"),
    ("en-US,en;q=0.9", "en"),
    ("en-GB,en;q=0.9,pt;q=0.8", "en"),
    ("es-419,es;q=0.9,en;q=0.8", "es"),
    ("es-MX", "es"),
    ("fr-FR,fr;q=0.9,en-US;q=0.8", "en"),
    ("de", "en"),
    ("zh-CN,zh;q=0.9", "en"),
    ("fr-FR,fr;q=0.9,es;q=0.8,en;q=0.7", "es"),
    ("en;q=0.4,pt-BR;q=0.9", "pt-BR"),
    ("pt;q=0,en;q=0.5", "en"),
)


class LanguageTests(unittest.TestCase):
    def setUp(self) -> None:
        self.qa = QaApp()
        self.addCleanup(self.qa.close)

    def get(self, path: str, accepted: str | None = None, client=None):
        headers = {} if accepted is None else {"Accept-Language": accepted}

        return (client or self.qa.visitor()).get(path, headers=headers)

    def test_language_follows_the_browser(self) -> None:
        for accepted, expected in ACCEPT_LANGUAGE_CASES:
            with self.subTest(accepted=accepted):
                response = self.get("/tools/pdf-merge", accepted)

                self.assertEqual(expected, response.headers["Content-Language"])
                self.assertIn(f'<html lang="{expected}"', response.text)

    def test_caches_are_told_what_the_page_depends_on(self) -> None:
        vary = {name.lower() for name in self.get("/", "en").vary}

        self.assertLessEqual({"accept-language", "cookie"}, vary)

    def test_social_locale_follows_the_language(self) -> None:
        for accepted, locale in (("pt-BR", "pt_BR"), ("en", "en_US"), ("es", "es_LA")):
            self.assertIn(f'property="og:locale" content="{locale}"', self.get("/", accepted).text)

    def test_canonical_address_is_the_same_in_every_language(self) -> None:
        for accepted in ("pt-BR", "en", "es"):
            self.assertIn(
                'rel="canonical" href="https://boostconvert.com.br/tools/pdf-merge"',
                self.get("/tools/pdf-merge", accepted).text,
            )

    def test_choice_in_the_footer_wins_over_the_browser(self) -> None:
        client = self.qa.visitor()
        response = client.get("/idioma?idioma=es&voltar=/planos")
        cookie = SimpleCookie(response.headers["Set-Cookie"])[LANGUAGE_COOKIE]

        self.assertEqual(303, response.status_code)
        self.assertEqual("/planos", response.location)
        self.assertEqual("es", cookie.value)
        self.assertGreaterEqual(int(cookie["max-age"]), 365 * 24 * 60 * 60)
        self.assertTrue(cookie["httponly"])
        self.assertEqual("es", self.get("/", "en-US", client).headers["Content-Language"])

    def test_unknown_choice_is_ignored(self) -> None:
        client = self.qa.visitor()

        self.assertNotIn(LANGUAGE_COOKIE, str(client.get("/idioma?idioma=fr&voltar=/").headers))

        client.set_cookie(LANGUAGE_COOKIE, "xx")
        self.assertEqual("en", self.get("/", "en-US", client).headers["Content-Language"])

    def test_return_address_never_leaves_the_site(self) -> None:
        addresses = (
            "https://evil.example",
            "//evil.example",
            "/\\evil.example",
            "\\\\evil.example",
            "/\t/evil.example",
            "javascript:alert(1)",
            "evil.example",
            "",
        )

        for address in addresses:
            with self.subTest(address=address):
                response = self.qa.visitor().get("/idioma", query_string={"idioma": "en", "voltar": address})

                self.assertEqual("/", response.location)

    def test_switcher_returns_to_the_page_being_read(self) -> None:
        page = self.get("/login?next=/conta", "en").text

        self.assertIn('name="voltar" value="/login?next=/conta"', page)

    def test_switcher_after_a_refused_form_returns_to_a_page_that_opens(self) -> None:
        page = self.qa.visitor().post("/convert/pdf-merge", data=with_csrf()).text

        self.assertIn('name="voltar" value="/tools/pdf-merge"', page)

    def test_changing_the_language_keeps_the_account_open(self) -> None:
        with self.qa.app.app_context():
            user = Usuario(email="ana@example.com", nome="Ana", senha="x")
            db.session.add(user)
            db.session.commit()
            user_id = user.id

        client = self.qa.visitor(user_id=user_id)
        client.get("/conta")
        client.get("/idioma?idioma=en&voltar=/conta")

        with client.session_transaction() as session:
            self.assertEqual(str(user_id), session["_user_id"])

        self.assertIn("ana@example.com", client.get("/conta").text)

    def test_static_files_carry_no_language_and_no_cookie(self) -> None:
        for path in ("/static/js/utils.js", "/assets/mensagens-en.js"):
            with self.subTest(path=path):
                response = self.get(path, "en")

                self.assertEqual(200, response.status_code)
                self.assertNotIn("Set-Cookie", response.headers)
                self.assertNotIn("Content-Language", response.headers)
                self.assertNotIn("accept-language", {name.lower() for name in response.vary})

    def test_browser_messages_load_only_for_translated_languages(self) -> None:
        self.assertNotIn("/assets/mensagens-", self.get("/", "pt-BR").text)
        self.assertIn("/assets/mensagens-en.js?v=", self.get("/", "en").text)
        self.assertIn("/assets/mensagens-es.js?v=", self.get("/", "es").text)
        self.assertEqual(404, self.get("/assets/mensagens-pt.js").status_code)

    def test_files_for_robots_stay_in_portuguese(self) -> None:
        for path in ("/robots.txt", "/llms.txt", "/sitemap.xml"):
            with self.subTest(path=path):
                self.assertEqual(self.get(path).data, self.get(path, "en-US").data)

    def test_admin_stays_in_portuguese(self) -> None:
        with self.qa.app.app_context():
            admin = Usuario(email="chefe@example.com", nome="Chefe", senha="x", is_admin=True)
            db.session.add(admin)
            db.session.commit()
            admin_id = admin.id

        response = self.get("/admin", "en-US", self.qa.visitor(user_id=admin_id))

        self.assertEqual(200, response.status_code)
        self.assertEqual("pt-BR", response.headers["Content-Language"])


if __name__ == "__main__":
    unittest.main()
