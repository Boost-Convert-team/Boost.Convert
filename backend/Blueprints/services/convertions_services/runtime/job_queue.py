import inspect
import os
from concurrent.futures import ThreadPoolExecutor

from extensions import db
from models import ConversionJob, utc_now
from Blueprints.services.convertions_services.errors.conversion_errors import get_user_friendly_conversion_error
from Blueprints.services.convertions_services.validation.file_security import (
    remove_file_quietly,
    remove_job_input_quietly,
)
from Blueprints.services.privacy.audit import update_conversion_audit_status


STDERR_TAIL_CHARS = 800


def get_conversion_workers() -> int:
    try:
        return max(1, int(os.getenv("CONVERSION_WORKERS", "6")))
    except ValueError:
        return 6


executor = ThreadPoolExecutor(max_workers=get_conversion_workers())


def submit_conversion_job(app, job_id, convert_function, runtime_options=None) -> None:
    executor.submit(
        process_conversion_job,
        app,
        job_id,
        convert_function,
        runtime_options,
    )


def process_conversion_job(app, job_id, convert_function, runtime_options=None) -> None:
    with app.app_context():
        job = db.session.get(ConversionJob, job_id)

        if job is None or job.status != "queued":
            return

        mark_job_status(job, "processing")
        job.started_at = utc_now()
        job.attempts = (job.attempts or 0) + 1
        db.session.commit()

        try:
            options = runtime_options if runtime_options is not None else job.options or {}
            convert_with_options(convert_function, job.input_path, job.output_path, options)
            ensure_output_file(job.output_path)
        except Exception as exc:
            log_conversion_error(app, job, exc)
            finish_failed_job(job, exc)
            return

        finish_done_job(job)


def log_conversion_error(app, job: ConversionJob, error: Exception) -> None:
    app.logger.error(
        "Erro ao processar job de conversao %s (%s): %s %s",
        job.id,
        job.tool_name,
        type(error).__name__,
        get_process_stderr_tail(error),
    )


def get_process_stderr_tail(error: Exception) -> str:
    stderr = getattr(error, "stderr", None) or b""

    if isinstance(stderr, bytes):
        stderr = stderr.decode("utf-8", errors="replace")

    return stderr[-STDERR_TAIL_CHARS:].strip()


def ensure_output_file(output_path: str) -> None:
    if not os.path.exists(output_path):
        raise RuntimeError("Arquivo final nao foi criado.")

    if os.path.getsize(output_path) == 0:
        raise RuntimeError("Arquivo final vazio.")


def finish_done_job(job: ConversionJob) -> None:
    remove_job_input_quietly(job.input_path, job.output_path)
    mark_job_status(job, "done")
    job.finished_at = utc_now()
    db.session.commit()


def finish_failed_job(job: ConversionJob, error: Exception) -> None:
    remove_job_input_quietly(job.input_path)
    remove_file_quietly(job.output_path)
    mark_job_status(job, "failed")
    job.error_message = get_user_friendly_conversion_error(error)
    job.finished_at = utc_now()
    db.session.commit()


def mark_job_status(job: ConversionJob, status: str) -> None:
    job.status = status

    if status != "processing":
        job.options = {}

    update_conversion_audit_status(job, status)


def convert_with_options(convert_function, input_path, output_path, options):
    if "options" in inspect.signature(convert_function).parameters:
        return convert_function(input_path, output_path, options=options)

    return convert_function(input_path, output_path)
