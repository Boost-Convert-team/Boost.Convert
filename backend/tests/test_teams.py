import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import patch

from flask import g
from qa_seguranca_app import QaApp, with_csrf
from test_billing import SETTINGS, FakeMercadoPagoClient, mercado_pago_payment

from Blueprints.auth.authentication import create_local_user
from Blueprints.auth.mail_settings import MailSettings
from Blueprints.billing.billing_service import BillingService, PaymentOutcome
from Blueprints.billing.errors import CheckoutNotAllowedError
from Blueprints.billing.plans import BillingCycle
from Blueprints.billing.team_plans import extra_seats_offer, period_offer
from Blueprints.services.access.access_service import as_utc, has_unlimited_pro, is_pro_user
from Blueprints.teams.team_service import TeamError, accept_invitation, invite_people, remove_member
from extensions import db
from models import BillingCheckout, Team, TeamMember, Usuario, utc_now

NOW = datetime(2026, 12, 26, 12, 0, tzinfo=timezone.utc)
OWNER = "dono@example.com"
GUEST = "ana@example.com"
PASSWORD = "senha-segura"
MONTH = timedelta(days=31)


class TeamPriceTests(unittest.TestCase):
    def test_price_per_person_falls_with_the_team_size(self) -> None:
        prices = {seats: period_offer(seats, BillingCycle.MONTHLY, NOW).price for seats in (5, 20, 100)}

        self.assertEqual({5: Decimal("99.50"), 20: Decimal("318.00"), 100: Decimal("1190.00")}, prices)

    def test_a_year_charges_eight_months(self) -> None:
        self.assertEqual(Decimal("796.00"), period_offer(5, BillingCycle.ANNUAL, NOW).price)

    def test_extra_seats_cost_only_the_remaining_days(self) -> None:
        offer = extra_seats_offer(5, 2, NOW + timedelta(days=15), NOW)

        self.assertEqual(Decimal("19.90"), offer.price)

    def test_team_size_has_limits(self) -> None:
        for seats in (0, 2, 301):
            with self.subTest(seats=seats), self.assertRaises(CheckoutNotAllowedError):
                period_offer(seats, BillingCycle.MONTHLY, NOW)


class TeamTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.qa = QaApp()
        self.client = FakeMercadoPagoClient()
        self.qa.app.config["MERCADOPAGO"] = SETTINGS
        self.qa.app.config["MERCADOPAGO_CLIENT"] = self.client
        self.qa.app.config["MAIL"] = MailSettings(username="suporte@example.com", password="")
        self.context = self.qa.app.app_context()
        self.context.push()
        self.service = BillingService(SETTINGS, self.client)
        self.owner = create_local_user(OWNER, PASSWORD)
        self.guest = create_local_user(GUEST, PASSWORD)

    def tearDown(self) -> None:
        self.context.pop()
        self.qa.close()

    def browser(self, user: Usuario):
        g.pop("_login_user", None)

        return self.qa.visitor(user_id=user.id)

    def pay(self, payment_id: str = "1", now: datetime = NOW, status: str = "approved") -> PaymentOutcome:
        checkout_id, offer = self.client.created[-1]
        payment = mercado_pago_payment(
            id=payment_id,
            external_reference=checkout_id,
            amount=offer.price,
            status=status,
        )

        return self.service.apply(payment, db.session.get(BillingCheckout, checkout_id), now)

    def buy_team(self, seats: int = 5, now: datetime = NOW, payment_id: str = "1") -> Team:
        self.service.start_team_checkout(self.owner, seats, BillingCycle.MONTHLY, now)
        self.pay(payment_id, now)

        return Team.query.one()

    def add_active_team(self, seats: int = 3) -> Team:
        team = Team(owner_id=self.owner.id, seats=seats, paid_until=utc_now() + timedelta(days=20))
        db.session.add(team)
        db.session.commit()

        return team


class TeamPaymentTests(TeamTestCase):
    def test_payment_opens_the_team_without_touching_the_personal_plan(self) -> None:
        team = self.buy_team()

        self.assertEqual((5, NOW + MONTH), (team.seats, as_utc(team.paid_until)))
        self.assertTrue(is_pro_user(self.owner, NOW))
        self.assertFalse(is_pro_user(self.owner, NOW + MONTH))
        self.assertFalse(has_unlimited_pro(self.owner))
        self.assertIsNone(self.owner.pro_until)

    def test_same_payment_counts_once(self) -> None:
        self.buy_team()
        self.pay("1")

        self.assertEqual(NOW + MONTH, as_utc(Team.query.one().paid_until))

    def test_renewal_adds_to_the_remaining_time(self) -> None:
        self.buy_team()
        team = self.buy_team(payment_id="2")

        self.assertEqual((5, NOW + 2 * MONTH), (team.seats, as_utc(team.paid_until)))

    def test_active_team_renews_with_the_same_seats(self) -> None:
        self.buy_team()

        with self.assertRaises(CheckoutNotAllowedError):
            self.service.start_team_checkout(self.owner, 3, BillingCycle.MONTHLY, NOW)

    def test_extra_seats_keep_the_end_date(self) -> None:
        self.buy_team()
        later = NOW + timedelta(days=10)
        self.service.start_extra_seats_checkout(self.owner, 3, later)
        self.pay("2", later)
        team = Team.query.one()

        self.assertEqual((8, NOW + MONTH), (team.seats, as_utc(team.paid_until)))

    def test_cheap_extra_seats_paid_after_a_renewal_do_not_win_a_free_month(self) -> None:
        self.buy_team(10)
        last_day = NOW + MONTH - timedelta(days=1)
        self.service.start_extra_seats_checkout(self.owner, 90, last_day)
        extra_checkout = self.client.created[-1]
        self.buy_team(10, last_day, "2")
        self.client.created.append(extra_checkout)
        self.pay("3", last_day)
        team = Team.query.one()

        self.assertEqual(100, team.seats)
        self.assertLess(as_utc(team.paid_until), last_day + timedelta(days=5))

    def test_refund_ends_the_team(self) -> None:
        self.buy_team()
        self.assertEqual(PaymentOutcome.REVERSED, self.pay("1", NOW, status="refunded"))

        self.assertFalse(is_pro_user(self.owner, NOW))

    def test_refund_of_extra_seats_keeps_the_team(self) -> None:
        self.buy_team()
        self.service.start_extra_seats_checkout(self.owner, 3, NOW)
        self.pay("2")
        self.pay("2", status="refunded")
        team = Team.query.one()

        self.assertEqual((5, NOW + MONTH), (team.seats, as_utc(team.paid_until)))

    def test_checkout_routes_send_to_mercado_pago(self) -> None:
        browser = self.browser(self.owner)
        response = browser.post("/planos/equipe", data=with_csrf({"seats": "5", "cycle": "anual"}))

        self.assertEqual(303, response.status_code)
        self.assertEqual(Decimal("796.00"), self.client.created[-1][1].price)

        for seats in ("", "-1", "abc", "2", "²"):
            with self.subTest(seats=seats):
                refused = browser.post("/planos/equipe", data=with_csrf({"seats": seats, "cycle": "mensal"}))
                self.assertEqual(302, refused.status_code)

        self.assertEqual(1, len(self.client.created))


