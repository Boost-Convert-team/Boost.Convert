import os
from collections import Counter
from datetime import datetime, timedelta

from flask import session
from flask_login import current_user

from Blueprints.auth.devices import current_device_id, list_devices, localize_device_label
from Blueprints.services.access.access_service import (
    FREE_PLAN,
    PRO_PLAN,
    UsageStatus,
    as_utc,
    brazil_date_label,
    find_active_team,
    get_usage_status,
    has_personal_pro,
    has_unlimited_pro,
    is_pro_user,
    utc_now,
)
from Blueprints.services.access.session_service import ANONYMOUS_SESSION_KEY
from Blueprints.services.convertions_services.conversion_rules.conversion_limits import get_plan_limits
from i18n.markers import translatable
from i18n.messages import localize, translate
from models import ConversionJob, Team, Usuario

RECENT_JOBS_LIMIT = 60
RECENT_JOBS_SHOWN = 4
FAVORITE_FORMATS_SHOWN = 3
DEFAULT_FAVORITE_FORMATS = ["PDF", "WEBP", "DOCX"]

STATUS_LABELS = {
    "queued": translatable("Na fila"),
    "processing": translatable("Processando"),
    "done": translatable("Concluído"),
    "failed": translatable("Falhou"),
}


def get_account_workspace() -> dict[str, object]:
    if current_user.is_authenticated:
        jobs_query, profile = authenticated_workspace()
    else:
        jobs_query, profile = anonymous_workspace()

    jobs = jobs_query.order_by(ConversionJob.created_at.desc()).limit(RECENT_JOBS_LIMIT).all()

    return {
        **profile,
        **build_workspace_stats(jobs),
        "status_labels": localize(STATUS_LABELS),
    }


def authenticated_workspace():
    is_pro = is_pro_user(current_user)
    team = find_active_team(current_user)
    pro_until = pro_access_end(current_user, team)
    profile = build_profile(
        display_name=current_user.nome or current_user.email.split("@")[0],
        email=current_user.email,
        is_pro=is_pro,
        usage_status=get_usage_status(usuario=current_user),
        google_connected=bool(current_user.google_id),
    )
    profile["pro_until_label"] = brazil_date_label(pro_until) if pro_until else None

    profile["team"] = team
    profile["devices"] = list_devices(current_user.id)
    profile["device_labels"] = {device.id: localize_device_label(device.label) for device in profile["devices"]}
    profile["current_device_id"] = current_device_id()

    return ConversionJob.query.filter_by(user_id=current_user.id), profile


def pro_access_end(user: Usuario, team: Team | None) -> datetime | None:
    if has_unlimited_pro(user):
        return None

    ends = [as_utc(user.pro_until)] if has_personal_pro(user) else []

    if team is not None:
        ends.append(as_utc(team.paid_until))

    return max(ends, default=None)


def anonymous_workspace():
    session_id = session.get(ANONYMOUS_SESSION_KEY)
    usage_status = get_usage_status(session_id=session_id) if session_id else get_usage_status()
    jobs_query = (
        ConversionJob.query.filter_by(session_id=session_id)
        if session_id
        else ConversionJob.query.filter(False)
    )
    profile = build_profile(
        display_name=translate("Visitante"),
        email=translate("Entre para sincronizar seu workspace"),
        is_pro=False,
        usage_status=usage_status,
        google_connected=False,
    )
    profile["pro_until_label"] = None
    profile["team"] = None
    profile["devices"] = []

    return jobs_query, profile


def build_profile(
    display_name: str,
    email: str,
    is_pro: bool,
    usage_status: UsageStatus,
    google_connected: bool,
) -> dict[str, object]:

    limits = get_plan_limits()[PRO_PLAN if is_pro else FREE_PLAN]

    return {
        "display_name": display_name,
        "email": email,
        "plan": "BoostConvert PRO" if is_pro else "FREE",
        "is_pro": is_pro,
        "limits": limits,
        "daily_used": usage_status.used,
        "daily_limit": limits["daily_conversions"],
        "daily_remaining": localize(usage_status.remaining),
        "daily_percent": usage_status.percent,
        "daily_reset_in": usage_status.reset_in,
        "google_connected": google_connected,
    }


def build_workspace_stats(jobs: list[ConversionJob]) -> dict[str, object]:
    total_jobs = len(jobs)
    done_jobs = sum(1 for job in jobs if job.status == "done")

    return {
        "recent_jobs": jobs[:RECENT_JOBS_SHOWN],
        "total_jobs": total_jobs,
        "favorite_formats": favorite_formats(jobs),
        "last_week_count": len(last_week_jobs(jobs)),
        "success_rate": round(done_jobs / total_jobs * 100) if total_jobs else 100,
    }


def last_week_jobs(jobs: list[ConversionJob]) -> list[ConversionJob]:
    last_week = utc_now() - timedelta(days=7)

    return [job for job in jobs if job.created_at and as_utc(job.created_at) >= last_week]


def favorite_formats(jobs: list[ConversionJob]) -> list[str]:
    output_formats = [
        os.path.splitext(job.output_filename or "")[1].removeprefix(".").upper()
        for job in jobs
    ]
    counted = Counter(output_format for output_format in output_formats if output_format)
    favorites = [output_format for output_format, _ in counted.most_common(FAVORITE_FORMATS_SHOWN)]

    return favorites or DEFAULT_FAVORITE_FORMATS
