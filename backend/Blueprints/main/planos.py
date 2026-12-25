from flask import Blueprint, current_app, render_template
from flask_login import current_user

from Blueprints.billing.plans import BillingCycle
from Blueprints.main.seo_helpers import (
    breadcrumb_schema,
    build_seo,
    free_offer_schema,
    pro_offer_schema,
    public_url,
    web_application_schema,
)
from Blueprints.main.upload_requests import is_upload_request
from Blueprints.services.access.access_service import FREE_PLAN, PRO_PLAN, has_unlimited_pro, is_pro_user
from Blueprints.services.convertions_services.conversion_rules.conversion_limits import get_plan_limits

planos_bp = Blueprint("main", __name__)


CDC_WITHDRAWAL_DAYS = 7
PLANOS_PATH = "/planos"
PLANOS_TITLE = "Planos BoostConvert | Free e PRO para converter arquivos"
PLANOS_DESCRIPTION = (
    "Compare o Free e o BoostConvert PRO: mais conversões, arquivos maiores e mais PDFs "
    "por envio. PRO por Pix ou cartão, sem renovação automática."
)


def build_plan_offer_schemas() -> list[dict[str, object]]:
    offers = current_app.config["MERCADOPAGO"].offers().values()
    pro_offers = [
        pro_offer_schema(
            name=offer.title,
            price=offer.price,
            months=offer.months,
        )
        for offer in offers
    ]

    return [free_offer_schema(), *pro_offers]


def build_planos_seo() -> dict[str, object]:
    breadcrumbs = [
        {"name": "Início", "url": public_url("/")},
        {"name": "Planos", "url": public_url(PLANOS_PATH)},
    ]
    seo = build_seo(
        title=PLANOS_TITLE,
        meta_description=PLANOS_DESCRIPTION,
        path=PLANOS_PATH,
        h1="Planos BoostConvert",
    )
    seo["schemas"] = [
        web_application_schema(
            {**seo, "h1": "BoostConvert"},
            offers=build_plan_offer_schemas(),
        ),
        breadcrumb_schema(breadcrumbs),
    ]

    return seo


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
    if is_upload_request():
        return "", 204

    return render_template(
        "planos.html",
        seo=build_planos_seo(),
        **build_pricing_context(),
    )
