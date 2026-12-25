import atexit
import os
import shutil
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from queue import LifoQueue
from xml.sax.saxutils import escape


DEFAULT_OFFICE_SLOTS = 2
DEAD_PROXY_HOST = "127.0.0.1"
DEAD_PROXY_PORT = "9"

COMMON_SECURITY = "/org.openoffice.Office.Common/Security/Scripting"
INET_SETTINGS = "/org.openoffice.Inet/Settings"

PROFILE_SETTINGS = (
    (COMMON_SECURITY, "DisableMacrosExecution", "true"),
    (COMMON_SECURITY, "MacroSecurityLevel", "3"),
    (COMMON_SECURITY, "DisableActiveContent", "true"),
    (COMMON_SECURITY, "BlockUntrustedRefererLinks", "true"),
    ("/org.openoffice.Office.Writer/Content/Update", "Link", "0"),
    ("/org.openoffice.Office.Calc/Content/Update", "Link", "2"),
    (INET_SETTINGS, "ooInetProxyType", "2"),
    (INET_SETTINGS, "ooInetNoProxy", ""),
    (INET_SETTINGS, "ooInetHTTPProxyName", DEAD_PROXY_HOST),
    (INET_SETTINGS, "ooInetHTTPProxyPort", DEAD_PROXY_PORT),
    (INET_SETTINGS, "ooInetHTTPSProxyName", DEAD_PROXY_HOST),
    (INET_SETTINGS, "ooInetHTTPSProxyPort", DEAD_PROXY_PORT),
    ("/org.openoffice.Office.Common/History", "PickListSize", "0"),
    ("/org.openoffice.Office.Common/History", "RecentDocsThumbnail", "false"),
    ("/org.openoffice.Office.Common/Misc", "FirstRun", "false"),
    ("/org.openoffice.Setup/L10N", "ooSetupSystemLocale", "pt-BR"),
)


class OfficeProfilePool:
    def __init__(self, slots: int) -> None:
        self._free_slots: LifoQueue[int] = LifoQueue()
        self._root: Path | None = None

        for slot in reversed(range(slots)):
            self._free_slots.put(slot)

    @contextmanager
    def acquire(self) -> Iterator[Path]:
        slot = self._free_slots.get()

        try:
            profile = self._get_root() / f"profile-{slot}"
            write_profile_settings(profile)
            yield profile
        finally:
            self._free_slots.put(slot)

    def _get_root(self) -> Path:
        if self._root is None or not self._root.is_dir():
            self._root = Path(tempfile.mkdtemp(prefix="boost-office-"))
            atexit.register(shutil.rmtree, self._root, ignore_errors=True)

        return self._root


def write_profile_settings(profile: Path) -> None:
    settings_path = profile / "user" / "registrymodifications.xcu"

    if settings_path.exists():
        return

    settings_path.parent.mkdir(parents=True, exist_ok=True)
    settings_path.write_text(build_profile_settings(), encoding="utf-8")


def build_profile_settings() -> str:
    items = "".join(
        f'<item oor:path="{path}"><prop oor:name="{name}" oor:op="fuse">'
        f"<value>{escape(value)}</value></prop></item>"
        for path, name, value in PROFILE_SETTINGS
    )

    return (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<oor:items xmlns:oor="http://openoffice.org/2001/registry" '
        'xmlns:xs="http://www.w3.org/2001/XMLSchema" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance">'
        f"{items}</oor:items>"
    )


def is_used_profile(profile: Path) -> bool:
    return (profile / "user" / "extensions").exists()


def discard_profile(profile: Path) -> None:
    shutil.rmtree(profile, ignore_errors=True)


def get_office_slots() -> int:
    try:
        return max(1, int(os.getenv("OFFICE_CONVERTER_SLOTS", str(DEFAULT_OFFICE_SLOTS))))
    except ValueError:
        return DEFAULT_OFFICE_SLOTS


office_profiles = OfficeProfilePool(get_office_slots())
