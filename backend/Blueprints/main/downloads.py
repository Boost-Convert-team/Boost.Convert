import os
import shutil
import uuid
import zipfile
from flask import current_app
from Blueprints.handlers.conversion_error_pages import render_conversion_error_response
from Blueprints.main.job_access import is_job_downloadable
from Blueprints.services.convertions_services.naming.output_names import get_archive_filename
from Blueprints.services.convertions_services.validation.filenames import get_unique_filename
from Blueprints.services.privacy.download_stream import stream_private_download
from Blueprints.services.privacy.file_retention import expire_conversion_job_files, get_conversions_root, is_inside_root


def send_conversion_file(job):
    app = current_app._get_current_object()
    output_path = get_safe_download_path(app, job.output_path)
    if output_path is None:
        return render_conversion_error_response(ValueError("Arquivo final nao encontrado."), 404)

    job_id = job.id

    try:
        return stream_private_download(
            output_path,
            job.output_filename,
            lambda completed: expire_downloaded_jobs(app, [job_id], completed),
        )
    except FileNotFoundError:
        return render_conversion_error_response(ValueError("Arquivo final nao encontrado."), 404)


def send_conversion_batch_zip(jobs):
    downloadable_jobs = [job for job in jobs if is_job_downloadable(job)]
    if not downloadable_jobs:
        return render_conversion_error_response(ValueError("Nenhum arquivo finalizado para baixar."), 409)
    if len(downloadable_jobs) != len(jobs):
        return render_conversion_error_response(ValueError("Aguarde todas as conversoes finalizarem para baixar o lote."), 409)

    try:
        zip_path = create_batch_zip(downloadable_jobs)
    except FileNotFoundError:
        return render_conversion_error_response(ValueError("Arquivo final nao encontrado."), 404)
    app = current_app._get_current_object()
    job_ids = [job.id for job in downloadable_jobs]

    return stream_private_download(
        zip_path,
        get_archive_filename([job.output_filename for job in downloadable_jobs]),
        lambda completed: cleanup_batch_download(app, zip_path, job_ids, completed),
    )


def cleanup_batch_download(app, zip_path, job_ids, completed):
    shutil.rmtree(os.path.dirname(zip_path), ignore_errors=True)
    expire_downloaded_jobs(app, job_ids, completed)


def expire_downloaded_jobs(app, job_ids, completed):
    if not completed: return

    for job_id in job_ids:
        expire_conversion_job_files(app, job_id)


def create_batch_zip(jobs):
    app = current_app._get_current_object()
    batch_dir = os.path.join(get_conversions_root(app), f"lote-{uuid.uuid4().hex}")
    os.makedirs(batch_dir)
    zip_path = os.path.join(batch_dir, "lote.zip")

    try:
        write_batch_zip(app, jobs, zip_path)
    except BaseException:
        shutil.rmtree(batch_dir, ignore_errors=True)
        raise

    return zip_path


def write_batch_zip(app, jobs, zip_path):
    used_filenames = set()

    with zipfile.ZipFile(zip_path, "w", compression=zipfile.ZIP_STORED) as archive:
        for job in jobs:
            output_path = get_safe_download_path(app, job.output_path)

            if output_path is None:
                raise FileNotFoundError("Arquivo fora da area privada de conversoes.")

            archive.write(output_path, arcname=get_unique_filename(job.output_filename, used_filenames))


def get_safe_download_path(app: object, path: object) -> str | None:
    """Return a private conversion file path only when it is inside the root.

    Example: safe_path = get_safe_download_path(app, job.output_path)
    """
    conversions_root = get_conversions_root(app)
    file_path = os.path.abspath(path or "")
    if not is_inside_root(file_path, conversions_root) or not os.path.isfile(file_path):
        return None
    return file_path
