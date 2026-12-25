from flask import Blueprint, Flask, abort, current_app, flash, redirect, request, url_for
from flask_login import current_user, login_required

from Blueprints.billing.billing_service import BillingService, PaymentOutcome
from Blueprints.billing.errors import BillingError, PaymentNotFoundError, PaymentUnavailableError
from Blueprints.billing.mercado_pago_client import WEBHOOK_PATH, MercadoPagoClient
from Blueprints.billing.plans import BillingCycle
from Blueprints.billing.renewal_notice import renewal_notice
from Blueprints.billing.settings import MercadoPagoSettings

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
    return {"renewal_notice": renewal_notice(current_user)}


def billing_settings() -> MercadoPagoSettings:
    return current_app.config[SETTINGS_KEY]


def billing_service() -> BillingService:
    return BillingService(billing_settings(), current_app.config[CLIENT_KEY])


@billing_bp.post("/planos/assinar/<cycle>")
@login_required
def start_checkout(cycle: str):
    if cycle not in {option.value for option in BillingCycle}:
        abort(404)

    if not billing_settings().enabled:
        flash("O pagamento online ainda não está disponível.", BILLING_FLASH)
        return redirect(url_for("main.planos"))

    try:
        checkout_url = billing_service().start_checkout(current_user, BillingCycle(cycle))
    except BillingError as error:
        flash(error.message, BILLING_FLASH)
        return redirect(url_for("main.planos"))

    return redirect(checkout_url, code=303)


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
    return redirect(url_for("home.conta"))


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
