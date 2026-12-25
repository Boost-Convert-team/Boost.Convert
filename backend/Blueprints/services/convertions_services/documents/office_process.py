import os
import signal
import subprocess
from collections.abc import Mapping, Sequence


KILL_WAIT_SECONDS = 10
INHERITED_VARIABLES = {
    "APPDATA",
    "COMSPEC",
    "HOME",
    "LANG",
    "LANGUAGE",
    "LOCALAPPDATA",
    "PATH",
    "PATHEXT",
    "PROGRAMDATA",
    "SYSTEMDRIVE",
    "SYSTEMROOT",
    "TEMP",
    "TMP",
    "TMPDIR",
    "USERPROFILE",
    "WINDIR",
}


def run_office_process(command: Sequence[str], timeout: float) -> bytes:
    with subprocess.Popen(
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        env=get_office_environment(os.environ),
        start_new_session=True,
    ) as process:
        try:
            _stdout, stderr = process.communicate(timeout=timeout)
        except BaseException:
            kill_process_tree(process)
            raise

    if process.returncode != 0:
        raise subprocess.CalledProcessError(process.returncode, command, stderr=stderr)

    return stderr


def get_office_environment(environment: Mapping[str, str]) -> dict[str, str]:
    return {
        name: value
        for name, value in environment.items()
        if name.upper() in INHERITED_VARIABLES or name.upper().startswith("LC_")
    }


def kill_process_tree(process: subprocess.Popen) -> None:
    if os.name == "nt":
        subprocess.run(
            ["taskkill", "/PID", str(process.pid), "/T", "/F"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=False,
            timeout=KILL_WAIT_SECONDS,
        )
    else:
        kill_process_group(process.pid)

    process.kill()


def kill_process_group(process_id: int) -> None:
    try:
        os.killpg(process_id, signal.SIGKILL)
    except ProcessLookupError:
        return
