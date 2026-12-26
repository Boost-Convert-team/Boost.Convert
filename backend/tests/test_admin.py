import unittest
from datetime import timedelta
from decimal import Decimal

from flask import g
from qa_seguranca_app import QaApp, with_csrf

from Blueprints.admin.admin_service import USERS_PER_PAGE, build_summary, list_users
from Blueprints.auth.authentication import create_local_user
from Blueprints.services.access.access_service import as_utc, has_unlimited_pro, is_pro_user
from extensions import db
from models import BillingCheckout, BillingPayment, ConversionAuditLog, Team, Usuario, utc_now

ADMIN = "admin@example.com"
CUSTOMER = "ana@example.com"
PASSWORD = "senha-segura"


class AdminTests(unittest.TestCase):
    def setUp(self) -> None:
        self.qa = QaApp()
        self.context = self.qa.app.app_context()
        self.context.push()
        self.admin = create_local_user(ADMIN, PASSWORD)
        self.admin.is_admin = True
        self.customer = create_local_user(CUSTOMER, PASSWORD)
        db.session.commit()

    def tearDown(self) -> None:
        self.context.pop()
        self.qa.close()

    def browser(self, user: Usuario | None):
        g.pop("_login_user", None)

        return self.qa.visitor(user_id=user.id if user else None)

    def change_plan(self, user: Usuario, change: str, target_id: int | None = None):
        return self.browser(user).post(
            f"/admin/usuarios/{target_id or self.customer.id}/plano",
            data=with_csrf({"plano": change}),
        )

    def pay(self, team_seats: int | None = None) -> None:
        now = utc_now()
        db.session.add(
            BillingCheckout(
                id="checkout",
                user_id=self.customer.id,
                billing_cycle="monthly",
                amount=Decimal("25.90"),
                team_seats=team_seats,
            )
        )
        db.session.add(
            BillingPayment(
                provider_payment_id="1",
                checkout_id="checkout",
                user_id=self.customer.id,
                status="approved",
                amount=Decimal("25.90"),
                approved_at=now,
                period_start=now,
                period_end=now + timedelta(days=30),
            )
        )
        db.session.commit()

    def test_only_admins_open_the_page(self) -> None:
        self.assertEqual(302, self.browser(None).get("/admin").status_code)
        self.assertEqual(404, self.browser(self.customer).get("/admin").status_code)
        self.assertEqual(200, self.browser(self.admin).get("/admin").status_code)

    def test_customers_cannot_change_plans(self) -> None:
        self.assertEqual(404, self.change_plan(self.customer, "pro_sem_prazo").status_code)
        self.assertFalse(is_pro_user(self.customer))

    def test_plan_change_requires_csrf(self) -> None:
        response = self.browser(self.admin).post(
            f"/admin/usuarios/{self.customer.id}/plano",
            data={"plano": "pro_sem_prazo"},
        )

        self.assertGreaterEqual(response.status_code, 400)
        self.assertFalse(is_pro_user(self.customer))

    def test_menu_shows_the_link_only_to_admins(self) -> None:
        self.assertIn(b'href="/admin"', self.browser(self.admin).get("/").data)
        self.assertNotIn(b'href="/admin"', self.browser(self.customer).get("/").data)
        self.assertNotIn(b'href="/admin"', self.browser(None).get("/").data)

    def test_admin_gives_and_takes_pro(self) -> None:
        self.assertEqual(302, self.change_plan(self.admin, "pro_30_dias").status_code)
        db.session.refresh(self.customer)
        days_left = as_utc(self.customer.pro_until) - utc_now()
        self.assertAlmostEqual(30, days_left / timedelta(days=1), places=2)

        self.change_plan(self.admin, "pro_sem_prazo")
        db.session.refresh(self.customer)
        self.assertTrue(has_unlimited_pro(self.customer))

        self.change_plan(self.admin, "free")
        db.session.refresh(self.customer)
        self.assertFalse(is_pro_user(self.customer))

    def test_unknown_plan_or_account_is_refused(self) -> None:
        self.assertEqual(400, self.change_plan(self.admin, "outro").status_code)
        self.assertEqual(404, self.change_plan(self.admin, "free", target_id=999).status_code)

    def test_paid_period_is_not_changed_by_hand(self) -> None:
        self.pay()
        self.customer.plano = "pro"
        self.customer.pro_until = utc_now() + timedelta(days=30)
        db.session.commit()

        self.change_plan(self.admin, "free")
        db.session.refresh(self.customer)

        self.assertTrue(is_pro_user(self.customer))

    def test_summary_and_list_show_real_numbers(self) -> None:
        self.pay(team_seats=3)
        db.session.add(
            Team(
                owner_id=self.customer.id,
                seats=3,
                paid_until=utc_now() + timedelta(days=30),
            )
        )
        for number, status in enumerate(("done", "failed")):
            db.session.add(
                ConversionAuditLog(
                    job_id=str(number),
                    user_id=self.customer.id,
                    tool_name="pdf_to_docx",
                    status=status,
                )
            )
        db.session.commit()

        summary = build_summary()
        row = list_users("ANA@", 1).rows[0]
        page = self.browser(self.admin).get("/admin").get_data(as_text=True)

        self.assertEqual((2, 1, 2, 1), (summary.users, summary.pro_users, summary.conversions, summary.failed_conversions))
        self.assertEqual(Decimal("25.90"), summary.revenue)
        self.assertEqual((CUSTOMER, 2), (row.user.email, row.conversions))
        self.assertTrue(row.plan_label.startswith("PRO Equipe até"))
        self.assertIn("R$ 25,90", page)
        self.assertIn("pdf to docx", page)

    def test_search_treats_wildcards_as_text_and_pages(self) -> None:
        db.session.add_all(Usuario(email=f"p{number}@example.com") for number in range(USERS_PER_PAGE))
        db.session.commit()

        self.assertEqual(0, list_users("%", 1).total)
        self.assertEqual((USERS_PER_PAGE, 2), (len(list_users("", 1).rows), list_users("", 1).next))
        self.assertEqual(2, len(list_users("", 2).rows))

    def test_command_gives_and_takes_admin(self) -> None:
        runner = self.qa.app.test_cli_runner()

        self.assertEqual(0, runner.invoke(args=["set-admin", CUSTOMER]).exit_code)
        self.assertTrue(db.session.get(Usuario, self.customer.id, populate_existing=True).is_admin)

        runner.invoke(args=["set-admin", CUSTOMER, "--remover"])
        self.assertFalse(db.session.get(Usuario, self.customer.id, populate_existing=True).is_admin)
        self.assertNotEqual(0, runner.invoke(args=["set-admin", "ninguem@example.com"]).exit_code)


if __name__ == "__main__":
    unittest.main()
