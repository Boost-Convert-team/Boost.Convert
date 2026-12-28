import logging
import os
import shutil
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from flask import Flask
from sqlalchemy import func, update
from sqlalchemy.exc import SQLAlchemyError

from extensions import db
from models import ConversionJob, utc_now
from Blueprints.services.access.access_service import refund_tool_usage
from Blueprints.services.convertions_services.errors.conversion_errors import get_user_friendly_conversion_error
from Blueprints.services.convertions_services.naming.output_names import (
    DOCUMENT_NAME_OPTION,
    get_document_name,
)
from Blueprints.services.convertions_services.runtime.conversion_lanes import get_lane, needs_child_process
from Blueprints.services.convertions_services.runtime.isolated_conversion import (
    ConversionInterruptedError,
    ConversionRequest,
    IsolationUnavailableError,
    call_converter,
    convert_in_child_process,
    describe_unexpected_error,
)
from Blueprints.services.convertions_services.validation.file_security import (
    remove_file_quietly,
    remove_job_files_except_output,
    remove_job_input_quietly,
)
from Blueprints.services.privacy.audit import update_conversion_audit_status


STDERR_TAIL_CHARS = 800
FINISH_ATTEMPTS = 3
TEMP_DIR_PREFIX = "boost-"
ABANDONED_TEMP_PATTERNS = (
    f"{TEMP_DIR_PREFIX}????????-*",
    f"{TEMP_DIR_PREFIX}office-job-*",
)

logger = logging.getLogger(__name__)
active_job_ids: set[str] = set()
active_jobs_lock = threading.Lock()


@dataclass(frozen=True)
class ClaimedJob:
    id: str
    tool_name: str
    original_filename: str
    input_path: str
    output_path: str
    options: dict


def submit_conversion_job(
    app: Flask,
    job_id: str,
    convert_function: Callable,
    runtime_options: dict | None = None,
) -> None:
    with active_jobs_lock:
        if job_id in active_job_ids:
            return

        active_job_ids.add(job_id)

    try:
        tool_name, owner = find_tool_and_owner(app, job_id)
    except BaseException:
        forget_active_job(job_id)
        raise

    get_lane(tool_name).submit(
        owner,
        lambda: process_active_job(app, job_id, convert_function, runtime_options),
    )


def find_tool_and_owner(app: Flask, job_id: str) -> tuple[str, str]:
    with app.app_context():
        job = db.session.get(ConversionJob, job_id)

        if job is None:
            return "", job_id

        owner = f"conta:{job.user_id}" if job.user_id is not None else f"visita:{job.session_id}"

        return job.tool_name, owner


def process_active_job(
    app: Flask,
    job_id: str,
    convert_function: Callable,
    runtime_options: dict | None,
) -> None:
    try:
        process_conversion_job(app, job_id, convert_function, runtime_options)
    finally:
        forget_active_job(job_id)


def forget_active_job(job_id: str) -> None:
    with active_jobs_lock:
        active_job_ids.discard(job_id)


def is_job_active(job_id: str) -> bool:
    with active_jobs_lock:
        return job_id in active_job_ids


def process_conversion_job(
    app: Flask,
    job_id: str,
    convert_function: Callable,
    runtime_options: dict | None = None,
) -> None:
    with app.app_context():
        job = claim_job(job_id)

        if job is None:
            return

        options = {
            **(runtime_options if runtime_options is not None else job.options),
            DOCUMENT_NAME_OPTION: get_document_name(job.original_filename),
        }

        try:
            run_conversion(app, job, convert_function, options)
            ensure_output_file(job.output_path)
        except ConversionInterruptedError:
            app.logger.warning("Conversao %s (%s) interrompida pelo desligamento", job.id, job.tool_name)
            return
        except BaseException as error:
            log_conversion_error(app, job, error)
            finish_job(job, describe_unexpected_error(error))
            return

        finish_job(job)


def claim_job(job_id: str) -> ClaimedJob | None:
    claimed = db.session.execute(
        update(ConversionJob)
        .where(ConversionJob.id == job_id, ConversionJob.status == "queued")
        .values(
            status="processing",
            started_at=utc_now(),
            attempts=func.coalesce(ConversionJob.attempts, 0) + 1,
        )
        .execution_options(synchronize_session=False)
    )

    if claimed.rowcount != 1:
        db.session.rollback()
        return None

    job = db.session.get(ConversionJob, job_id)
    update_conversion_audit_status(job, "processing")
    claimed_job = ClaimedJob(
        id=job.id,
        tool_name=job.tool_name,
        original_filename=job.original_filename,
        input_path=job.input_path,
        output_path=job.output_path,
        options=dict(job.options or {}),
    )
    db.session.commit()
    db.session.remove()

    return claimed_job


