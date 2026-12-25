import functools
import json
import multiprocessing
import os
import subprocess
import sys
import threading
import traceback
from pathlib import Path
from typing import Callable

from Blueprints.services.convertions_services.conversion_rules.conversion_option_values import (
    get_conversion_timeout_seconds,
)


BACKEND_ROOT = Path(__file__).resolve().parents[4]
WORKER_MODULE = "Blueprints.services.convertions_services.documents.pdf_process_worker"
OWN_PACKAGE = "Blueprints."
BYTES_PER_MB = 1024 * 1024
OCR_TIMEOUT_SECONDS = 1800
BROKEN_PROCESS_MESSAGE = "Não foi possível processar este PDF. Abra o arquivo no computador, salve uma nova cópia e tente de novo."

ocr_slots = threading.BoundedSemaphore(2)


# O PyMuPDF prende o GIL: dentro do servidor, um PDF pesado congela o site inteiro.
def in_own_process(above_bytes: int = 8 * BYTES_PER_MB) -> Callable:
    def decorate(convert_function: Callable) -> Callable:
        @functools.wraps(convert_function)
        def convert(input_path, output_path, options=None) -> None:
            if get_input_size(input_path) <= above_bytes:
                convert_with_clear_errors(convert_function, input_path, output_path, options)
                return

            run_worker(
                convert_function,
                input_path,
                output_path,
                options,
                get_conversion_timeout_seconds(),
            )

        return convert

    return decorate


def in_ocr_process(convert_function: Callable) -> Callable:
    @functools.wraps(convert_function)
    def convert(input_path, output_path, options=None) -> None:
        with ocr_slots:
            run_worker(
                convert_function,
                input_path,
                output_path,
                options,
                OCR_TIMEOUT_SECONDS,
            )

    return convert


def convert_with_clear_errors(
    convert_function: Callable,
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    options: dict | None,
) -> None:
    try:
        convert_function(input_path, output_path, options=options)
    except Exception as exc:
        if is_own_error(exc):
            raise

        raise ValueError(BROKEN_PROCESS_MESSAGE) from exc


def is_own_error(error: Exception) -> bool:
    *_, (last_frame, _line) = traceback.walk_tb(error.__traceback__)

    return last_frame.f_globals.get("__name__", "").startswith(OWN_PACKAGE)


def get_input_size(input_path: str | os.PathLike[str]) -> int:
    if not os.path.isdir(input_path):
        return os.path.getsize(input_path)

    return sum(entry.stat().st_size for entry in os.scandir(input_path) if entry.is_file())


def run_worker(
    convert_function: Callable,
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    options: dict | None,
    timeout_seconds: int,
) -> None:
    if is_already_isolated():
        convert_with_clear_errors(convert_function, input_path, output_path, options)
        return

    request = {
        "module": convert_function.__module__,
        "function": convert_function.__name__,
        "input_path": os.path.abspath(input_path),
        "output_path": os.path.abspath(output_path),
        "options": options,
    }

    completed = subprocess.run(
        [sys.executable, "-m", WORKER_MODULE],
        input=json.dumps(request).encode(),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        cwd=BACKEND_ROOT,
        timeout=timeout_seconds,
    )

    if completed.returncode != 0:
        raise ValueError(read_worker_error(completed.stdout))


def is_already_isolated() -> bool:
    return multiprocessing.parent_process() is not None


def read_worker_error(stdout: bytes) -> str:
    try:
        return json.loads(stdout.splitlines()[-1])["error"]
    except (IndexError, KeyError, TypeError, ValueError):
        return BROKEN_PROCESS_MESSAGE
