import os
from datetime import datetime
from typing import Callable

from flask import Flask

from Blueprints.services.access.access_service import as_utc
from Blueprints.services.convertions_services.runtime.converter_catalog import find_converter
from Blueprints.services.convertions_services.runtime.job_queue import is_job_active, submit_conversion_job
from Blueprints.services.convertions_services.validation.file_security import remove_file_quietly
from Blueprints.services.privacy.conversion_options import REDACTED_OPTION_VALUE
from Blueprints.services.privacy.file_retention import (
    PENDING_JOB_STATUSES,
    get_stale_job_cutoff,
    mark_job_as_interrupted,
)
from Blueprints.services.convertions_services.upload_flow.job_factory import TOOLS_THAT_USE_ORIGINAL_NAMES
from extensions import db
from models import ConversionJob

MAX_ATTEMPTS = 2


def recover_pending_jobs(app: Flask) -> bool:
    pending_jobs = [
        job
        for job in ConversionJob.query.filter(ConversionJob.status.in_(PENDING_JOB_STATUSES))
        .filter(ConversionJob.created_at < get_stale_job_cutoff(app))
        .all()
        if not is_job_active(job.id)
    ]

    if not pending_jobs:
        return False

    process_started_at = as_utc(app.config.get("CONVERSION_PROCESS_STARTED_AT"))
    resumed = []

    for job in pending_jobs:
        convert_function = resumable_converter(job, process_started_at)

        if convert_function is None:
            mark_job_as_interrupted(job)
            continue

        requeue(job)
        resumed.append((job.id, convert_function, dict(job.options or {})))

    db.session.commit()

    for job_id, convert_function, options in resumed:
        submit_conversion_job(app, job_id, convert_function, options)

    app.logger.info(
        "Fila retomada: %s conversão(ões) de volta, %s interrompida(s)",
        len(resumed),
        len(pending_jobs) - len(resumed),
    )

    return True


def resumable_converter(job: ConversionJob, process_started_at: datetime | None) -> Callable | None:
    if process_started_at is None or as_utc(job.created_at) >= process_started_at:
        return None

    if (job.attempts or 0) >= MAX_ATTEMPTS or job.tool_name in TOOLS_THAT_USE_ORIGINAL_NAMES:
        return None

    if REDACTED_OPTION_VALUE in (job.options or {}).values():
        return None

    if not os.path.exists(job.input_path):
        return None

    return find_converter(job.tool_name)


def requeue(job: ConversionJob) -> None:
    remove_file_quietly(job.output_path)
    job.status = "queued"
    job.started_at = None
