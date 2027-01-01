from collections.abc import Mapping
from dataclasses import dataclass

from werkzeug.datastructures import MultiDict

from Blueprints.services.access.access_service import FREE_PLAN, PRO_PLAN, is_pro_user
from Blueprints.services.convertions_services.conversion_rules.conversion_options import (
    REQUIRED_OPTIONS,
    get_conversion_options,
    sanitize_conversion_options,
)
from Blueprints.services.convertions_services.runtime.routine_steps import ROUTINE_STEPS_BY_SLUG, RoutineStep
from extensions import db
from models import SavedRoutine, Usuario


MAX_NAME_LENGTH = 80


class RoutineError(ValueError):
    pass


class RoutinePlanError(RoutineError):
    pass


@dataclass(frozen=True)
class RoutineLimits:
    routines: int
    steps: int


ROUTINE_LIMITS = {
    FREE_PLAN: RoutineLimits(routines=1, steps=3),
    PRO_PLAN: RoutineLimits(routines=20, steps=8),
}


def get_routine_limits(user: Usuario) -> RoutineLimits:
    return ROUTINE_LIMITS[PRO_PLAN if is_pro_user(user) else FREE_PLAN]


def list_routines(user: Usuario) -> list[SavedRoutine]:
    return SavedRoutine.query.filter_by(user_id=user.id).order_by(SavedRoutine.created_at).all()


def find_routine(user: Usuario, routine_id: str) -> SavedRoutine | None:
    return SavedRoutine.query.filter_by(id=routine_id, user_id=user.id).one_or_none()


def create_routine(user: Usuario, form: MultiDict) -> SavedRoutine:
    lock_account(user)

    if len(list_routines(user)) >= get_routine_limits(user).routines:
        raise RoutinePlanError("Você chegou ao limite de rotinas do seu plano.")

    routine = SavedRoutine(
        user_id=user.id,
        name=read_name(form),
        steps=read_steps(user, form),
    )
    db.session.add(routine)
    db.session.commit()

    return routine


def update_routine(user: Usuario, routine: SavedRoutine, form: MultiDict) -> None:
    name = read_name(form)
    steps = read_steps(user, form)

    routine.name = name
    routine.steps = steps
    db.session.commit()


def delete_routine(routine: SavedRoutine) -> None:
    db.session.delete(routine)
    db.session.commit()


def lock_account(user: Usuario) -> None:
    db.session.query(Usuario.id).filter_by(id=user.id).with_for_update().one()


def read_name(form: Mapping[str, str]) -> str:
    name = " ".join(form.get("name", "").replace("\x00", "").split())[:MAX_NAME_LENGTH]

    if not name:
        raise RoutineError("Dê um nome para a rotina.")

    return name


def read_steps(user: Usuario, form: MultiDict) -> list[dict[str, object]]:
    keys = form.getlist("step_key")
    limits = get_routine_limits(user)

    if not keys:
        raise RoutineError("Adicione pelo menos um passo na rotina.")

    if len(keys) > limits.steps:
        raise RoutinePlanError(f"O seu plano aceita até {limits.steps} passos por rotina.")

    steps = [read_step(form, key, position) for position, key in enumerate(keys, start=1)]

    if needs_pro(steps) and not is_pro_user(user):
        raise RoutinePlanError("O OCR em rotinas é exclusivo do plano PRO.")

    return steps


def read_step(form: MultiDict, key: str, position: int) -> dict[str, object]:
    routine_step = ROUTINE_STEPS_BY_SLUG.get(form.get(f"{key}.tool", ""))

    if routine_step is None:
        raise RoutineError("Escolha os passos da lista e tente de novo.")

    submitted_options = read_submitted_options(form, key, routine_step)
    options = sanitize_conversion_options(routine_step.route, submitted_options)

    if any(name in REQUIRED_OPTIONS and not str(value).strip() for name, value in options.items()):
        raise RoutineError(f"Preencha as opções do passo {position}.")

    return {"tool": routine_step.slug, "options": options}


def read_submitted_options(form: MultiDict, key: str, routine_step: RoutineStep) -> dict[str, str]:
    names = [str(option["name"]) for option in get_conversion_options(routine_step.route)]

    return {name: form[f"{key}.{name}"] for name in names if f"{key}.{name}" in form}


def needs_pro(steps: list[dict[str, object]]) -> bool:
    return any(is_pro_step(str(step["tool"])) for step in steps)


def is_pro_step(slug: str) -> bool:
    routine_step = ROUTINE_STEPS_BY_SLUG.get(slug)

    return routine_step is not None and routine_step.pro_only
