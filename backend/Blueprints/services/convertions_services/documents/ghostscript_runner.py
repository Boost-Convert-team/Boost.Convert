import os
import shutil
import subprocess
from collections.abc import Sequence

from Blueprints.services.convertions_services.conversion_rules.conversion_option_values import (
    get_conversion_timeout_seconds,
)
from Blueprints.services.convertions_services.documents.office_process import run_office_process


MISSING_GHOSTSCRIPT_MESSAGE = "Ghostscript nao encontrado."
FAILED_MESSAGE = (
    "Não foi possível converter este PDF. "
    "Abra o arquivo no computador, salve uma nova cópia e tente de novo."
)
TIMEOUT_MESSAGE = "Este PDF demorou demais para converter. Divida o arquivo em partes menores e tente de novo."
EXECUTABLE_NAMES = ("gs", "gswin64c")
MAX_MEMORY_KB = 1024 * 1024
WORKER_MARGIN_SECONDS = 20
SAFE_ARGUMENTS = (
    "-q",
    "-dSAFER",
    "-dBATCH",
    "-dNOPAUSE",
    f"-K{MAX_MEMORY_KB}",
    "-sstdout=%stderr",
)


def run_ghostscript(arguments: Sequence[str]) -> str:
    command = [find_ghostscript(), *SAFE_ARGUMENTS, *arguments]

    try:
        messages = run_office_process(command, get_timeout_seconds())
    except subprocess.TimeoutExpired:
        raise ValueError(TIMEOUT_MESSAGE) from None
    except (OSError, subprocess.CalledProcessError):
        raise ValueError(FAILED_MESSAGE) from None

    return messages.decode("utf-8", errors="replace")


def find_ghostscript() -> str:
    configured_path = os.getenv("GHOSTSCRIPT_PATH", "").strip().strip('"')
    candidates = (configured_path,) if configured_path else EXECUTABLE_NAMES

    for candidate in candidates:
        executable = shutil.which(candidate)

        if executable:
            return executable

    raise RuntimeError(MISSING_GHOSTSCRIPT_MESSAGE)


# O processo do PDF é morto no limite geral: o Ghostscript precisa parar antes para não ficar órfão.
def get_timeout_seconds() -> int:
    return max(1, get_conversion_timeout_seconds() - WORKER_MARGIN_SECONDS)
