from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, url_for
from flask.typing import ResponseReturnValue
from flask_login import current_user

from Blueprints.admin.admin_service import (
    PlanChange,
    PlanChangeError,
    build_summary,
    change_plan,
    list_users,
    recent_payments,
    top_tools,
)
from Blueprints.billing.routes import BILLING_FLASH
from Blueprints.services.access.access_service import brazil_date_label
from extensions import lm

SEARCH_MAX_LENGTH = 200
PLAN_CHANGE_MESSAGES = {
    PlanChange.PRO_30_DAYS: "{email} tem o PRO por 30 dias.",
    PlanChange.PRO_UNLIMITED: "{email} tem o PRO sem prazo.",
    PlanChange.FREE: "{email} voltou para o Free.",
}

admin_bp = Blueprint("admin", __name__, url_prefix="/admin")


@admin_bp.before_request
def require_admin() -> ResponseReturnValue | None:
    if not current_user.is_authenticated:
        return lm.unauthorized()

    if not current_user.is_admin:
        abort(404)

    return None


@admin_bp.get("")
def overview() -> ResponseReturnValue:
    search = read_search(request.args)

    return render_template(
        "admin.html",
        summary=build_summary(),
        tools=top_tools(),
        payments=recent_payments(),
        users=list_users(search, request.args.get("pagina", 1, type=int)),
        search=search,
        date_label=brazil_date_label,
        plan_changes=PlanChange,
    )


@admin_bp.post("/usuarios/<int:user_id>/plano")
def update_plan(user_id: int) -> ResponseReturnValue:
    change = read_plan_change(request.form.get("plano"))

    try:
        user = change_plan(user_id, change)
    except PlanChangeError as error:
        flash(str(error), BILLING_FLASH)
        return back_to_users()

    if user is None:
        abort(404)

    current_app.logger.warning(
        "Admin %s mudou o plano da conta %s para %s",
        current_user.id,
        user.id,
        change.value,
    )
    flash(PLAN_CHANGE_MESSAGES[change].format(email=user.email), BILLING_FLASH)

    return back_to_users()


def read_plan_change(value: str | None) -> PlanChange:
    try:
        return PlanChange(value)
    except ValueError:
        abort(400)


def read_search(values) -> str:
    return values.get("busca", "").replace("\x00", "").strip()[:SEARCH_MAX_LENGTH]


def back_to_users() -> ResponseReturnValue:
    return redirect(
        url_for(
            "admin.overview",
            busca=read_search(request.form) or None,
            pagina=request.form.get("pagina", 1, type=int),
        )
    )
