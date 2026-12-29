from collections.abc import Callable

from flask import Blueprint, Flask, abort, current_app, flash, jsonify, redirect, request, url_for
from flask_login import current_user, login_required

from Blueprints.billing.billing_service import (
    BillingService,
    PaymentOutcome,
    StartedCheckout,
    find_own_checkout,
    find_payment,
    is_paid,
)
from Blueprints.billing.errors import BillingError, PaymentNotFoundError, PaymentUnavailableError
from Blueprints.billing.mercado_pago_client import WEBHOOK_PATH, MercadoPagoClient
from Blueprints.billing.plans import BillingCycle
from Blueprints.billing.renewal_notice import RenewalNotice, renewal_notice, team_renewal_notice
from Blueprints.billing.settings import MercadoPagoSettings
from Blueprints.billing.team_plans import read_seats
from Blueprints.billing.team_time import find_owned_team
from Blueprints.services.access.access_service import has_team_access
from models import BillingCheckout

BILLING_FLASH = "billing"
SETTINGS_KEY = "MERCADOPAGO"
CLIENT_KEY = "MERCADOPAGO_CLIENT"
PAYMENT_TOPIC = "payment"

OUTCOME_MESSAGES = {
    PaymentOutcome.APPROVED: "Pagamento aprovado! Seu BoostConvert PRO já está ativo.",
    PaymentOutcome.WAITING: "Pagamento em análise. O PRO é liberado assim que o Mercado Pago confirmar.",
    PaymentOutcome.REJECTED: "O pagamento não foi aprovado. Você pode tentar de novo pelos planos.",
    PaymentOutcome.REVERSED: "Este pagamento foi estornado.",
    PaymentOutcome.IGNORED: "Não conseguimos confirmar este pagamento. Fale com o suporte.",
}

billing_bp = Blueprint("billing", __name__)


def init_billing(app: Flask) -> None:
    settings = app.config[SETTINGS_KEY]
    settings.validate()

    app.config.setdefault(CLIENT_KEY, MercadoPagoClient(settings))
    app.register_blueprint(billing_bp)
    app.context_processor(inject_renewal_notice)


def inject_renewal_notice() -> dict[str, object]:
    return {"renewal_notice": find_renewal_notice(current_user)}


def find_renewal_notice(user) -> RenewalNotice | None:
    team = find_owned_team(user)

    if team is not None:
        return team_renewal_notice(team)

    if has_team_access(user):
        return None

    return renewal_notice(user)


def billing_settings() -> MercadoPagoSettings:
    return current_app.config[SETTINGS_KEY]


def billing_service() -> BillingService:
    return BillingService(billing_settings(), current_app.config[CLIENT_KEY])


@billing_bp.post("/planos/assinar/<cycle>")
@login_required
def start_checkout(cycle: str):
    if cycle not in {option.value for option in BillingCycle}:
        abort(404)

    return redirect_to_checkout(
        lambda: billing_service().start_checkout(current_user, BillingCycle(cycle)),
        error_endpoint="main.planos",
    )


@billing_bp.post("/planos/equipe")
@login_required
def start_team_checkout():
    cycle = request.form.get("cycle", "")

    if cycle not in {option.value for option in BillingCycle}:
        abort(400)

    return redirect_to_checkout(
        lambda: billing_service().start_team_checkout(
            current_user,
            read_seats(request.form.get("seats")),
            BillingCycle(cycle),
        ),
        error_endpoint="teams.overview" if find_owned_team(current_user) else "main.planos",
    )


def redirect_to_checkout(start: Callable[[], StartedCheckout], error_endpoint: str):
    if not billing_settings().enabled:
        return refuse_checkout("O pagamento online ainda não está disponível.", error_endpoint)

    try:
        checkout = start()
    except BillingError as error:
        return refuse_checkout(error.message, error_endpoint)

    if opens_in_new_tab():
        return jsonify(
            checkoutUrl=checkout.url,
            statusUrl=url_for("billing.checkout_status", checkout_id=checkout.id),
        )

    return redirect(checkout.url, code=303)


def refuse_checkout(message: str, error_endpoint: str):
    if opens_in_new_tab():
        return "", 409

    flash(message, BILLING_FLASH)
    return redirect(url_for(error_endpoint))


def opens_in_new_tab() -> bool:
    return request.accept_mimetypes.best == "application/json"


@billing_bp.get("/planos/pagamento/<checkout_id>/situacao")
@login_required
def checkout_status(checkout_id: str):
    checkout = find_own_checkout(current_user, checkout_id)

    if checkout is None:
        abort(404)

    response = jsonify(
        paid=is_paid(checkout),
        nextUrl=url_for("billing.checkout_finished", checkout_id=checkout.id),
    )
    response.headers["Cache-Control"] = "no-store"

    return response


@billing_bp.get("/planos/pagamento/<checkout_id>/concluido")
@login_required
def checkout_finished(checkout_id: str):
    checkout = find_own_checkout(current_user, checkout_id)

    if checkout is None or not is_paid(checkout):
        return redirect(url_for("main.planos"))

    flash(OUTCOME_MESSAGES[PaymentOutcome.APPROVED], BILLING_FLASH)
    return redirect(paid_page_url(checkout))


def paid_page_url(checkout: BillingCheckout) -> str:
    return url_for("teams.overview" if checkout.team_seats is not None else "home.conta")


@billing_bp.get("/planos/pagamento")
@login_required
def payment_return():
    payment_id = request.args.get("payment_id") or request.args.get("collection_id")

    if not payment_id or payment_id == "null":
        flash("Pagamento não concluído. Você pode tentar de novo quando quiser.", BILLING_FLASH)
        return redirect(url_for("main.planos"))

    try:
        outcome = billing_service().confirm(current_user, payment_id)
    except BillingError as error:
        flash(error.message, BILLING_FLASH)
        return redirect(url_for("main.planos"))

    flash(OUTCOME_MESSAGES[outcome], BILLING_FLASH)
    return redirect(url_for("teams.overview" if is_team_payment(payment_id) else "home.conta"))


def is_team_payment(payment_id: str) -> bool:
    payment = find_payment(payment_id)

    return payment is not None and payment.checkout.team_seats is not None


@billing_bp.post(WEBHOOK_PATH)
def mercado_pago_webhook():
    if not billing_settings().enabled:
        abort(404)

    payment_id = notified_payment_id()

    if payment_id is None:
        return "", 200

    try:
        billing_service().receive_notification(payment_id)
    except PaymentNotFoundError:
        return "", 200
    except PaymentUnavailableError:
        return "", 503

    return "", 200


def notified_payment_id() -> str | None:
    args = request.args

    if args.get("type") == PAYMENT_TOPIC and args.get("data.id"):
        return args["data.id"]

    if args.get("topic") == PAYMENT_TOPIC and args.get("id"):
        return args["id"]

    notification = request.get_json(silent=True)

    if not isinstance(notification, dict) or notification.get("type") != PAYMENT_TOPIC:
        return None

    data = notification.get("data")
    payment_id = data.get("id") if isinstance(data, dict) else None

    return str(payment_id) if payment_id else None
