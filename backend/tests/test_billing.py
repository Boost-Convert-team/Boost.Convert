import sys
import unittest
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from flask import g

from app import create_app
from Blueprints.billing.billing_service import BillingService, PaymentOutcome
from Blueprints.billing.errors import (
    CheckoutNotAllowedError,
    PaymentNotFoundError,
    PaymentUnavailableError,
)
from Blueprints.billing.mercado_pago_client import MercadoPagoClient, MercadoPagoPayment, PixCode
from Blueprints.billing.plans import BillingCycle, add_months
from Blueprints.billing.renewal_notice import renewal_notice
from Blueprints.billing.settings import MercadoPagoSettings
from Blueprints.services.access.access_service import has_unlimited_pro, is_pro_user
from config import Config
from extensions import db
from models import BillingCheckout, BillingPayment, Usuario
from security import CSRF_FIELD_NAME, CSRF_SESSION_KEY, clear_rate_limit_state

NOW = datetime(2026, 12, 20, 12, 0, tzinfo=timezone.utc)
CHECKOUT_URL = "https://www.mercadopago.com.br/checkout/v1/redirect?pref_id=123"

SETTINGS = MercadoPagoSettings(
    enabled=True,
    access_token="APP_USR-test",
    site_url="https://boostconvert.com.br",
    live_mode=True,
    monthly_price=Decimal("25.90"),
    annual_price=Decimal("199.90"),
)


PIX = PixCode(
    copy_paste="00020126580014br.gov.bcb.pix",
    image_base64="iVBORw0KGgo=",
    expires_at=NOW + timedelta(hours=1),
)


def mercado_pago_payment(**overrides) -> MercadoPagoPayment:
    fields = {
        "id": "9001",
        "status": "approved",
        "external_reference": "checkout-1",
        "approved_at": NOW,
        "amount": Decimal("25.90"),
        "currency": "BRL",
        "live_mode": True,
    }

    return MercadoPagoPayment(**{**fields, **overrides})


class FakeMercadoPagoClient:
    def __init__(self) -> None:
        self.payments: dict[str, MercadoPagoPayment] = {}
        self.created: list[tuple[str, object]] = []

    def create_checkout(self, checkout_id, offer) -> str:
        self.created.append((checkout_id, offer))
        return CHECKOUT_URL

    def create_pix(self, checkout_id, offer, payer_email, expires_at) -> MercadoPagoPayment:
        payment = mercado_pago_payment(
            status="pending",
            external_reference=checkout_id,
            approved_at=None,
            amount=offer.price,
            pix=PIX,
        )
        self.created.append((checkout_id, offer))
        self.payments[payment.id] = payment

        return payment

    def fetch_payment(self, payment_id: str) -> MercadoPagoPayment:
        if payment_id not in self.payments:
            raise PaymentNotFoundError()

        return self.payments[payment_id]


class FakeResponse:
    def __init__(self, status_code: int, body: object) -> None:
        self.status_code = status_code
        self.ok = 200 <= status_code < 300
        self._body = body

    def json(self) -> object:
        if isinstance(self._body, Exception):
            raise self._body

        return self._body


class FakeHttp:
    def __init__(self, response: FakeResponse) -> None:
        self.response = response
        self.calls: list[dict] = []

    def request(self, method, url, **kwargs) -> FakeResponse:
        self.calls.append({"method": method, "url": url, **kwargs})
        return self.response


class PlanTests(unittest.TestCase):
    def test_a_month_after_january_31_ends_on_the_last_day_of_february(self) -> None:
        start = datetime(2027, 1, 31, tzinfo=timezone.utc)

        self.assertEqual(add_months(start, 1), datetime(2027, 2, 28, tzinfo=timezone.utc))
        self.assertEqual(add_months(start, 12), datetime(2028, 1, 31, tzinfo=timezone.utc))

    def test_annual_offer_shows_its_monthly_equivalent(self) -> None:
        annual = SETTINGS.offer(BillingCycle.ANNUAL)

        self.assertEqual(annual.price_label, "199,90")
        self.assertEqual(annual.monthly_price_label, "16,66")
        self.assertEqual(annual.period_label, "1 ano")


