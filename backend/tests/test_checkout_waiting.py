import sys
import threading
import unittest
from decimal import Decimal
from pathlib import Path

from playwright.sync_api import Browser, Page, Route, expect, sync_playwright
from werkzeug.serving import make_server

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from browser_launcher import launch_available_browser
from test_billing import CHECKOUT_URL, SETTINGS, FakeMercadoPagoClient, mercado_pago_payment

from app import create_app
from Blueprints.auth.authentication import create_local_user
from config import Config
from extensions import db
from models import BillingCheckout
from security import clear_rate_limit_state

EMAIL = "ana@example.com"
PASSWORD = "senha-da-ana"
WAITING = "[data-checkout-waiting]"
POPUP_BLOCKER = "window.open = () => null"


class CheckoutWaitingTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_rate_limit_state()
        Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        Config.SQLALCHEMY_ENGINE_OPTIONS = {}
        self.mercado_pago = FakeMercadoPagoClient()
        self.app = create_app()
        self.app.config.update(
            TESTING=True,
            SESSION_COOKIE_SECURE=False,
            MERCADOPAGO=SETTINGS,
            MERCADOPAGO_CLIENT=self.mercado_pago,
        )

        with self.app.app_context():
            db.create_all()
            create_local_user(EMAIL, PASSWORD)

        self.site = self.start_server()
        self.context = self.open_browser().new_context(locale="pt-BR")
        self.context.route("https://www.mercadopago.com.br/**", show_payment_page)

    def tearDown(self) -> None:
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

    def start_server(self) -> str:
        server = make_server("127.0.0.1", 0, self.app, threaded=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)

        return f"http://127.0.0.1:{server.server_port}"

    def open_browser(self) -> Browser:
        playwright = sync_playwright().start()
        self.addCleanup(playwright.stop)
        browser = launch_available_browser(playwright)

        if browser is None:
            self.skipTest("Nenhum Chromium disponível")

        self.addCleanup(browser.close)

        return browser

    def open_plans(self) -> Page:
        page = self.context.new_page()
        page.goto(f"{self.site}/login")
        sign_in = page.locator(".sign-in form")
        sign_in.locator("[name=nomeForm]").fill(EMAIL)
        sign_in.locator("[name=senhaForm]").fill(PASSWORD)
        sign_in.locator("[type=submit]").click()
        page.wait_for_url(lambda url: "/login" not in url)
        page.goto(f"{self.site}/planos")

        return page

    def pay_by_pix(self, amount: str = "25.90") -> None:
        with self.app.app_context():
            checkout_id = BillingCheckout.query.one().id

        self.mercado_pago.payments["9001"] = mercado_pago_payment(
            external_reference=checkout_id,
            amount=Decimal(amount),
        )
        self.app.test_client().post("/webhooks/mercado-pago?type=payment&data.id=9001")

    def start_payment(self, page: Page, button: str = "Assinar PRO") -> Page:
        with self.context.expect_page() as opened:
            page.get_by_role("button", name=button, exact=True).click()

        payment_page = opened.value
        payment_page.wait_for_url(CHECKOUT_URL)

        return payment_page

    def test_after_the_pix_the_payment_tab_closes_and_the_site_confirms(self) -> None:
        page = self.open_plans()
        payment_page = self.start_payment(page)

        expect(page.locator(WAITING)).to_be_visible()
        self.pay_by_pix()

        page.wait_for_url("**/dashboard")
        expect(page.get_by_text("Pagamento aprovado!")).to_be_visible()
        self.assertTrue(payment_page.is_closed())

    def test_team_plan_waits_with_the_chosen_number_of_people(self) -> None:
        page = self.open_plans()
        page.get_by_label("Quantas pessoas, contando você?").fill("4")
        self.start_payment(page, "Assinar PRO Equipe")

        with self.app.app_context():
            checkout = BillingCheckout.query.one()
            seats, amount = checkout.team_seats, str(checkout.amount)

        self.assertEqual(4, seats)
        self.pay_by_pix(amount)
        page.wait_for_url("**/equipe")

    def test_cancelling_leaves_the_page_ready_for_another_try(self) -> None:
        page = self.open_plans()
        self.start_payment(page)
        page.get_by_role("button", name="Cancelar").click()

        expect(page.locator(WAITING)).to_be_hidden()
        self.assertTrue(page.url.endswith("/planos"))

    def test_closed_payment_tab_can_be_opened_again(self) -> None:
        page = self.open_plans()
        self.start_payment(page).close()

        with self.context.expect_page() as reopened:
            page.get_by_role("button", name="Abrir o pagamento de novo").click()

        reopened.value.wait_for_url(CHECKOUT_URL)

    def test_blocked_new_tab_still_opens_the_payment(self) -> None:
        self.context.add_init_script(POPUP_BLOCKER)
        page = self.open_plans()
        page.get_by_role("button", name="Assinar PRO", exact=True).click()

        page.wait_for_url(CHECKOUT_URL)


def show_payment_page(route: Route) -> None:
    route.fulfill(status=200, content_type="text/html", body="<h1>Mercado Pago</h1>")


if __name__ == "__main__":
    unittest.main()
