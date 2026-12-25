import os
import re

from flask import abort, current_app, session
from flask_login import current_user

from extensions import db
from models import ConversionJob
from Blueprints.services.access.session_service import ANONYMOUS_SESSION_KEY
from Blueprints.services.privacy.file_retention import get_conversions_root, is_inside_root


MAX_BATCH_JOB_IDS = 20
JOB_ID_PATTERN = re.compile(r"[0-9a-f-]{1,36}")


def can_access_job(job: ConversionJob) -> bool:
    if current_user.is_authenticated:
        return job.user_id == current_user.id

    anonymous_session_id = session.get(ANONYMOUS_SESSION_KEY)

    if not anonymous_session_id or not job.session_id:
        return False

    return job.session_id == anonymous_session_id


def get_accessible_job_or_404(job_id: str) -> ConversionJob:
    if not JOB_ID_PATTERN.fullmatch(job_id):
        abort(404)

    job = db.get_or_404(ConversionJob, job_id)

    if not can_access_job(job):
        abort(404)

    return job


def parse_batch_job_ids(job_ids: str) -> list[str]:
    requested_ids = [job_id for job_id in job_ids.split(",") if job_id]

    if len(requested_ids) > MAX_BATCH_JOB_IDS:
        abort(404)

    return requested_ids


def get_accessible_jobs_from_ids(job_ids: list[str]) -> list[ConversionJob]:
    return [get_accessible_job_or_404(job_id) for job_id in job_ids]


def is_job_downloadable(job: ConversionJob) -> bool:
    if job.status != "done" or not os.path.exists(job.output_path):
        return False

    conversions_root = get_conversions_root(current_app._get_current_object())

    return is_inside_root(job.output_path, conversions_root)