class SettingsTests(unittest.TestCase):
    def test_disabled_settings_need_nothing(self) -> None:
        replace(SETTINGS, enabled=False, access_token="", site_url="").validate()

    def test_enabled_settings_require_token_and_https_site(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "MERCADOPAGO_ACCESS_TOKEN"):
            replace(SETTINGS, access_token="").validate()

        with self.assertRaisesRegex(RuntimeError, "HTTPS"):
            replace(SETTINGS, site_url="http://boostconvert.com.br").validate()


class MercadoPagoClientTests(unittest.TestCase):
    def test_checkout_sells_one_card_payment_without_pix_or_boleto(self) -> None:
        http = FakeHttp(FakeResponse(201, {"init_point": CHECKOUT_URL, "sandbox_init_point": "https://sandbox"}))
        client = MercadoPagoClient(SETTINGS, http)

        url = client.create_checkout("checkout-1", SETTINGS.offer(BillingCycle.MONTHLY))

        call = http.calls[0]
        body = call["json"]
        self.assertEqual(url, CHECKOUT_URL)
        self.assertEqual(call["headers"]["X-Idempotency-Key"], "checkout-1")
        self.assertEqual(body["items"][0]["unit_price"], 25.9)
        self.assertEqual(body["external_reference"], "checkout-1")
        self.assertEqual(
            body["payment_methods"],
            {"excluded_payment_types": [{"id": "ticket"}, {"id": "bank_transfer"}], "installments": 1},
        )
        self.assertEqual(
            body["notification_url"],
            "https://boostconvert.com.br/webhooks/mercado-pago?source_news=webhooks",
        )

    def test_test_credentials_open_the_sandbox_checkout(self) -> None:
        http = FakeHttp(FakeResponse(201, {"init_point": CHECKOUT_URL, "sandbox_init_point": "https://sandbox"}))
        client = MercadoPagoClient(replace(SETTINGS, live_mode=False), http)

        self.assertEqual(client.create_checkout("checkout-1", SETTINGS.offer(BillingCycle.MONTHLY)), "https://sandbox")

    def test_payment_is_read_from_the_api(self) -> None:
        http = FakeHttp(
            FakeResponse(
                200,
                {
                    "id": 9001,
                    "status": "approved",
                    "external_reference": "checkout-1",
                    "date_approved": "2026-12-20T09:00:00.000-03:00",
                    "transaction_amount": 25.9,
                    "currency_id": "BRL",
                    "live_mode": True,
                },
            )
        )

        payment = MercadoPagoClient(SETTINGS, http).fetch_payment("9001")

        self.assertEqual(payment, mercado_pago_payment())
        self.assertTrue(http.calls[0]["url"].endswith("/v1/payments/9001"))

    def test_pix_is_created_for_the_plan_and_read_with_its_code(self) -> None:
        http = FakeHttp(
            FakeResponse(
                201,
                {
                    "id": 9001,
                    "status": "pending",
                    "external_reference": "checkout-1",
                    "date_of_expiration": PIX.expires_at.isoformat(),
                    "transaction_amount": 199.9,
                    "currency_id": "BRL",
                    "live_mode": True,
                    "point_of_interaction": {
                        "transaction_data": {
                            "qr_code": PIX.copy_paste,
                            "qr_code_base64": PIX.image_base64,
                        }
                    },
                },
            )
        )

        payment = MercadoPagoClient(SETTINGS, http).create_pix(
            "checkout-1",
            SETTINGS.offer(BillingCycle.ANNUAL),
            "ana@example.com",
            PIX.expires_at,
        )

        call = http.calls[0]
        body = call["json"]
        self.assertTrue(call["url"].endswith("/v1/payments"))
        self.assertEqual(call["headers"]["X-Idempotency-Key"], "checkout-1")
        self.assertEqual(body["payment_method_id"], "pix")
        self.assertEqual(body["transaction_amount"], 199.9)
        self.assertEqual(body["external_reference"], "checkout-1")
        self.assertEqual(body["payer"], {"email": "ana@example.com"})
        self.assertEqual(
            body["notification_url"],
            "https://boostconvert.com.br/webhooks/mercado-pago?source_news=webhooks",
        )
        self.assertEqual(payment.pix, PIX)

    def test_pix_without_a_code_is_an_outage(self) -> None:
        http = FakeHttp(FakeResponse(201, {"id": 9001, "status": "pending"}))

        with self.assertRaises(PaymentUnavailableError):
            MercadoPagoClient(SETTINGS, http).create_pix(
                "checkout-1",
                SETTINGS.offer(BillingCycle.MONTHLY),
                "ana@example.com",
                PIX.expires_at,
            )

    def test_invalid_payment_id_never_reaches_the_api(self) -> None:
        http = FakeHttp(FakeResponse(200, {}))

        with self.assertRaises(PaymentNotFoundError):
            MercadoPagoClient(SETTINGS, http).fetch_payment("../users/me")

        self.assertEqual(http.calls, [])

    def test_api_errors_become_unavailable(self) -> None:
        for response in (FakeResponse(500, {}), FakeResponse(200, ValueError("not json"))):
            with self.subTest(status=response.status_code):
                with self.assertRaises(PaymentUnavailableError):
                    MercadoPagoClient(SETTINGS, FakeHttp(response)).fetch_payment("9001")


