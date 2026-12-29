import atexit
import logging
import subprocess
from pathlib import Path

from Blueprints.services.convertions_services.documents.office_process import (
    collect_messages,
    kill_process_tree,
    start_office_process,
)
from Blueprints.services.convertions_services.documents.office_profiles import (
    OfficeProfilePool,
    discard_profile,
    write_profile_settings,
)


EXIT_SECONDS = 3
OFFICE_START_FLAGS = (
    "--headless",
    "--norestore",
    "--nologo",
    "--nodefault",
    "--nofirststartwizard",
    "--nolockcheck",
)


logger = logging.getLogger(__name__)


class OfficeStandby:
    def __init__(self) -> None:
        self._converter: str | None = None
        self._processes: dict[Path, subprocess.Popen] = {}

    def enable(self, converter: str) -> None:
        self._converter = converter
        atexit.register(self.disable)

    def disable(self) -> None:
        self._converter = None

        for profile in list(self._processes):
            self.stop(profile)

    def prepare(self, profile: Path) -> None:
        if self._converter is None:
            return

        self.stop(profile)
        write_profile_settings(profile)

        try:
            self._processes[profile] = start_office_process(build_office_command(self._converter, profile))
        except OSError as error:
            logger.error("LibreOffice de prontidão não iniciou: %s", type(error).__name__)

    def finish(self, profile: Path) -> bytes:
        process = self._processes.pop(profile, None)

        if process is None:
            return b""

        try:
            return collect_messages(process, EXIT_SECONDS)
        except subprocess.TimeoutExpired:
            discard_profile(profile)
            return b""

    def stop(self, profile: Path) -> None:
        process = self._processes.pop(profile, None)

        if process is None:
            return

        kill_process_tree(process)
        process.communicate()


def build_office_command(converter: str, profile: Path) -> list[str]:
    return [converter, f"-env:UserInstallation={profile.as_uri()}", *OFFICE_START_FLAGS]


def prepare_every_slot(standby: OfficeStandby, pool: OfficeProfilePool, slots: int) -> None:
    if slots == 0:
        return

    with pool.acquire() as profile:
        prepare_every_slot(standby, pool, slots - 1)
        standby.prepare(profile)


office_standby = OfficeStandby()
