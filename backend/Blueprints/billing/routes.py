from flask import (
    Blueprint,
    Flask,
    abort,
    current_app,
    flash,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)
from flask_login import current_user, login_required

from Blueprints.billing.billing_service import BillingService, PaymentOutcome
from Blueprints.billing.errors import BillingError, PaymentNotFoundError, PaymentUnavailableError
from Blueprints.billing.mercado_pago_client import WEBHOOK_PATH, MercadoPagoClient
from Blueprints.billing.plans import BillingCycle
from Blueprints.billing.renewal_notice import renewal_notice
from Blueprints.billing.settings import MercadoPagoSettings
from Blueprints.services.access.access_service import brazil_date_label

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

CHECKOUT_CLOSED_MESSAGE = "O pagamento online ainda não está disponível."
PIX_EXPIRED_MESSAGE = "Este código Pix não vale mais. Escolha o plano para gerar outro."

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
    billing_cycle = requested_cycle(cycle)

    if not billing_settings().enabled:
        return back_to_plans(CHECKOUT_CLOSED_MESSAGE)

    try:
        checkout_url = billing_service().start_checkout(current_user, billing_cycle)
    except BillingError as error:
        return back_to_plans(error.message)

    return redirect(checkout_url, code=303)


@billing_bp.post("/planos/pix/<cycle>")
@login_required
def start_pix(cycle: str):
    billing_cycle = requested_cycle(cycle)

    if not billing_settings().enabled:
        return back_to_plans(CHECKOUT_CLOSED_MESSAGE)

    try:
        payment_id = billing_service().start_pix(current_user, billing_cycle)
    except BillingError as error:
        return back_to_plans(error.message)

    return redirect(url_for("billing.pix_page", payment_id=payment_id), code=303)


@billing_bp.get("/planos/pix/<int:payment_id>")
@login_required
def pix_page(payment_id: int):
    try:
        checkout = billing_service().pix_checkout(current_user, str(payment_id))
    except BillingError as error:
        return back_to_plans(error.message)

    if checkout.outcome is PaymentOutcome.REJECTED:
        return back_to_plans(PIX_EXPIRED_MESSAGE)

    if checkout.outcome is not PaymentOutcome.WAITING or checkout.payment.pix is None:
        flash(OUTCOME_MESSAGES[checkout.outcome], BILLING_FLASH)
        return redirect(url_for("home.conta"))

    pix = checkout.payment.pix

    return render_template(
        "pix.html",
        offer=checkout.offer,
        pix=pix,
        payment_id=payment_id,
        valid_until=brazil_date_label(pix.expires_at, "%H:%M") if pix.expires_at else None,
        receiver_name=billing_settings().receiver_name,
    )


@billing_bp.get("/planos/pix/<int:payment_id>/status")
@login_required
def pix_status(payment_id: int):
    try:
        outcome = billing_service().confirm(current_user, str(payment_id))
    except PaymentNotFoundError:
        abort(404)
    except PaymentUnavailableError:
        outcome = PaymentOutcome.WAITING

    return jsonify(waiting=outcome is PaymentOutcome.WAITING)


@billing_bp.get("/planos/pagamento")
@login_required
def payment_return():
    payment_id = request.args.get("payment_id") or request.args.get("collection_id")

    if not payment_id or payment_id == "null":
        return back_to_plans("Pagamento não concluído. Você pode tentar de novo quando quiser.")

    try:
        outcome = billing_service().confirm(current_user, payment_id)
    except BillingError as error:
        return back_to_plans(error.message)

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


def requested_cycle(cycle: str) -> BillingCycle:
    try:
        return BillingCycle(cycle)
    except ValueError:
        abort(404)


def back_to_plans(message: str):
    flash(message, BILLING_FLASH)

    return redirect(url_for("main.planos"))


def notified_payment_id() -> str | None:
    args = request.args

    if args.get("type") == PAYMENT_TOPIC and args.get("data.id"):
        return args["data.id"]

    if args.get("topic") == PAYMENT_TOPIC and args.get("id"):
        return args["id"]

    notification = request.get_json(silent=True) or {}

    if notification.get("type") != PAYMENT_TOPIC:
        return None

    payment_id = (notification.get("data") or {}).get("id")

    return str(payment_id) if payment_id else None
