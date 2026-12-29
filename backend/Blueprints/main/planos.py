from flask import Blueprint, current_app, render_template
from flask_login import current_user

from Blueprints.billing.plans import BillingCycle, format_brl
from Blueprints.billing.team_plans import (
    MAX_TEAM_SEATS,
    MIN_TEAM_SEATS,
    suggested_team_quote,
    team_pricing_data,
)
from Blueprints.main.seo_helpers import (
    breadcrumb_schema,
    build_seo,
    free_offer_schema,
    pro_offer_schema,
    public_url,
    web_application_schema,
)
from Blueprints.main.upload_requests import is_upload_request
from Blueprints.services.access.access_service import FREE_PLAN, PRO_PLAN, has_personal_pro, has_unlimited_pro
from Blueprints.services.convertions_services.conversion_rules.conversion_limits import get_plan_limits
from Blueprints.billing.team_time import find_owned_team
from i18n.markers import translatable
from i18n.messages import translate

planos_bp = Blueprint("main", __name__)


CDC_WITHDRAWAL_DAYS = 7
PLANOS_PATH = "/planos"
PLANOS_TITLE = translatable("Planos BoostConvert | Free e PRO para converter arquivos")
PLANOS_DESCRIPTION = translatable(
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
        {"name": translate("Início"), "url": public_url("/")},
        {"name": translate("Planos"), "url": public_url(PLANOS_PATH)},
    ]
    seo = build_seo(
        title=translate(PLANOS_TITLE),
        meta_description=translate(PLANOS_DESCRIPTION),
        path=PLANOS_PATH,
        h1=translate("Planos BoostConvert"),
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
    monthly = offers[BillingCycle.MONTHLY.value]
    annual = offers[BillingCycle.ANNUAL.value]

    return {
        "free": limits[FREE_PLAN],
        "pro": limits[PRO_PLAN],
        "offers": offers,
        "pro_price": monthly.price_label,
        "annual_savings_label": format_brl(monthly.price * annual.months - annual.price),
        "checkout_enabled": settings.enabled,
        "has_personal_pro": has_personal_pro(current_user),
        "has_unlimited_pro": has_unlimited_pro(current_user),
        "team_quote": suggested_team_quote(),
        "team_pricing": team_pricing_data(),
        "team_min_seats": MIN_TEAM_SEATS,
        "team_max_seats": MAX_TEAM_SEATS,
        "owned_team": find_owned_team(current_user),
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