class AccessTests(unittest.TestCase):
    def test_paid_pro_ends_at_its_date_and_manual_pro_never_ends(self) -> None:
        paid = SimpleNamespace(plano="pro", pro_until=NOW + timedelta(days=1))
        expired = SimpleNamespace(plano="pro", pro_until=NOW - timedelta(seconds=1))
        manual = SimpleNamespace(plano="pro", pro_until=None)

        self.assertTrue(is_pro_user(paid, NOW))
        self.assertFalse(is_pro_user(expired, NOW))
        self.assertTrue(is_pro_user(manual, NOW))
        self.assertTrue(has_unlimited_pro(manual))
        self.assertFalse(has_unlimited_pro(paid))


class RenewalNoticeTests(unittest.TestCase):
    def user(self, pro_until):
        return SimpleNamespace(is_authenticated=True, plano="pro", pro_until=pro_until)

    def test_paid_pro_is_reminded_in_its_last_five_days(self) -> None:
        notice = renewal_notice(self.user(NOW + timedelta(days=3, hours=2)), NOW)

        self.assertEqual(notice.message, "Seu BoostConvert PRO termina em 4 dias (23/12).")
        self.assertFalse(notice.expired)

    def test_no_reminder_far_from_the_end_or_for_manual_pro(self) -> None:
        self.assertIsNone(renewal_notice(self.user(NOW + timedelta(days=6)), NOW))
        self.assertIsNone(renewal_notice(self.user(None), NOW))
        self.assertIsNone(renewal_notice(SimpleNamespace(is_authenticated=False), NOW))

    def test_ended_pro_is_told_for_a_week(self) -> None:
        ended = renewal_notice(self.user(NOW - timedelta(days=2)), NOW)

        self.assertTrue(ended.expired)
        self.assertEqual(ended.message, "Seu BoostConvert PRO terminou em 18/12.")
        self.assertIsNone(renewal_notice(self.user(NOW - timedelta(days=8)), NOW))


