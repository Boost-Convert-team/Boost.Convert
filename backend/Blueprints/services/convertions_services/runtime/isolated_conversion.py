import inspect
import multiprocessing
import os
import pickle
import signal
import subprocess
import tempfile
import threading
from contextlib import suppress
from dataclasses import dataclass
from functools import lru_cache
from multiprocessing.connection import Connection
from typing import Callable

CONVERTER_MODULES = [
    "Blueprints.services.convertions_services.runtime.converter_catalog",
    "pymupdf",
    "PIL.Image",
    "pandas",
    "openpyxl",
    "docx",
]
STARTUP_TIMEOUT_SECONDS = 90
EXIT_TIMEOUT_SECONDS = 5
OUT_OF_MEMORY_SCORE = "800"
OUT_OF_MEMORY_MESSAGE = "O arquivo exigiu memória demais para ser convertido. Divida em partes menores e tente novamente."
READY = "ready"


class ConversionInterruptedError(RuntimeError):
    pass


class IsolationUnavailableError(RuntimeError):
    pass


@dataclass(frozen=True)
class ConversionRequest:
    convert_function: Callable
    input_path: str
    output_path: str
    options: dict
    temp_dir: str
    timeout_seconds: int
    niceness: int


@lru_cache(maxsize=1)
def get_process_context() -> multiprocessing.context.BaseContext:
    if "forkserver" not in multiprocessing.get_all_start_methods():
        return multiprocessing.get_context("spawn")

    context = multiprocessing.get_context("forkserver")
    context.set_forkserver_preload(CONVERTER_MODULES)

    return context


def warm_up_conversion_processes() -> None:
    if get_process_context().get_start_method() != "forkserver":
        return

    from multiprocessing.forkserver import ensure_running

    ensure_running()


def convert_in_child_process(request: ConversionRequest) -> None:
    context = get_process_context()
    receiver, sender = context.Pipe(duplex=False)
    process = context.Process(
        target=run_child,
        args=(sender, request),
        daemon=True,
    )

    with receiver:
        start_child(process, sender)

        try:
            wait_until_ready(receiver)
            outcome = wait_for_outcome(receiver, request.timeout_seconds)
        except EOFError:
            process.join(EXIT_TIMEOUT_SECONDS)
            raise describe_dead_child(process.exitcode) from None
        finally:
            stop_child(process)

    if outcome is not None:
        raise pickle.loads(outcome)


def describe_unexpected_error(error: BaseException) -> Exception:
    if isinstance(error, MemoryError):
        return ValueError(OUT_OF_MEMORY_MESSAGE)

    if isinstance(error, Exception):
        return error

    return RuntimeError("")


def start_child(process: multiprocessing.process.BaseProcess, sender: Connection) -> None:
    try:
        process.start()
    except (OSError, EOFError, pickle.PicklingError, AttributeError, TypeError) as error:
        raise IsolationUnavailableError(type(error).__name__) from error
    finally:
        sender.close()


def wait_until_ready(receiver: Connection) -> None:
    try:
        if receiver.poll(STARTUP_TIMEOUT_SECONDS) and receiver.recv() == READY:
            return
    except EOFError:
        pass

    raise IsolationUnavailableError("processo de conversão não iniciou")


def wait_for_outcome(receiver: Connection, timeout_seconds: int) -> bytes | None:
    if not receiver.poll(timeout_seconds):
        raise subprocess.TimeoutExpired("conversao", timeout_seconds)

    return receiver.recv()


def describe_dead_child(exit_code: int | None) -> Exception:
    if exit_code == -getattr(signal, "SIGKILL", 9):
        return ValueError(OUT_OF_MEMORY_MESSAGE)

    if exit_code in (None, 255, -signal.SIGTERM):
        return ConversionInterruptedError("Conversão interrompida.")

    return RuntimeError("")


def stop_child(process: multiprocessing.process.BaseProcess) -> None:
    if process.pid is None:
        return

    kill_process_tree(process)
    process.join(EXIT_TIMEOUT_SECONDS)


def kill_process_tree(process: multiprocessing.process.BaseProcess) -> None:
    if os.name == "posix":
        with suppress(ProcessLookupError, PermissionError):
            os.killpg(process.pid, signal.SIGKILL)

    elif process.is_alive():
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            capture_output=True,
            check=False,
        )

    if process.is_alive():
        process.kill()


def run_child(sender: Connection, request: ConversionRequest) -> None:
    prepare_child(request)
    sender.send(READY)

    try:
        call_converter(
            request.convert_function,
            request.input_path,
            request.output_path,
            request.options,
        )
    except BaseException as error:
        sender.send(serialize_error(error))
        return

    sender.send(None)


def prepare_child(request: ConversionRequest) -> None:
    allow_own_children()
    threading.Thread(target=exit_with_parent, daemon=True).start()
    use_temp_dir(request.temp_dir)

    if os.name != "posix":
        return

    os.setsid()
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    os.nice(request.niceness)

    with suppress(OSError), open("/proc/self/oom_score_adj", "w", encoding="ascii") as score:
        score.write(OUT_OF_MEMORY_SCORE)


def allow_own_children() -> None:
    # pdf2docx abre um Pool, e processo daemon não pode ter filhos.
    multiprocessing.current_process()._config["daemon"] = False


def exit_with_parent() -> None:
    parent = multiprocessing.parent_process()

    if parent is None:
        return

    parent.join()

    if os.name == "posix":
        os.killpg(os.getpid(), signal.SIGKILL)

    os._exit(1)


def use_temp_dir(temp_dir: str) -> None:
    for name in ("TMPDIR", "TEMP", "TMP"):
        os.environ[name] = temp_dir

    tempfile.tempdir = temp_dir


def serialize_error(error: BaseException) -> bytes:
    for candidate in (error, RuntimeError(str(error))):
        candidate.__cause__ = None
        candidate.__context__ = None

        with suppress(Exception):
            data = pickle.dumps(candidate)
            pickle.loads(data)

            return data

    return pickle.dumps(RuntimeError(""))


def call_converter(
    convert_function: Callable,
    input_path: str,
    output_path: str,
    options: dict,
) -> None:
    if "options" in inspect.signature(convert_function).parameters:
        convert_function(input_path, output_path, options=options)
        return

    convert_function(input_path, output_path)
