import os
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from uuid import uuid4

from flask import Flask, current_app
from sqlalchemy import func
from werkzeug.datastructures import FileStorage

from Blueprints.document_requests.errors import DocumentRequestError
from Blueprints.document_requests.limits import (
    MAX_ACCOUNT_BYTES,
    MAX_FILE_BYTES,
    MAX_FILE_MB,
    MAX_FILES_PER_ITEM,
    MAX_REQUEST_BYTES,
    MAX_REQUEST_MB,
)
from Blueprints.document_requests.request_service import lock_account, lock_open_request
from Blueprints.services.access.access_service import utc_now
from Blueprints.services.convertions_services.conversion_rules.conversion_limits import get_file_size
from Blueprints.services.convertions_services.images.image_loading import (
    ensure_supported_resolution,
    open_image_header,
    register_heif_support,
)
from Blueprints.services.convertions_services.upload_flow.job_factory import MIN_FREE_DISK_BYTES
from Blueprints.services.convertions_services.validation.file_security import (
    remove_file_quietly,
    validate_upload_header,
)
from Blueprints.services.convertions_services.validation.filenames import DEFAULT_FILENAME, get_readable_filename
from extensions import db
from models import DocumentRequest, DocumentRequestFile, DocumentRequestItem

STORAGE_FOLDER = "document_requests"
ACCEPTED_EXTENSIONS = ("pdf", "jpg", "png", "webp", "heic")
ORPHAN_FOLDER_AGE = timedelta(hours=1)


def get_storage_root(app: Flask) -> Path:
    return Path(app.instance_path).resolve() / STORAGE_FOLDER


def get_request_folder(app: Flask, request_id: str) -> Path:
    return get_storage_root(app) / request_id


def get_file_path(app: Flask, document_request: DocumentRequest, file: DocumentRequestFile) -> Path:
    return get_request_folder(app, document_request.id) / file.storage_filename


def receive_files(
    document_request: DocumentRequest,
    item: DocumentRequestItem,
    uploads: list[FileStorage],
) -> None:
    if not uploads:
        raise DocumentRequestError("Escolha uma foto ou um PDF para enviar.")

    extensions = [check_upload(upload) for upload in uploads]
    item_id = item.id
    folder = prepare_folder(document_request.id)
    received: list[DocumentRequestFile] = []

    try:
        for upload, extension in zip(uploads, extensions):
            received.append(save_upload(upload, extension, folder, item_id))

        current = lock_open_request(document_request)
        ensure_room_for_files(current, item_id, received)
        db.session.add_all(received)
        db.session.commit()
    except BaseException:
        db.session.rollback()
        remove_saved_files(folder, received)
        raise


def check_upload(upload: FileStorage) -> str:
    size = get_file_size(upload)
    name = get_display_name(upload)

    if size == 0:
        raise DocumentRequestError(f"O arquivo {name} está vazio. Escolha outro.")

    if size > MAX_FILE_BYTES:
        raise DocumentRequestError(f"O arquivo {name} é grande demais. O limite é {MAX_FILE_MB} MB.")

    extension = detect_extension(upload)

    if extension is None:
        raise DocumentRequestError(f"O arquivo {name} não é uma foto nem um PDF.")

    return extension


def detect_extension(upload: FileStorage) -> str | None:
    return next(
        (extension for extension in ACCEPTED_EXTENSIONS if validate_upload_header(upload, extension)[0]),
        None,
    )


def get_display_name(upload: FileStorage) -> str:
    return get_readable_filename(upload.filename) or DEFAULT_FILENAME


def prepare_folder(request_id: str) -> Path:
    folder = get_request_folder(current_app, request_id)
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)

    if shutil.disk_usage(folder).free < MIN_FREE_DISK_BYTES:
        raise DocumentRequestError("O sistema está sem espaço agora. Tente de novo em alguns minutos.")

    return folder


def save_upload(
    upload: FileStorage,
    extension: str,
    folder: Path,
    item_id: str,
) -> DocumentRequestFile:
    storage_filename = f"{uuid4().hex}.{extension}"
    path = folder / storage_filename

    try:
        upload.save(path)
        ensure_readable_photo(path, extension, get_display_name(upload))
    except BaseException:
        remove_file_quietly(path)
        raise

    return DocumentRequestFile(
        item_id=item_id,
        original_filename=get_display_name(upload),
        storage_filename=storage_filename,
        size_bytes=path.stat().st_size,
        received_at=utc_now(),
    )


