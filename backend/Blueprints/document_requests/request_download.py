import os
import shutil
from pathlib import Path
from uuid import uuid4

from flask import current_app

from Blueprints.auth.devices import ensure_single_device_in_use
from Blueprints.document_requests.errors import DocumentRequestError
from Blueprints.document_requests.request_files import get_file_path
from Blueprints.document_requests.request_service import clean_line
from Blueprints.handlers.conversion_handlers import save_and_submit_jobs
from Blueprints.services.convertions_services.documents.requested_documents_service import (
    convert_requested_documents,
)
from Blueprints.services.convertions_services.naming.output_names import build_filename
from Blueprints.services.convertions_services.upload_flow.job_factory import (
    build_conversion_job,
    create_job_directory,
    get_storage_filename,
    save_job_files,
)
from Blueprints.services.convertions_services.validation.filenames import get_readable_filename
from models import ConversionJob, DocumentRequest, Usuario

TOOL_NAME = "requested_documents"
DEFAULT_ARCHIVE_NAME = "documentos"


def start_download(owner: Usuario, document_request: DocumentRequest) -> str:
    if not any(item.files for item in document_request.items):
        raise DocumentRequestError("Ainda não chegou nenhum documento neste pedido.")

    ensure_single_device_in_use(owner)
    job = create_download_job(owner, document_request)
    save_and_submit_jobs([job], convert_requested_documents)

    return job.id


def create_download_job(owner: Usuario, document_request: DocumentRequest) -> ConversionJob:
    job_id = str(uuid4())
    job_dir = create_job_directory(job_id)
    save_job_files(job_dir, lambda: copy_files(document_request, Path(job_dir)))
    filename = build_filename(get_archive_name(document_request.title), "", "zip")

    return build_conversion_job(
        job_id,
        owner,
        None,
        TOOL_NAME,
        filename,
        filename,
        job_dir,
        os.path.join(job_dir, get_storage_filename("output", "zip")),
        {"documents": describe_documents(document_request)},
    )


def copy_files(document_request: DocumentRequest, job_dir: Path) -> None:
    try:
        for item in document_request.items:
            for file in item.files:
                shutil.copyfile(
                    get_file_path(current_app, document_request, file),
                    job_dir / file.storage_filename,
                )
    except FileNotFoundError as error:
        raise DocumentRequestError("Um dos arquivos foi removido agora. Atualize a página e tente de novo.") from error


def describe_documents(document_request: DocumentRequest) -> list[dict[str, object]]:
    return [
        {
            "position": item.position,
            "label": item.label,
            "files": [file.storage_filename for file in item.files],
        }
        for item in document_request.items
        if item.files
    ]


def get_archive_name(title: str) -> str:
    return get_readable_filename(clean_line(title).replace("/", "-").replace("\\", "-")) or DEFAULT_ARCHIVE_NAME
