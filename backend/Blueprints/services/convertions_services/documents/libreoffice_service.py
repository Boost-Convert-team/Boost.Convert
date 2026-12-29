import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Union

from Blueprints.services.convertions_services.conversion_rules.conversion_option_values import (
    get_conversion_timeout_seconds,
)
from Blueprints.services.convertions_services.documents.office_password import (
    ProtectedOfficeFileError,
    has_office_password,
)
from Blueprints.services.convertions_services.documents.office_process import run_office_process
from Blueprints.services.convertions_services.documents.office_profiles import (
    discard_profile,
    get_office_slots,
    is_used_profile,
    office_profiles,
    write_profile_settings,
)
from Blueprints.services.convertions_services.documents.office_standby import (
    build_office_command,
    office_standby,
    prepare_every_slot,
)


PathLike = Union[str, os.PathLike[str]]

WORK_FILE_STEM = "documento"
LOAD_ERROR_MESSAGE = b"source file could not be loaded"


class OfficeConversionError(RuntimeError):
    def __init__(self) -> None:
        super().__init__(
            "Nao foi possivel converter este arquivo com LibreOffice. "
            "Verifique se o arquivo abre normalmente e tente novamente."
        )


class UnreadableOfficeFileError(OfficeConversionError):
    pass


@dataclass(frozen=True)
class OfficeJob:
    source_path: str
    result_dir: str
    output_extension: str
    input_filter: str | None = None
    output_filter: str | None = None

    def build_arguments(self) -> list[str]:
        input_arguments = [f"--infilter={self.input_filter}"] if self.input_filter else []
        output_format = ":".join(filter(None, (self.output_extension, self.output_filter)))

        return [
            *input_arguments,
            "--convert-to",
            output_format,
            "--outdir",
            self.result_dir,
            self.source_path,
        ]


def run_libreoffice_conversion(
    input_path: PathLike,
    output_path: PathLike,
    output_extension: str,
    input_filter: str | None = None,
    output_filter: str | None = None,
) -> None:
    converter = find_office_converter()

    with tempfile.TemporaryDirectory(prefix="boost-office-job-", ignore_cleanup_errors=True) as temp_dir:
        job = OfficeJob(
            source_path=link_input_file(input_path, temp_dir),
            result_dir=os.path.join(temp_dir, "saida"),
            output_extension=output_extension,
            input_filter=input_filter,
            output_filter=output_filter,
        )
        os.mkdir(job.result_dir)
        shutil.move(convert_with_isolated_profile(converter, job), output_path)


def warm_up_office() -> None:
    office_standby.enable(find_office_converter())
    prepare_every_slot(office_standby, office_profiles, get_office_slots())


def link_input_file(input_path: PathLike, temp_dir: PathLike) -> str:
    extension = os.path.splitext(os.fspath(input_path))[1].lower()
    work_path = os.path.join(temp_dir, f"{WORK_FILE_STEM}{extension}")

    try:
        os.link(input_path, work_path)
    except OSError:
        shutil.copyfile(input_path, work_path)

    return work_path


def convert_with_isolated_profile(converter: str, job: OfficeJob) -> str:
    with office_profiles.acquire() as profile:
        try:
            return convert_with_profile(converter, profile, job)
        finally:
            office_standby.prepare(profile)


def convert_with_profile(converter: str, profile: Path, job: OfficeJob) -> str:
    can_retry = is_used_profile(profile)

    try:
        return run_soffice(converter, profile, job)
    except UnreadableOfficeFileError:
        if has_office_password(job.source_path):
            raise ProtectedOfficeFileError from None

        raise
    except subprocess.TimeoutExpired:
        discard_profile(profile)
        raise
    except (RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        discard_profile(profile)

        if not can_retry:
            raise OfficeConversionError from exc

    write_profile_settings(profile)

    try:
        return run_soffice(converter, profile, job)
    except (RuntimeError, OSError, subprocess.CalledProcessError) as exc:
        discard_profile(profile)
        raise OfficeConversionError from exc


def run_soffice(converter: str, profile: Path, job: OfficeJob) -> str:
    command = [*build_office_command(converter, profile), *job.build_arguments()]

    try:
        messages = run_office_process(command, get_conversion_timeout_seconds())
    except BaseException:
        office_standby.stop(profile)
        raise

    messages += office_standby.finish(profile)

    if LOAD_ERROR_MESSAGE in messages:
        raise UnreadableOfficeFileError

    return find_converted_file(job.result_dir, job.source_path, job.output_extension)


def find_office_converter() -> str:
    configured_converter = os.getenv("OFFICE_CONVERTER_PATH", "").strip().strip('"')

    if configured_converter:
        configured_converter = os.path.expandvars(os.path.expanduser(configured_converter))
        converter = shutil.which(configured_converter)

        if converter:
            return converter

        if os.path.isfile(configured_converter):
            return configured_converter

        raise RuntimeError(
            "LibreOffice nao encontrado. OFFICE_CONVERTER_PATH aponta para um executavel inexistente."
        )

    for command in ("soffice", "libreoffice"):
        converter = shutil.which(command)

        if converter:
            return converter

    for path in (
        r"C:\Program Files\LibreOffice\program\soffice.exe",
        r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
    ):
        if os.path.exists(path):
            return path

    raise RuntimeError(
        "LibreOffice nao encontrado. Instale LibreOffice no servidor para converter arquivos Office."
    )


def find_converted_file(
    temp_dir: PathLike,
    input_path: PathLike,
    output_extension: str,
) -> str:
    input_stem = os.path.splitext(os.path.basename(input_path))[0]
    expected_path = os.path.join(temp_dir, f"{input_stem}.{output_extension}")

    if os.path.exists(expected_path):
        return expected_path

    for filename in os.listdir(temp_dir):
        if filename.lower().endswith(f".{output_extension.lower()}"):
            return os.path.join(temp_dir, filename)

    raise RuntimeError("Arquivo final nao foi criado.")
