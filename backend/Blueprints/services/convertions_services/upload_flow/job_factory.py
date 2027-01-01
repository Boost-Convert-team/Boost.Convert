import os
import shutil
import uuid
from typing import Callable

from flask import current_app
from werkzeug.datastructures import FileStorage

from Blueprints.services.access.access_service import UpgradeRequiredError, is_pro_user
from Blueprints.services.convertions_services.conversion_rules.conversion_limits import (
    BYTES_PER_MB,
    get_file_size,
    get_upload_limit_mb,
    validate_upload_size,
)
from Blueprints.services.convertions_services.naming.output_names import add_name_language, get_output_filename
from Blueprints.services.convertions_services.validation.file_security import (
    remove_file_quietly,
    validate_saved_file,
    validate_upload_header,
    validate_upload_mime,
)
from Blueprints.services.convertions_services.validation.filenames import (
    get_readable_filename,
    get_unique_filename,
)
from Blueprints.services.privacy.conversion_options import (
    get_persistable_conversion_options,
    get_runtime_conversion_options,
)
from Blueprints.services.privacy.file_retention import is_inside_root
from i18n.messages import translate
from models import ConversionJob, Usuario

INVALID_FILE_MESSAGE = "Arquivo invalido"
ONLY_PDF_MESSAGE = "Todos os arquivos precisam ser PDF."
INVALID_DIRECTORY_MESSAGE = "Diretorio de processamento invalido."
TOOLS_THAT_USE_ORIGINAL_NAMES = frozenset({"files_to_zip", "nfe_xml_to_xlsx", "pdf_court_filing"})
NO_DISK_SPACE_MESSAGE = "O servidor está sem espaço no momento. Tente novamente em alguns minutos."
MIN_FREE_DISK_BYTES = 1024 * BYTES_PER_MB


def create_single_conversion_job(
    file: FileStorage,
    usuario: Usuario | None,
    session_id: str | None,
    allowed_extensions: tuple[str, ...],
    output_extension: str,
    tool_name: str,
    options: dict,
) -> ConversionJob:
    filename = get_upload_filename(file)
    _name, extension = split_filename(filename)
    ensure_allowed_extension(extension, allowed_extensions)

    validate_single_file_upload(file, usuario, extension, output_extension)

    job_id = str(uuid.uuid4())
    job_dir = create_job_directory(job_id)
    input_path = os.path.join(job_dir, get_storage_filename("input", extension))
    output_path = os.path.join(job_dir, get_storage_filename("output", output_extension))

    save_job_files(job_dir, lambda: save_and_validate_file(file, input_path, extension))

    return build_conversion_job(
        job_id,
        usuario,
        session_id,
        tool_name,
        filename,
        get_output_filename(tool_name, [filename], output_extension),
        input_path,
        output_path,
        options,
    )


def create_pdf_collection_job(
    files: list[FileStorage],
    usuario: Usuario | None,
    session_id: str | None,
    output_extension: str,
    tool_name: str,
    options: dict,
) -> ConversionJob:
    validate_pdf_collection_size(files, usuario, output_extension)

    job_id = str(uuid.uuid4())
    job_dir = create_job_directory(job_id)
    saved_files = save_job_files(
        job_dir,
        lambda: save_collection_files(files, job_dir, ("pdf",), ONLY_PDF_MESSAGE),
    )
    output_path = os.path.join(job_dir, get_storage_filename("output", output_extension))

    return build_conversion_job(
        job_id,
        usuario,
        session_id,
        tool_name,
        translate("{count} arquivos PDF", count=len(saved_files)),
        get_output_filename(tool_name, get_original_filenames(saved_files), output_extension),
        job_dir,
        output_path,
        options,
    )


def create_file_collection_job(
    files: list[FileStorage],
    usuario: Usuario | None,
    session_id: str | None,
    allowed_extensions: tuple[str, ...],
    output_extension: str,
    tool_name: str,
    original_label: str | None,
    options: dict,
) -> ConversionJob:
    validate_file_collection_size(files, usuario, allowed_extensions, output_extension)

    job_id = str(uuid.uuid4())
    job_dir = create_job_directory(job_id)
    saved_files = save_job_files(
        job_dir,
        lambda: save_collection_files(files, job_dir, allowed_extensions),
    )
    output_path = os.path.join(job_dir, get_storage_filename("output", output_extension))

    job = build_conversion_job(
        job_id,
        usuario,
        session_id,
        tool_name,
        translate(original_label) if original_label else translate("{count} arquivos", count=len(saved_files)),
        get_output_filename(tool_name, get_original_filenames(saved_files), output_extension),
        job_dir,
        output_path,
        options,
    )

    if tool_name in TOOLS_THAT_USE_ORIGINAL_NAMES:
        used_filenames: set[str] = set()
        job.runtime_options["archive_filenames"] = {
            saved_file["storage_filename"]: get_unique_filename(
                saved_file["original_filename"],
                used_filenames,
            )
            for saved_file in saved_files
        }

    return job


def get_upload_filename(file: FileStorage) -> str:
    filename = get_readable_filename(file.filename)

    if not filename:
        raise ValueError(INVALID_FILE_MESSAGE)

    return filename


def split_filename(filename: str) -> tuple[str, str]:
    name, extension = os.path.splitext(filename)

    return name, extension.lower().lstrip(".")


def ensure_allowed_extension(
    extension: str,
    allowed_extensions: tuple[str, ...],
    message: str | None = None,
) -> None:
    if extension in allowed_extensions:
        return

    raise ValueError(message or f"Formato invalido. Permitidos: {', '.join(allowed_extensions)}")