class DatabaseTestCase(unittest.TestCase):
    def setUp(self) -> None:
        clear_rate_limit_state()
        Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        Config.SQLALCHEMY_ENGINE_OPTIONS = {}
        Config.MERCADOPAGO = SETTINGS
        self.app = create_app()
        self.client_fake = FakeMercadoPagoClient()
        self.app.config.update(TESTING=True, MERCADOPAGO_CLIENT=self.client_fake)
        self.context = self.app.app_context()
        self.context.push()
        db.create_all()
        self.service = BillingService(SETTINGS, self.client_fake)
        self.user = self.create_user("ana@example.com")

    def tearDown(self) -> None:
        db.session.remove()
        db.drop_all()
        self.context.pop()
        Config.MERCADOPAGO = MercadoPagoSettings.from_env()

    def create_user(self, email: str, plano: str = "free") -> Usuario:
        user = Usuario(email=email, plano=plano)
        db.session.add(user)
        db.session.commit()
        return user

    def create_checkout(self, user: Usuario, cycle: BillingCycle = BillingCycle.MONTHLY, checkout_id="checkout-1"):
        checkout = BillingCheckout(
            id=checkout_id,
            user_id=user.id,
            billing_cycle=cycle.value,
            amount=SETTINGS.offer(cycle).price,
            created_at=NOW,
        )
        db.session.add(checkout)
        db.session.commit()
        return checkout


class BillingServiceTests(DatabaseTestCase):
    def test_start_checkout_records_who_is_paying(self) -> None:
        url = self.service.start_checkout(self.user, BillingCycle.ANNUAL, NOW)

        checkout = BillingCheckout.query.one()
        self.assertEqual(url, CHECKOUT_URL)
        self.assertEqual(checkout.user_id, self.user.id)
        self.assertEqual(checkout.amount, Decimal("199.90"))
        self.assertEqual(self.client_fake.created[0][0], checkout.id)

    def test_manual_pro_cannot_buy_a_period(self) -> None:
        manual = self.create_user("vip@example.com", plano="pro")

        with self.assertRaises(CheckoutNotAllowedError):
            self.service.start_checkout(manual, BillingCycle.MONTHLY, NOW)

    def test_approved_payment_gives_one_month_of_pro(self) -> None:
        checkout = self.create_checkout(self.user)

        outcome = self.service.apply(mercado_pago_payment(), checkout, NOW)

        self.assertEqual(outcome, PaymentOutcome.APPROVED)
        self.assertEqual(self.user.plano, "pro")
        self.assertEqual(self.user.pro_until.replace(tzinfo=timezone.utc), add_months(NOW, 1))

    def test_the_same_payment_twice_counts_once(self) -> None:
        checkout = self.create_checkout(self.user)

        self.service.apply(mercado_pago_payment(), checkout, NOW)
        self.service.apply(mercado_pago_payment(), checkout, NOW + timedelta(minutes=1))

        self.assertEqual(BillingPayment.query.count(), 1)
        self.assertEqual(self.user.pro_until.replace(tzinfo=timezone.utc), add_months(NOW, 1))

    def test_a_new_payment_adds_to_the_time_left(self) -> None:
        monthly = self.create_checkout(self.user)
        annual = self.create_checkout(self.user, BillingCycle.ANNUAL, "checkout-2")

        self.service.apply(mercado_pago_payment(), monthly, NOW)
        self.service.apply(
            mercado_pago_payment(id="9002", external_reference="checkout-2", amount=Decimal("199.90")),
            annual,
            NOW + timedelta(days=10),
        )

        self.assertEqual(self.user.pro_until.replace(tzinfo=timezone.utc), add_months(NOW, 13))

    def test_payment_with_another_amount_or_environment_is_ignored(self) -> None:
        checkout = self.create_checkout(self.user)

        for payment in (
            mercado_pago_payment(amount=Decimal("1.00")),
            mercado_pago_payment(currency="USD"),
            mercado_pago_payment(live_mode=False),
        ):
            with self.subTest(payment=payment):
                self.assertEqual(self.service.apply(payment, checkout, NOW), PaymentOutcome.IGNORED)

        self.assertFalse(is_pro_user(self.user, NOW))

    def test_pix_waiting_and_rejected_card_change_nothing(self) -> None:
        checkout = self.create_checkout(self.user)

        waiting = self.service.apply(mercado_pago_payment(status="pending"), checkout, NOW)
        rejected = self.service.apply(mercado_pago_payment(status="rejected"), checkout, NOW)

        self.assertEqual((waiting, rejected), (PaymentOutcome.WAITING, PaymentOutcome.REJECTED))
        self.assertFalse(is_pro_user(self.user, NOW))

    def test_refund_takes_back_only_the_refunded_period(self) -> None:
        first = self.create_checkout(self.user)
        second = self.create_checkout(self.user, checkout_id="checkout-2")
        self.service.apply(mercado_pago_payment(), first, NOW)
        self.service.apply(mercado_pago_payment(id="9002", external_reference="checkout-2"), second, NOW)

        outcome = self.service.apply(mercado_pago_payment(id="9002", status="refunded"), second, NOW)

        self.assertEqual(outcome, PaymentOutcome.REVERSED)
        self.assertEqual(self.user.pro_until.replace(tzinfo=timezone.utc), add_months(NOW, 1))
        self.assertEqual(BillingPayment.query.filter_by(provider_payment_id="9002").one().status, "refunded")

    def test_manual_pro_stays_unlimited_after_paying(self) -> None:
        manual = self.create_user("vip@example.com", plano="pro")
        checkout = self.create_checkout(manual)

        self.service.apply(mercado_pago_payment(), checkout, NOW)

        self.assertIsNone(manual.pro_until)
        self.assertTrue(has_unlimited_pro(manual))

    def test_nobody_confirms_a_payment_from_another_account(self) -> None:
        self.create_checkout(self.user)
        other = self.create_user("bia@example.com")
        self.client_fake.payments["9001"] = mercado_pago_payment()

        with self.assertRaises(PaymentNotFoundError):
            self.service.confirm(other, "9001")


