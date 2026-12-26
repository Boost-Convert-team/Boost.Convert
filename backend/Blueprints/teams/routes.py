from flask import Blueprint, abort, current_app, flash, redirect, render_template, request, session, url_for
from flask.typing import ResponseReturnValue
from flask_login import current_user, login_required

from Blueprints.auth.account_email import build_team_invite_email, send_in_background
from Blueprints.auth.authentication import PENDING_INVITE_KEY
from Blueprints.billing.routes import BILLING_FLASH, billing_service, billing_settings, redirect_to_checkout
from Blueprints.billing.team_plans import MAX_TEAM_SEATS, MIN_TEAM_SEATS, read_seats, team_pricing_data
from Blueprints.billing.team_time import find_owned_team, is_active, occupied_seats
from Blueprints.main.seo_helpers import public_url
from Blueprints.services.access.access_service import brazil_date_label, find_active_team
from Blueprints.teams.team_service import (
    TeamError,
    accept_invitation,
    find_invitation,
    find_team_member,
    invite_people,
    leave_team,
    remove_member,
)
from models import TeamMember

teams_bp = Blueprint("teams", __name__)


@teams_bp.get("/equipe")
@login_required
def overview() -> ResponseReturnValue:
    team = find_owned_team(current_user)

    if team is None:
        return render_membership()

    return render_template(
        "equipe.html",
        team=team,
        active=is_active(team),
        occupied=occupied_seats(team),
        paid_until_label=brazil_date_label(team.paid_until),
        mail_enabled=current_app.config["MAIL"].enabled,
        checkout_enabled=billing_settings().enabled,
        invite_url=invite_url,
        team_pricing=team_pricing_data(),
        min_seats=MIN_TEAM_SEATS,
        max_seats=MAX_TEAM_SEATS,
    )


def render_membership() -> ResponseReturnValue:
    team = find_active_team(current_user)

    if team is None:
        return redirect(url_for("main.planos", _anchor="equipe"))

    return render_template("equipe_membro.html", team=team)


@teams_bp.post("/equipe/vagas")
@login_required
def add_seats() -> ResponseReturnValue:
    return redirect_to_checkout(
        lambda: billing_service().start_extra_seats_checkout(
            current_user,
            read_seats(request.form.get("seats")),
        ),
        error_endpoint="teams.overview",
    )


@teams_bp.post("/equipe/convites")
@login_required
def invite() -> ResponseReturnValue:
    try:
        members = invite_people(current_user, request.form.get("emails", ""))
    except TeamError as error:
        return flash_on_team_page(error.message)

    return announce_invites(members)


@teams_bp.post("/equipe/pessoas/<member_id>/reenviar")
@login_required
def resend_invite(member_id: str) -> ResponseReturnValue:
    return announce_invites([get_member_or_404(member_id)])


@teams_bp.post("/equipe/pessoas/<member_id>/remover")
@login_required
def remove_person(member_id: str) -> ResponseReturnValue:
    member = get_member_or_404(member_id)
    email = member.email
    remove_member(member)

    return flash_on_team_page(f"{email} saiu da equipe. A vaga está livre.")


@teams_bp.post("/equipe/sair")
@login_required
def leave() -> ResponseReturnValue:
    leave_team(current_user)
    flash("Você saiu da equipe.", BILLING_FLASH)

    return redirect(url_for("home.conta"))


@teams_bp.get("/equipe/convite/<invite_id>")
def invitation(invite_id: str) -> ResponseReturnValue:
    member = find_invitation(invite_id)

    if member is None:
        session.pop(PENDING_INVITE_KEY, None)
        return render_template("equipe_convite.html", member=None), 404

    session[PENDING_INVITE_KEY] = member.id

    return render_template("equipe_convite.html", member=member)


@teams_bp.post("/equipe/convite/<invite_id>")
@login_required
def accept(invite_id: str) -> ResponseReturnValue:
    try:
        accept_invitation(current_user, invite_id)
    except TeamError as error:
        flash(error.message, BILLING_FLASH)
        return redirect(url_for("teams.invitation", invite_id=invite_id))

    session.pop(PENDING_INVITE_KEY, None)
    flash("Pronto! Você já tem o BoostConvert PRO pela equipe.", BILLING_FLASH)

    return redirect(url_for("home.conta"))


def get_member_or_404(member_id: str) -> TeamMember:
    member = find_team_member(current_user, member_id)

    if member is None:
        abort(404)

    return member


def announce_invites(members: list[TeamMember]) -> ResponseReturnValue:
    settings = current_app.config["MAIL"]

    if not settings.enabled:
        return flash_on_team_page("Convite criado. Copie o link ao lado do nome e envie para a pessoa.")

    messages = [
        build_team_invite_email(
            settings,
            recipient=member.email,
            owner_email=current_user.email,
            link=invite_url(member),
        )
        for member in members
    ]
    send_in_background(settings, *messages)

    return flash_on_team_page("Convite enviado por e-mail. Se não chegar, copie o link ao lado do nome.")


def invite_url(member: TeamMember) -> str:
    return public_url(url_for("teams.invitation", invite_id=member.id))


def flash_on_team_page(message: str) -> ResponseReturnValue:
    flash(message, BILLING_FLASH)

    return redirect(url_for("teams.overview"))
