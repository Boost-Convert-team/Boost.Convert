import io
import unittest
from datetime import timedelta
from unittest.mock import patch

from qa_seguranca_app import QaApp, with_csrf

from Blueprints.auth.authentication import create_local_user
from Blueprints.auth.devices import ACCOUNT_IN_USE_MESSAGE, DEVICE_REMOVED_MESSAGE, describe_device, is_used_elsewhere
from extensions import db
from models import AccountDevice, ConversionJob, Usuario, utc_now

EMAIL = "ana@example.com"
PASSWORD = "senha-da-ana"
CHROME = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/159.0 Safari/537.36"
IPHONE = "Mozilla/5.0 (iPhone; CPU iPhone OS 19_0 like Mac OS X) Version/19.0 Mobile Safari/604.1"


class DeviceTests(unittest.TestCase):
    def setUp(self) -> None:
        self.qa = QaApp()

        with self.qa.app.app_context():
            self.user_id = create_local_user(EMAIL, PASSWORD).id

    def tearDown(self) -> None:
        self.qa.close()

    def sign_in(self, client=None):
        client = client or self.qa.visitor()
        client.post(
            "/login",
            data=with_csrf({"nomeForm": EMAIL, "senhaForm": PASSWORD}),
            headers={"User-Agent": CHROME},
        )

        return client

    def is_signed_in(self, client) -> bool:
        return EMAIL in client.get("/conta").get_data(as_text=True)

    def device_count(self) -> int:
        with self.qa.app.app_context():
            return AccountDevice.query.count()

    def make_pro(self) -> None:
        with self.qa.app.app_context():
            db.session.get(Usuario, self.user_id).plano = "pro"
            db.session.commit()

    def convert(self, client):
        with client.session_transaction() as session:
            session["_boost_csrf_token"] = with_csrf()["_csrf_token"]

        return client.post(
            "/convert/txt-to-pdf",
            data=with_csrf({"file": (io.BytesIO(b"texto"), "a.txt")}),
            content_type="multipart/form-data",
            follow_redirects=True,
        )

    def test_fourth_device_signs_out_the_least_used_one(self) -> None:
        clients = [self.sign_in() for _ in range(4)]

        self.assertEqual([False, True, True, True], [self.is_signed_in(client) for client in clients])
        self.assertEqual(3, self.device_count())

    def test_removed_device_sees_the_reason(self) -> None:
        first = self.sign_in()

        for _ in range(3):
            self.sign_in()

        page = first.get("/", follow_redirects=True).get_data(as_text=True)

        self.assertIn(DEVICE_REMOVED_MESSAGE, page)

    def test_signing_in_again_in_the_same_browser_keeps_one_device(self) -> None:
        client = self.sign_in()

        with client.session_transaction() as session:
            session["_boost_csrf_token"] = with_csrf()["_csrf_token"]

        self.sign_in(client)

        self.assertEqual(1, self.device_count())

    def test_sign_out_frees_the_device(self) -> None:
        client = self.sign_in()
        client.get("/logout")

        self.assertEqual(0, self.device_count())

    def test_session_from_before_the_limit_is_registered_once(self) -> None:
        client = self.qa.visitor(user_id=self.user_id)
        client.get("/conta")
        client.get("/conta")

        self.assertEqual(1, self.device_count())

    def test_tabs_restored_together_count_as_one_device(self) -> None:
        tabs = [self.qa.visitor(user_id=self.user_id) for _ in range(5)]

        self.assertEqual([True] * 5, [self.is_signed_in(tab) for tab in tabs])
        self.assertEqual([True] * 5, [self.is_signed_in(tab) for tab in tabs])
        self.assertEqual(1, self.device_count())

    def test_account_page_disconnects_another_device(self) -> None:
        first = self.sign_in()
        second = self.sign_in()

        with first.session_transaction() as session:
            device_id = session["_device"]

        with second.session_transaction() as session:
            session["_boost_csrf_token"] = with_csrf()["_csrf_token"]

        second.post(f"/conta/aparelhos/{device_id}/sair", data=with_csrf())

        self.assertFalse(self.is_signed_in(first))
        self.assertTrue(self.is_signed_in(second))

    def test_nobody_disconnects_a_device_of_another_account(self) -> None:
        victim = self.sign_in()

        with victim.session_transaction() as session:
            device_id = session["_device"]

        with self.qa.app.app_context():
            other_id = create_local_user("bia@example.com", PASSWORD).id

        self.qa.visitor(user_id=other_id).post(f"/conta/aparelhos/{device_id}/sair", data=with_csrf())

        self.assertTrue(self.is_signed_in(victim))

    @patch("Blueprints.services.convertions_services.runtime.job_queue.get_lane")
    def test_pro_account_converts_on_one_device_at_a_time(self, _get_lane) -> None:
        self.make_pro()
        first = self.sign_in()
        second = self.sign_in()
        self.convert(first)

        self.assertIn(ACCOUNT_IN_USE_MESSAGE, self.convert(second).get_data(as_text=True))
        self.assertNotIn(ACCOUNT_IN_USE_MESSAGE, self.convert(first).get_data(as_text=True))

    def test_account_is_free_two_minutes_after_the_last_conversion(self) -> None:
        now = utc_now()
        job_id = self.qa.add_job("done", user_id=self.user_id, device_id="outro", created_at=now)

        with self.qa.app.app_context():
            self.assertTrue(is_used_elsewhere(self.user_id, "este", now))
            self.assertFalse(is_used_elsewhere(self.user_id, "outro", now))
            self.assertFalse(is_used_elsewhere(self.user_id, "este", now + timedelta(minutes=3)))

            db.session.get(ConversionJob, job_id).status = "processing"
            db.session.commit()

            self.assertTrue(is_used_elsewhere(self.user_id, "este", now + timedelta(minutes=3)))

    def test_devices_have_readable_names(self) -> None:
        self.assertEqual("Chrome no Windows", describe_device(CHROME))
        self.assertEqual("Safari no iPhone", describe_device(IPHONE))
        self.assertEqual("Navegador no aparelho desconhecido", describe_device(""))


if __name__ == "__main__":
    unittest.main()