class TeamInvitationTests(TeamTestCase):
    def test_invited_person_gets_pro_and_loses_it_when_removed(self) -> None:
        self.add_active_team()
        member = invite_people(self.owner, GUEST)[0]
        self.assertFalse(is_pro_user(self.guest))

        accept_invitation(self.guest, member.id)
        self.assertTrue(is_pro_user(self.guest))

        remove_member(member)
        self.assertFalse(is_pro_user(self.guest))

    def test_invites_stop_at_the_paid_seats(self) -> None:
        self.add_active_team(3)
        invite_people(self.owner, "a@example.com; b@example.com")

        with self.assertRaises(TeamError):
            invite_people(self.owner, "c@example.com")

        self.assertEqual(2, TeamMember.query.count())

    def test_invite_works_only_for_the_invited_email(self) -> None:
        self.add_active_team()
        member = invite_people(self.owner, "outra@example.com")[0]

        with self.assertRaises(TeamError):
            accept_invitation(self.guest, member.id)

    def test_expired_team_neither_invites_nor_accepts(self) -> None:
        team = self.add_active_team()
        member = invite_people(self.owner, GUEST)[0]
        team.paid_until = utc_now() - timedelta(days=1)
        db.session.commit()

        with self.assertRaises(TeamError):
            invite_people(self.owner, "b@example.com")

        with self.assertRaises(TeamError):
            accept_invitation(self.guest, member.id)

    def test_new_person_signs_up_and_returns_to_the_invite(self) -> None:
        self.add_active_team()
        member = invite_people(self.owner, "nova@example.com")[0]
        path = f"/equipe/convite/{member.id}"
        browser = self.qa.visitor()

        self.assertIn(OWNER, browser.get(path).get_data(as_text=True))

        response = browser.post(
            "/registrar",
            data=with_csrf({"nomeForm": "nova@example.com", "senhaForm": PASSWORD}),
        )
        self.assertEqual(path, response.location)

        with browser.session_transaction() as session:
            session["_boost_csrf_token"] = with_csrf()["_csrf_token"]

        browser.post(path, data=with_csrf())
        self.assertTrue(is_pro_user(Usuario.query.filter_by(email="nova@example.com").one()))

    def test_only_the_owner_removes_people(self) -> None:
        self.add_active_team()
        member = invite_people(self.owner, "b@example.com")[0]
        response = self.browser(self.guest).post(
            f"/equipe/pessoas/{member.id}/remover",
            data=with_csrf(),
        )

        self.assertEqual(404, response.status_code)
        self.assertEqual(1, TeamMember.query.count())

    def test_invite_goes_by_email_when_mail_is_on(self) -> None:
        self.add_active_team()
        self.qa.app.config["MAIL"] = MailSettings(username="suporte@example.com", password="x")
        browser = self.browser(self.owner)

        with patch("Blueprints.teams.routes.send_in_background") as send:
            browser.post("/equipe/convites", data=with_csrf({"emails": f"{GUEST}, b@example.com"}))

        messages = send.call_args.args[1:]
        self.assertEqual([GUEST, "b@example.com"], [message["To"] for message in messages])
        self.assertIn("/equipe/convite/", messages[0].get_content())

    def test_pages_open_for_owner_member_and_stranger(self) -> None:
        self.add_active_team()
        browser = self.browser(self.owner)
        browser.post("/equipe/convites", data=with_csrf({"emails": GUEST}))
        member = TeamMember.query.one()

        self.assertIn("Convite pendente", browser.get("/equipe").get_data(as_text=True))
        self.assertIn("Ver minha equipe", browser.get("/planos").get_data(as_text=True))
        self.assertIn("Ver minha equipe", browser.get("/conta").get_data(as_text=True))

        guest_browser = self.browser(self.guest)
        self.assertEqual("/planos#equipe", guest_browser.get("/equipe").location)

        accept_invitation(self.guest, member.id)
        self.assertIn(OWNER, guest_browser.get("/equipe").get_data(as_text=True))
        self.assertEqual(404, guest_browser.get("/equipe/convite/nao-existe").status_code)


if __name__ == "__main__":
    unittest.main()
