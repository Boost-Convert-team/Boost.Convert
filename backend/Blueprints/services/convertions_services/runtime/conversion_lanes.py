import logging
import os
import threading
from collections import deque
from dataclasses import dataclass
from typing import Callable

from Blueprints.services.convertions_services.conversion_rules.conversion_limits import CONVERSION_CATEGORIES

VIDEO_FORMATS = CONVERSION_CATEGORIES["videos"]
OCR_TOOL_PREFIX = "pdf_ocr"
LIBREOFFICE_TOOLS = frozenset(
    {
        "doc_to_docx",
        "doc_to_pdf",
        "docx_to_pdf",
        "excel_to_pdf",
        "html_to_docx",
        "md_to_docx",
        "odp_to_pdf",
        "odp_to_pptx",
        "ods_to_pdf",
        "ods_to_xlsx",
        "odt_to_docx",
        "odt_to_pdf",
        "ppt_to_pdf",
        "ppt_to_pptx",
        "pptx_to_pdf",
        "xls_to_pdf",
        "xls_to_xlsx",
    }
)

MULTI_STEP_TOOLS = frozenset({"pdf_court_filing", "requested_documents", "saved_routine"})

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class LaneSettings:
    name: str
    workers: int
    timeout_seconds: int
    niceness: int


class ConversionLane:
    def __init__(self, settings: LaneSettings) -> None:
        self.settings = settings
        self._waiting: dict[str, deque[Callable[[], None]]] = {}
        self._changed = threading.Condition()
        self._threads: list[threading.Thread] = []

    def submit(self, owner: str, task: Callable[[], None]) -> None:
        with self._changed:
            self._waiting.setdefault(owner, deque()).append(task)
            self._start_missing_threads()
            self._changed.notify()

    def _start_missing_threads(self) -> None:
        self._threads = [thread for thread in self._threads if thread.is_alive()]

        while len(self._threads) < self.settings.workers:
            thread = threading.Thread(
                target=self._work,
                name=f"conversao-{self.settings.name}-{len(self._threads) + 1}",
                daemon=True,
            )
            thread.start()
            self._threads.append(thread)

    def _work(self) -> None:
        while True:
            task = self._take_next_task()

            try:
                task()
            except BaseException as error:
                logger.error("Falha inesperada na fila %s: %s", self.settings.name, type(error).__name__)

    def _take_next_task(self) -> Callable[[], None]:
        with self._changed:
            while not self._waiting:
                self._changed.wait()

            owner = next(iter(self._waiting))
            owner_tasks = self._waiting.pop(owner)
            task = owner_tasks.popleft()

            if owner_tasks:
                self._waiting[owner] = owner_tasks

            return task


def get_positive_int_env(name: str, default: int) -> int:
    try:
        return max(1, int(os.getenv(name, str(default))))
    except ValueError:
        return default


DOCUMENT_LANE = ConversionLane(
    LaneSettings(
        name="documentos",
        workers=get_positive_int_env("CONVERSION_WORKERS", 3),
        timeout_seconds=get_positive_int_env("CONVERSION_DOCUMENT_TIMEOUT_SECONDS", 600),
        niceness=5,
    )
)
OFFICE_LANE = ConversionLane(
    LaneSettings(
        name="office",
        workers=get_positive_int_env("OFFICE_CONVERTER_SLOTS", 2),
        timeout_seconds=get_positive_int_env("CONVERSION_DOCUMENT_TIMEOUT_SECONDS", 600),
        niceness=5,
    )
)
OCR_LANE = ConversionLane(
    LaneSettings(
        name="ocr",
        workers=get_positive_int_env("CONVERSION_OCR_WORKERS", 1),
        timeout_seconds=get_positive_int_env("CONVERSION_OCR_TIMEOUT_SECONDS", 1900),
        niceness=10,
    )
)
VIDEO_LANE = ConversionLane(
    LaneSettings(
        name="video",
        workers=get_positive_int_env("CONVERSION_VIDEO_WORKERS", 1),
        timeout_seconds=get_positive_int_env("CONVERSION_VIDEO_TIMEOUT_SECONDS", 1800),
        niceness=15,
    )
)


def get_lane(tool_name: str) -> ConversionLane:
    if tool_name in LIBREOFFICE_TOOLS:
        return OFFICE_LANE

    if tool_name.startswith(OCR_TOOL_PREFIX) or tool_name in MULTI_STEP_TOOLS:
        return OCR_LANE

    if any(part in VIDEO_FORMATS for part in tool_name.split("_to_")):
        return VIDEO_LANE

    return DOCUMENT_LANE


def needs_child_process(tool_name: str) -> bool:
    return tool_name not in LIBREOFFICE_TOOLS | MULTI_STEP_TOOLS