class BillingRouteTests(DatabaseTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.http = self.app.test_client()

    def login(self) -> str:
        token = "test-csrf-token-with-enough-length-123"
        with self.http.session_transaction() as session:
            session["_user_id"] = str(self.user.id)
            session["_fresh"] = True
            session[CSRF_SESSION_KEY] = token
        return token

    def test_pricing_page_sells_monthly_and_annual(self) -> None:
        self.login()

        html = self.http.get("/planos").get_data(as_text=True)

        self.assertIn("Pagar 1 mês: R$ 25,90", html)
        self.assertIn("Pagar 1 ano: R$ 199,90", html)
        self.assertIn("Pix ou cart&atilde;o pelo Mercado Pago", html)

    def test_checkout_redirects_to_mercado_pago(self) -> None:
        token = self.login()

        response = self.http.post("/planos/assinar/mensal", data={CSRF_FIELD_NAME: token})

        self.assertEqual(response.status_code, 303)
        self.assertEqual(response.headers["Location"], CHECKOUT_URL)

    def start_pix(self, cycle: str = "mensal"):
        token = self.login()

        return self.http.post(f"/planos/pix/{cycle}", data={CSRF_FIELD_NAME: token})

    def test_choosing_a_plan_opens_its_pix_inside_the_site(self) -> None:
        self.app.config["MERCADOPAGO"] = replace(SETTINGS, receiver_name="Maria Souza")

        for cycle, title, price in (
            ("mensal", "BoostConvert PRO por 1 mês", "Pague R$ 25,90 com Pix"),
            ("anual", "BoostConvert PRO por 1 ano", "Pague R$ 199,90 com Pix"),
        ):
            with self.subTest(cycle=cycle):
                response = self.start_pix(cycle)
                html = self.http.get(response.headers["Location"]).get_data(as_text=True)

                self.assertEqual(response.status_code, 303)
                self.assertEqual(response.headers["Location"], "/planos/pix/9001")
                self.assertIn(title, html)
                self.assertIn(price, html)
                self.assertIn(PIX.copy_paste, html)
                self.assertIn("Maria Souza", html)
                self.assertIn(f'action="/planos/assinar/{cycle}"', html)
                self.assertIn("Voltar para o BoostConvert", html)

    def test_pix_page_releases_the_pro_when_the_payment_lands(self) -> None:
        self.start_pix()

        self.assertEqual(self.http.get("/planos/pix/9001/status").get_json(), {"waiting": True})

        self.client_fake.payments["9001"] = replace(self.client_fake.payments["9001"], status="approved")

        self.assertEqual(self.http.get("/planos/pix/9001/status").get_json(), {"waiting": False})
        response = self.http.get("/planos/pix/9001", follow_redirects=True)
        self.assertEqual(response.request.path, "/dashboard")
        self.assertIn("Pagamento aprovado!", response.get_data(as_text=True))
        self.assertTrue(is_pro_user(db.session.get(Usuario, self.user.id)))
        self.assertEqual(BillingPayment.query.count(), 1)

    def test_expired_pix_goes_back_to_the_plans(self) -> None:
        self.start_pix()
        self.client_fake.payments["9001"] = replace(self.client_fake.payments["9001"], status="cancelled")

        response = self.http.get("/planos/pix/9001", follow_redirects=True)

        self.assertEqual(response.request.path, "/planos")
        self.assertIn("Este código Pix não vale mais.", response.get_data(as_text=True))

    def test_nobody_sees_the_pix_of_another_account(self) -> None:
        self.start_pix()
        other = self.create_user("bia@example.com")

        with self.http.session_transaction() as session:
            session["_user_id"] = str(other.id)

        g.pop("_login_user")

        self.assertEqual(self.http.get("/planos/pix/9001/status").status_code, 404)
        self.assertEqual(self.http.get("/planos/pix/9001").headers["Location"], "/planos")

    def test_unknown_cycle_has_no_pix(self) -> None:
        self.assertEqual(self.start_pix("semanal").status_code, 404)

    def test_checkout_needs_a_login(self) -> None:
        with self.http.session_transaction() as session:
            session[CSRF_SESSION_KEY] = "test-csrf-token-with-enough-length-123"

        response = self.http.post(
            "/planos/assinar/mensal",
            data={CSRF_FIELD_NAME: "test-csrf-token-with-enough-length-123"},
        )

        self.assertEqual(response.status_code, 302)
        self.assertIn("/login", response.headers["Location"])

    def test_return_page_confirms_the_payment(self) -> None:
        self.login()
        self.create_checkout(self.user)
        self.client_fake.payments["9001"] = mercado_pago_payment()

        response = self.http.get("/planos/pagamento?payment_id=9001&status=approved", follow_redirects=True)

        self.assertEqual(response.request.path, "/dashboard")
        self.assertIn("Pagamento aprovado!", response.get_data(as_text=True))
        self.assertTrue(is_pro_user(db.session.get(Usuario, self.user.id)))

    def test_pages_show_the_renewal_reminder(self) -> None:
        self.user.plano = "pro"
        self.user.pro_until = datetime.now(timezone.utc) + timedelta(days=2)
        db.session.commit()
        self.login()

        html = self.http.get("/").get_data(as_text=True)

        self.assertIn("Seu BoostConvert PRO termina em", html)
        self.assertIn('href="/planos">Renovar</a>', html)

    def test_webhook_needs_no_csrf_and_applies_the_payment(self) -> None:
        self.create_checkout(self.user)
        self.client_fake.payments["9001"] = mercado_pago_payment()

        response = self.http.post("/webhooks/mercado-pago?type=payment&data.id=9001")

        self.assertEqual(response.status_code, 200)
        self.assertTrue(is_pro_user(db.session.get(Usuario, self.user.id)))

    def test_webhook_for_unknown_payment_is_acknowledged(self) -> None:
        response = self.http.post("/webhooks/mercado-pago", json={"type": "payment", "data": {"id": "404"}})

        self.assertEqual(response.status_code, 200)

    def test_webhook_is_hidden_while_payments_are_off(self) -> None:
        self.app.config["MERCADOPAGO"] = replace(SETTINGS, enabled=False)

        response = self.http.post("/webhooks/mercado-pago?type=payment&data.id=9001")

        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
