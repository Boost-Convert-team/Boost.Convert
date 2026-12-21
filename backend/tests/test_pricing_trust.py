import sys
import unittest
from dataclasses import replace
from pathlib import Path


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app import create_app
from config import Config
from security import clear_rate_limit_state


class PricingTrustTests(unittest.TestCase):
    def setUp(self) -> None:
        clear_rate_limit_state()
        Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        Config.SQLALCHEMY_ENGINE_OPTIONS = {}
        self.app = create_app()
        self.app.config.update(TESTING=True)

    def get_pricing_html(self, checkout_enabled: bool) -> str:
        self.app.config["MERCADOPAGO"] = replace(self.app.config["MERCADOPAGO"], enabled=checkout_enabled)

        return self.app.test_client().get("/planos").get_data(as_text=True)

    def test_pay_buttons_come_with_true_trust_facts(self) -> None:
        html = self.get_pricing_html(checkout_enabled=True)

        for fact in (
            "Pix ou cart&atilde;o pelo Mercado Pago",
            "Sem renova&ccedil;&atilde;o autom&aacute;tica",
            "7 dias para pedir reembolso (CDC)",
            "Arquivos apagados em at&eacute; 15 min",
        ):
            with self.subTest(fact=fact):
                self.assertIn(fact, html)

    def test_trust_list_is_hidden_while_checkout_is_closed(self) -> None:
        html = self.get_pricing_html(checkout_enabled=False)

        self.assertNotIn("plan-trust", html)
        self.assertIn("Novas assinaturas abrem em breve.", html)


if __name__ == "__main__":
    unittest.main()