def ensure_readable_photo(path: Path, extension: str, name: str) -> None:
    if extension == "pdf":
        return

    register_heif_support()

    try:
        with open_image_header(path) as image:
            ensure_supported_resolution(image.size)
    except ValueError as error:
        raise DocumentRequestError(f"Não deu para abrir a foto {name}. Tire outra e envie de novo.") from error


def ensure_room_for_files(
    document_request: DocumentRequest,
    item_id: str,
    received: list[DocumentRequestFile],
) -> None:
    incoming_bytes = sum(file.size_bytes for file in received)
    files_in_item = DocumentRequestFile.query.filter_by(item_id=item_id).count()

    if files_in_item + len(received) > MAX_FILES_PER_ITEM:
        raise DocumentRequestError(f"Cada documento aceita até {MAX_FILES_PER_ITEM} arquivos.")

    if sum_bytes(DocumentRequest.id == document_request.id) + incoming_bytes > MAX_REQUEST_BYTES:
        raise DocumentRequestError(f"Este pedido chegou ao limite de {MAX_REQUEST_MB} MB. Remova algum arquivo.")

    if sum_bytes(DocumentRequest.user_id == document_request.user_id) + incoming_bytes > MAX_ACCOUNT_BYTES:
        raise DocumentRequestError("Quem pediu os documentos está sem espaço para receber. Avise essa pessoa.")


def sum_bytes(condition) -> int:
    total = (
        db.session.query(func.coalesce(func.sum(DocumentRequestFile.size_bytes), 0))
        .join(DocumentRequestItem, DocumentRequestFile.item_id == DocumentRequestItem.id)
        .join(DocumentRequest, DocumentRequestItem.request_id == DocumentRequest.id)
        .filter(condition)
        .scalar()
    )

    return int(total)


def remove_saved_files(folder: Path, files: list[DocumentRequestFile]) -> None:
    for file in files:
        remove_file_quietly(folder / file.storage_filename)


def find_item(document_request: DocumentRequest, item_id: str) -> DocumentRequestItem | None:
    return DocumentRequestItem.query.filter_by(id=item_id, request_id=document_request.id).first()


def find_file(document_request: DocumentRequest, file_id: str) -> DocumentRequestFile | None:
    return (
        DocumentRequestFile.query.join(DocumentRequestItem)
        .filter(DocumentRequestFile.id == file_id, DocumentRequestItem.request_id == document_request.id)
        .first()
    )


def remove_file(document_request: DocumentRequest, file_id: str) -> None:
    current = lock_open_request(document_request)
    file = find_file(current, file_id)

    if file is None:
        db.session.rollback()
        return

    path = get_file_path(current_app, current, file)
    db.session.delete(file)
    db.session.commit()
    remove_file_quietly(path)


def delete_request(app: Flask, document_request: DocumentRequest) -> None:
    request_id = document_request.id
    lock_account(document_request.user_id)
    current = DocumentRequest.query.filter_by(id=request_id).populate_existing().first()

    if current is not None:
        db.session.delete(current)

    db.session.commit()
    shutil.rmtree(get_request_folder(app, request_id), ignore_errors=True)


def clean_expired_document_requests(app: Flask, now: datetime | None = None) -> None:
    now = now or utc_now()

    for document_request in DocumentRequest.query.filter(DocumentRequest.expires_at <= now).all():
        delete_request(app, document_request)

    remove_orphan_folders(get_storage_root(app), now)


def remove_orphan_folders(storage_root: Path, now: datetime) -> None:
    if not storage_root.is_dir():
        return

    cutoff = (now - ORPHAN_FOLDER_AGE).timestamp()

    for folder in storage_root.iterdir():
        if folder.is_dir() and os.stat(folder).st_mtime < cutoff and not request_exists(folder.name):
            shutil.rmtree(folder, ignore_errors=True)


def request_exists(request_id: str) -> bool:
    return db.session.query(DocumentRequest.id).filter_by(id=request_id).first() is not None