def run_conversion(
    app: Flask,
    job: ClaimedJob,
    convert_function: Callable,
    options: dict,
) -> None:
    if not is_isolation_enabled(app) or not needs_child_process(job.tool_name):
        call_converter(convert_function, job.input_path, job.output_path, options)
        return

    lane = get_lane(job.tool_name).settings
    temp_dir = tempfile.mkdtemp(prefix=get_job_temp_prefix(job.id))
    request = ConversionRequest(
        convert_function=convert_function,
        input_path=job.input_path,
        output_path=job.output_path,
        options=options,
        temp_dir=temp_dir,
        timeout_seconds=lane.timeout_seconds,
        niceness=lane.niceness,
    )

    try:
        convert_in_child_process(request)
    except IsolationUnavailableError as error:
        app.logger.error("Conversao %s sem processo isolado: %s", job.id, error)
        call_converter(convert_function, job.input_path, job.output_path, options)
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


def is_isolation_enabled(app: Flask) -> bool:
    configured = app.config.get("CONVERSION_ISOLATION")

    return not app.testing if configured is None else bool(configured)


def get_job_temp_prefix(job_id: str) -> str:
    return f"{TEMP_DIR_PREFIX}{job_id[:8]}-"


def remove_abandoned_temp_dirs(cutoff_timestamp: float) -> None:
    with active_jobs_lock:
        active_prefixes = tuple(get_job_temp_prefix(job_id) for job_id in active_job_ids)

    for pattern in ABANDONED_TEMP_PATTERNS:
        for path in Path(tempfile.gettempdir()).glob(pattern):
            if active_prefixes and path.name.startswith(active_prefixes):
                continue

            remove_older_than(path, cutoff_timestamp)


def remove_older_than(path: Path, cutoff_timestamp: float) -> None:
    try:
        if path.lstat().st_mtime >= cutoff_timestamp:
            return
    except OSError:
        return

    if path.is_dir() and not path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)
        return

    remove_file_quietly(path)


def log_conversion_error(app: Flask, job: ClaimedJob, error: BaseException) -> None:
    app.logger.error(
        "Erro ao processar job de conversao %s (%s): %s %s",
        job.id,
        job.tool_name,
        type(error).__name__,
        get_process_stderr_tail(error),
    )


def get_process_stderr_tail(error: BaseException) -> str:
    stderr = getattr(error, "stderr", None) or b""

    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", errors="replace")

    return stderr[-STDERR_TAIL_CHARS:].strip()


def ensure_output_file(output_path: str) -> None:
    if not os.path.exists(output_path):
        raise RuntimeError("Arquivo final nao foi criado.")

    if os.path.getsize(output_path) == 0:
        raise RuntimeError("Arquivo final vazio.")


def finish_job(job: ClaimedJob, error: Exception | None = None) -> None:
    remove_finished_job_files(job, error)

    for attempt in range(1, FINISH_ATTEMPTS + 1):
        try:
            save_job_result(job.id, error)
            return
        except SQLAlchemyError as database_error:
            db.session.rollback()
            logger.error("Resultado do job %s nao foi gravado: %s", job.id, type(database_error).__name__)
            time.sleep(attempt)


def remove_finished_job_files(job: ClaimedJob, error: Exception | None) -> None:
    remove_job_input_quietly(job.input_path, job.output_path)

    if error is not None:
        remove_file_quietly(job.output_path)

    if job.id == os.path.basename(os.path.dirname(job.output_path)):
        remove_job_files_except_output(job.output_path)


def save_job_result(job_id: str, error: Exception | None) -> None:
    job = db.session.get(ConversionJob, job_id)

    if job is None:
        return

    mark_job_status(job, "done" if error is None else "failed")
    job.finished_at = utc_now()

    if error is not None:
        job.error_message = get_user_friendly_conversion_error(error)
        refund_tool_usage(job.user, job.session_id, job.created_at)

    db.session.commit()


def mark_job_status(job: ConversionJob, status: str) -> None:
    job.status = status

    if status != "processing":
        job.options = {}

    update_conversion_audit_status(job, status)