def validate_single_file_upload(
    file: FileStorage,
    usuario: Usuario | None,
    input_extension: str,
    output_extension: str,
) -> None:
    size_valid, size_message = validate_upload_size(file, usuario, input_extension, output_extension)

    if not size_valid:
        raise_plan_limit_error(size_message, usuario)

    validate_upload_content(file, input_extension)


def validate_upload_content(file: FileStorage, extension: str) -> None:
    mime_valid, mime_message = validate_upload_mime(file, extension)

    if not mime_valid:
        raise ValueError(mime_message)

    header_valid, header_message = validate_upload_header(file, extension)

    if not header_valid:
        raise ValueError(header_message)


def validate_pdf_collection_size(
    files: list[FileStorage],
    usuario: Usuario | None,
    output_extension: str,
) -> None:
    limit_mb, category, plan_name = get_upload_limit_mb(usuario, "pdf", output_extension)
    total_size = sum(get_file_size(file) for file in files)

    if total_size > limit_mb * BYTES_PER_MB:
        raise_collection_limit_error(plan_name, category, limit_mb, usuario)


def validate_file_collection_size(
    files: list[FileStorage],
    usuario: Usuario | None,
    allowed_extensions: tuple[str, ...],
    output_extension: str,
) -> None:
    total_size_by_limit: dict[tuple[str, str, int], int] = {}

    for file in files:
        _name, extension = split_filename(get_upload_filename(file))
        ensure_allowed_extension(extension, allowed_extensions)

        limit_mb, category, plan_name = get_upload_limit_mb(usuario, extension, output_extension)
        limit_key = (category, plan_name, limit_mb)
        total_size_by_limit[limit_key] = total_size_by_limit.get(limit_key, 0) + get_file_size(file)

    for (category, plan_name, limit_mb), total_size in total_size_by_limit.items():
        if total_size > limit_mb * BYTES_PER_MB:
            raise_collection_limit_error(plan_name, category, limit_mb, usuario)


def raise_collection_limit_error(
    plan_name: str,
    category: str,
    limit_mb: int,
    usuario: Usuario | None,
) -> None:
    raise_plan_limit_error(
        f"Arquivos muito grandes para o plano {plan_name}. Limite para {category}: {limit_mb} MB.",
        usuario,
    )


def raise_plan_limit_error(message: str, usuario: Usuario | None) -> None:
    if not is_pro_user(usuario):
        raise UpgradeRequiredError(message)

    raise ValueError(message)


def create_job_directory(job_id: str) -> str:
    conversions_root = os.path.abspath(os.path.join(current_app.instance_path, "conversions"))
    job_dir = os.path.abspath(os.path.join(conversions_root, job_id))

    if not is_inside_root(job_dir, conversions_root):
        raise ValueError(INVALID_DIRECTORY_MESSAGE)

    os.makedirs(job_dir, exist_ok=True)
    ensure_free_disk_space(job_dir)

    return job_dir


def ensure_free_disk_space(directory: str) -> None:
    if shutil.disk_usage(directory).free < MIN_FREE_DISK_BYTES:
        shutil.rmtree(directory, ignore_errors=True)
        raise ValueError(NO_DISK_SPACE_MESSAGE)


def save_job_files[T](job_dir: str, save: Callable[[], T]) -> T:
    try:
        return save()
    except BaseException:
        shutil.rmtree(job_dir, ignore_errors=True)
        raise


def discard_job_files(jobs: list[ConversionJob]) -> None:
    for job in jobs:
        shutil.rmtree(os.path.dirname(job.output_path), ignore_errors=True)


def get_storage_filename(prefix: str, extension: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex}.{extension.lower().lstrip('.')}"


def get_original_filenames(saved_files: list[dict[str, str]]) -> list[str]:
    return [saved_file["original_filename"] for saved_file in saved_files]


def save_and_validate_file(file: FileStorage, input_path: str, extension: str) -> None:
    file.save(input_path)
    saved_valid, saved_message = validate_saved_file(input_path, extension)

    if saved_valid:
        return

    remove_file_quietly(input_path)

    raise ValueError(saved_message)


def save_collection_files(
    files: list[FileStorage],
    job_dir: str,
    allowed_extensions: tuple[str, ...],
    extension_message: str | None = None,
) -> list[dict[str, str]]:
    saved_files = []

    for index, file in enumerate(files, start=1):
        filename = get_upload_filename(file)
        _name, extension = split_filename(filename)
        ensure_allowed_extension(extension, allowed_extensions, extension_message)

        validate_upload_content(file, extension)

        storage_filename = get_storage_filename(f"{index:03d}_input", extension)
        save_and_validate_file(file, os.path.join(job_dir, storage_filename), extension)
        saved_files.append({"storage_filename": storage_filename, "original_filename": filename})

    return saved_files


def build_conversion_job(
    job_id: str,
    usuario: Usuario | None,
    session_id: str | None,
    tool_name: str,
    original_filename: str,
    output_filename: str,
    input_path: str,
    output_path: str,
    options: dict,
) -> ConversionJob:
    options = add_name_language(options)
    job = ConversionJob(
        id=job_id,
        user_id=usuario.id if usuario is not None else None,
        session_id=session_id if usuario is None else None,
        tool_name=tool_name,
        status="queued",
        original_filename=original_filename,
        output_filename=output_filename,
        input_path=input_path,
        output_path=output_path,
        options=get_persistable_conversion_options(options),
    )
    job.runtime_options = get_runtime_conversion_options(options)

    return job
