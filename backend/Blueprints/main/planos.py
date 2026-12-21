from flask import Blueprint, current_app, render_template
from flask_login import current_user

from Blueprints.billing.plans import BillingCycle
from Blueprints.services.access.access_service import FREE_PLAN, PRO_PLAN, has_unlimited_pro, is_pro_user
from Blueprints.services.convertions_services.conversion_rules.conversion_limits import get_plan_limits

planos_bp = Blueprint("main", __name__)


CDC_WITHDRAWAL_DAYS = 7


def build_pricing_context() -> dict[str, object]:
    limits = get_plan_limits()
    settings = current_app.config["MERCADOPAGO"]
    offers = settings.offers()

    return {
        "free": limits[FREE_PLAN],
        "pro": limits[PRO_PLAN],
        "offers": offers,
        "pro_price": offers[BillingCycle.MONTHLY.value].price_label,
        "checkout_enabled": settings.enabled,
        "is_pro": is_pro_user(current_user),
        "has_unlimited_pro": has_unlimited_pro(current_user),
        "refund_days": CDC_WITHDRAWAL_DAYS,
    }


@planos_bp.route("/planos")
def planos():
    return render_template("planos.html", **build_pricing_context())
