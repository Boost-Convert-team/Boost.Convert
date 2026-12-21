from typing import Callable

from flask import current_app

from Blueprints.services.convertions_services.runtime.job_queue import submit_conversion_job


def submit_jobs(
    job_ids: list[str],
    convert_function: Callable,
    runtime_options_by_job_id: dict[str, dict] | None = None,
) -> None:
    app = current_app._get_current_object()
    runtime_options_by_job_id = runtime_options_by_job_id or {}

    for job_id in job_ids:
        submit_conversion_job(
            app,
            job_id,
            convert_function,
            runtime_options_by_job_id.get(job_id),
        )
