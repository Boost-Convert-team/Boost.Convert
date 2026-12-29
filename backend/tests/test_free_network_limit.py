import io
import unittest
from datetime import timedelta

from qa_seguranca_app import QaApp, with_csrf

from Blueprints.services.access.access_service import (
    FREE_DAILY_LIMIT,
    FREE_NETWORK_DAILY_LIMIT,
    NETWORK_LIMIT_MESSAGE,
    UpgradeRequiredError,
    count_network_usage,
    forget_expired_networks,
    refund_tool_usage,
    reserve_tool_usage,
    utc_now,
)
from Blueprints.services.access.network_identity import get_network_key, read_network
from extensions import db
from models import DailyUsage, Usuario
from security import clear_rate_limit_state

HOME = "casa"
OFFICE = "escritorio"


class FreeNetworkLimitTests(unittest.TestCase):
    def setUp(self) -> None:
        self.qa = QaApp()
        self.context = self.qa.app.app_context()
        self.context.push()

    def tearDown(self) -> None:
        self.context.pop()
        clear_rate_limit_state()
        self.qa.close()

    def use_up_network(self, network_key: str) -> None:
        visitors = FREE_NETWORK_DAILY_LIMIT // FREE_DAILY_LIMIT

        for index in range(visitors):
            reserve_tool_usage(
                session_id=f"{network_key}-{index}",
                amount=FREE_DAILY_LIMIT,
                network_key=network_key,
            )

        db.session.commit()

    def test_a_new_cookie_does_not_give_more_conversions_forever(self) -> None:
        self.use_up_network(HOME)

        with self.assertRaisesRegex(UpgradeRequiredError, NETWORK_LIMIT_MESSAGE):
            reserve_tool_usage(session_id="cookie-novo", network_key=HOME)

    def test_a_refused_conversion_is_not_counted(self) -> None:
        self.use_up_network(HOME)

        with self.assertRaises(UpgradeRequiredError):
            reserve_tool_usage(session_id="cookie-novo", network_key=HOME)

        db.session.rollback()
        self.assertEqual(FREE_NETWORK_DAILY_LIMIT, count_network_usage(HOME, utc_now()))

    def test_another_network_and_free_accounts_keep_converting(self) -> None:
        user = Usuario(email="ana@example.com")
        db.session.add(user)
        self.use_up_network(HOME)

        self.assertIsNotNone(reserve_tool_usage(session_id="visitante", network_key=OFFICE))
        self.assertIsNotNone(reserve_tool_usage(usuario=user))

    def test_a_failed_conversion_gives_room_back_to_the_network(self) -> None:
        self.use_up_network(HOME)
        refund_tool_usage(None, f"{HOME}-0", utc_now())
        db.session.commit()

        self.assertIsNotNone(reserve_tool_usage(session_id="cookie-novo", network_key=HOME))

    def test_after_a_day_the_network_is_free_and_forgotten(self) -> None:
        self.use_up_network(HOME)
        DailyUsage.query.update({DailyUsage.window_started_at: utc_now() - timedelta(hours=25)})
        db.session.commit()

        self.assertEqual(0, count_network_usage(HOME, utc_now()))

        forget_expired_networks()

        self.assertEqual(0, DailyUsage.query.filter(DailyUsage.network_key.isnot(None)).count())

    def test_the_address_itself_is_never_stored(self) -> None:
        with self.qa.app.test_request_context(environ_base={"REMOTE_ADDR": "203.0.113.7"}):
            first = get_network_key()

        with self.qa.app.test_request_context(environ_base={"REMOTE_ADDR": "203.0.113.8"}):
            second = get_network_key()

        self.assertEqual(64, len(first))
        self.assertNotEqual(first, second)

    def test_one_home_on_ipv6_is_one_network(self) -> None:
        self.assertEqual(read_network("2001:db8:1:2::10"), read_network("2001:db8:1:2:aaaa::99"))
        self.assertNotEqual(read_network("2001:db8:1:2::10"), read_network("2001:db8:1:3::10"))
        self.assertIsNone(read_network(None))

    def test_visitors_without_cookies_are_stopped_on_the_real_route(self) -> None:
        self.use_up_network(self.network_key_of("203.0.113.7"))
        response = self.qa.visitor().post(
            "/convert/txt-to-pdf",
            data=with_csrf({"file": (io.BytesIO(b"texto"), "nota.txt")}),
            environ_overrides={"REMOTE_ADDR": "203.0.113.7"},
        )

        self.assertEqual(302, response.status_code)
        self.assertEqual("/planos", response.headers["Location"])

    def network_key_of(self, address: str) -> str:
        with self.qa.app.test_request_context(environ_base={"REMOTE_ADDR": address}):
            return get_network_key()


if __name__ == "__main__":
    unittest.main()
