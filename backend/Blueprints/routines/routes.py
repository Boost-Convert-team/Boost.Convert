from flask import Blueprint, abort, flash, redirect, render_template, request, url_for
from flask.typing import ResponseReturnValue
from flask_login import current_user, login_required

from Blueprints.billing.routes import BILLING_FLASH
from Blueprints.handlers.conversion_handlers import handle_conversion, handle_pro_only_refusal
from Blueprints.main.home import find_tool_by_slug
from Blueprints.main.smart_drop import format_conversion_label
from Blueprints.routines.routine_service import (
    RoutineError,
    RoutinePlanError,
    create_routine,
    delete_routine,
    find_routine,
    get_routine_limits,
    list_routines,
    needs_pro,
    update_routine,
)
from Blueprints.services.access.access_service import is_pro_user
from Blueprints.services.convertions_services.conversion_rules.conversion_options import (
    REQUIRED_OPTIONS,
    get_displayed_conversion_options,
)
from Blueprints.services.convertions_services.documents.pdf_preparation import PREPARABLE_EXTENSIONS
from Blueprints.services.convertions_services.documents.saved_routine_service import convert_saved_routine
from Blueprints.services.convertions_services.runtime.routine_steps import ROUTINE_STEPS_BY_SLUG
from models import SavedRoutine


ROUTINE_TOOL_NAME = "saved_routine"
ROUTINE_ACCEPT = ",".join(f".{extension}" for extension in PREPARABLE_EXTENSIONS)
PLAN_LIMIT_FLASH = "plan_limit"

routines_bp = Blueprint("routines", __name__)


@routines_bp.get("/rotinas")
@login_required
def overview() -> ResponseReturnValue:
    routines = list_routines(current_user)
    limits = get_routine_limits(current_user)

    return render_template(
        "rotinas.html",
        routines=routines,
        step_names=get_step_names(),
        limits=limits,
        can_create=len(routines) < limits.routines,
        is_pro=is_pro_user(current_user),
    )


@routines_bp.route("/rotinas/nova", methods=["GET", "POST"])
@login_required
def create() -> ResponseReturnValue:
    if request.method == "GET":
        return render_editor(None)

    try:
        routine = create_routine(current_user, request.form)
    except RoutineError as error:
        return refuse(error, url_for("routines.create"))

    return redirect(url_for("routines.run", routine_id=routine.id))


@routines_bp.route("/rotinas/<routine_id>/editar", methods=["GET", "POST"])
@login_required
def edit(routine_id: str) -> ResponseReturnValue:
    routine = get_routine_or_404(routine_id)

    if request.method == "GET":
        return render_editor(routine)

    try:
        update_routine(current_user, routine, request.form)
    except RoutineError as error:
        return refuse(error, url_for("routines.edit", routine_id=routine_id))

    return redirect(url_for("routines.run", routine_id=routine_id))


@routines_bp.post("/rotinas/<routine_id>/excluir")
@login_required
def delete(routine_id: str) -> ResponseReturnValue:
    delete_routine(get_routine_or_404(routine_id))
    flash("Rotina excluída.", BILLING_FLASH)

    return redirect(url_for("routines.overview"))


@routines_bp.get("/rotinas/<routine_id>")
@login_required
def run(routine_id: str) -> ResponseReturnValue:
    return render_template(
        "rotina.html",
        routine=get_routine_or_404(routine_id),
        step_names=get_step_names(),
        accept=ROUTINE_ACCEPT,
    )


@routines_bp.post("/convert/rotina/<routine_id>")
@login_required
def convert(routine_id: str) -> ResponseReturnValue:
    routine = get_routine_or_404(routine_id)

    if needs_pro(routine.steps) and not is_pro_user(current_user):
        return handle_pro_only_refusal(ROUTINE_TOOL_NAME)

    return handle_conversion(
        allowed_extension=PREPARABLE_EXTENSIONS,
        convert_function=convert_saved_routine,
        output_extension="pdf",
        tool_name=ROUTINE_TOOL_NAME,
        extra_options={"steps": routine.steps},
    )


def render_editor(routine: SavedRoutine | None) -> ResponseReturnValue:
    return render_template(
        "rotina_editar.html",
        routine=routine,
        step_names=get_step_names(),
        step_options={
            slug: get_displayed_conversion_options(step.route)
            for slug, step in ROUTINE_STEPS_BY_SLUG.items()
        },
        pro_steps={slug for slug, step in ROUTINE_STEPS_BY_SLUG.items() if step.pro_only},
        required_options=REQUIRED_OPTIONS,
        limits=get_routine_limits(current_user),
        is_pro=is_pro_user(current_user),
    )


def get_step_names() -> dict[str, str]:
    return {slug: format_conversion_label(str(find_tool_by_slug(slug)["name"])) for slug in ROUTINE_STEPS_BY_SLUG}


def get_routine_or_404(routine_id: str) -> SavedRoutine:
    routine = find_routine(current_user, routine_id)

    if routine is None:
        abort(404)

    return routine


def refuse(error: RoutineError, retry_url: str) -> ResponseReturnValue:
    if isinstance(error, RoutinePlanError) and not is_pro_user(current_user):
        flash(str(error), PLAN_LIMIT_FLASH)
        return redirect(url_for("main.planos"))

    flash(str(error), BILLING_FLASH)

    return redirect(retry_url)
