import os
import tempfile
import threading
import time
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

from qa_seguranca_app import VISITOR_ID, QaApp

from extensions import db
from models import ConversionJob, DailyUsage, Usuario, utc_now
from Blueprints.services.access.access_service import reserve_tool_usage
from Blueprints.services.convertions_services.runtime import file_cleanup, job_queue
from Blueprints.services.convertions_services.runtime.conversion_lanes import (
    DOCUMENT_LANE,
    LIBREOFFICE_TOOLS,
    OCR_LANE,
    OFFICE_LANE,
    VIDEO_LANE,
    ConversionLane,
    LaneSettings,
    get_lane,
)
from Blueprints.services.convertions_services.runtime.converter_catalog import converters_by_tool
from Blueprints.services.convertions_services.runtime.isolated_conversion import (
    OUT_OF_MEMORY_MESSAGE,
    ConversionInterruptedError,
)
from Blueprints.services.convertions_services.runtime.job_queue import (
    active_job_ids,
    process_conversion_job,
    remove_abandoned_temp_dirs,
)
from Blueprints.services.convertions_services.runtime.job_recovery import recover_pending_jobs


def write_output(input_path: str, output_path: str) -> None:
    Path(output_path).write_bytes(b"%PDF-1.7")


def report_temp_dir(input_path: str, output_path: str) -> None:
    Path(output_path).write_text(f"{os.getpid()}|{tempfile.gettempdir()}", encoding="utf-8")


def never_finish(input_path: str, output_path: str) -> None:
    while True:
        pass


def exit_process(input_path: str, output_path: str) -> None:
    os._exit(7)


def ask_to_exit(input_path: str, output_path: str) -> None:
    raise SystemExit("caminho interno")


def run_out_of_memory(input_path: str, output_path: str) -> None:
    raise MemoryError


class QueueTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.qa = QaApp()

    def tearDown(self) -> None:
        self.qa.close()

    def process(self, convert_function, **fields) -> ConversionJob:
        job_id = self.qa.add_job(**fields)
        process_conversion_job(self.qa.app, job_id, convert_function, {})

        return self.qa.job(job_id)


class JobProcessingTests(QueueTestCase):
    def test_same_job_runs_only_once(self) -> None:
        job_id = self.qa.add_job()
        runs = []

        def convert(input_path: str, output_path: str) -> None:
            runs.append(output_path)
            process_conversion_job(self.qa.app, job_id, convert, {})
            write_output(input_path, output_path)

        process_conversion_job(self.qa.app, job_id, convert, {})
        process_conversion_job(self.qa.app, job_id, convert, {})

        self.assertEqual(1, len(runs))
        self.assertEqual("done", self.qa.job(job_id).status)

    def test_database_is_free_during_the_conversion(self) -> None:
        checked = []

        def convert(input_path: str, output_path: str) -> None:
            checked.append(db.session.registry.has())
            write_output(input_path, output_path)

        self.process(convert)

        self.assertEqual([False], checked)

    def test_job_never_stays_in_processing(self) -> None:
        for convert in (ask_to_exit, run_out_of_memory):
            with self.subTest(convert=convert.__name__):
                job = self.process(convert)

                self.assertEqual("failed", job.status)
                self.assertNotIn("caminho interno", job.error_message)

        self.assertEqual(OUT_OF_MEMORY_MESSAGE, job.error_message)

    def test_failed_job_leaves_no_client_file(self) -> None:
        def convert(input_path: str, output_path: str) -> None:
            job_dir = Path(output_path).parent
            (job_dir / "parcial").mkdir()
            (job_dir / "parcial" / "pagina.png").write_bytes(b"x")
            Path(output_path).write_bytes(b"incompleto")
            raise ValueError("Arquivo invalido")

        job = self.process(convert)

        self.assertEqual([], list(Path(job.output_path).parent.iterdir()))

    def test_shutdown_leaves_the_job_for_the_next_start(self) -> None:
        with patch.object(job_queue, "run_conversion", side_effect=ConversionInterruptedError):
            job = self.process(write_output)

        self.assertEqual("processing", job.status)
        self.assertTrue(Path(job.input_path).exists())

    def test_running_job_is_not_marked_as_lost(self) -> None:
        job_id = self.qa.add_job("processing", created_at=utc_now() - timedelta(hours=3))
        active_job_ids.add(job_id)

        try:
            with self.qa.app.app_context():
                recover_pending_jobs(self.qa.app)

            self.assertEqual("processing", self.qa.job(job_id).status)
        finally:
            active_job_ids.discard(job_id)


class FreeUsageRefundTests(QueueTestCase):
    def used(self) -> int:
        with self.qa.app.app_context():
            return DailyUsage.query.one().usage_count

    def reserve(self, amount: int) -> None:
        with self.qa.app.app_context():
            reserve_tool_usage(session_id=VISITOR_ID, amount=amount)
            db.session.commit()

    def test_failed_conversion_is_given_back(self) -> None:
        self.reserve(2)

        self.process(write_output)
        self.assertEqual(2, self.used())

        self.process(run_out_of_memory)
        self.assertEqual(1, self.used())

    def test_conversion_of_an_older_window_is_not_given_back(self) -> None:
        self.reserve(1)

        self.process(run_out_of_memory, created_at=utc_now() - timedelta(hours=30))

        self.assertEqual(1, self.used())

    def test_pro_failure_does_not_touch_the_free_counter(self) -> None:
        with self.qa.app.app_context():
            user = Usuario(email="pro@example.com")
            db.session.add(user)
            db.session.commit()
            reserve_tool_usage(usuario=user)
            user.plano = "pro"
            db.session.commit()
            user_id = user.id

        self.process(run_out_of_memory, user_id=user_id, session_id=None)

        self.assertEqual(1, self.used())


class IsolationTests(QueueTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.qa.app.config["CONVERSION_ISOLATION"] = True

    def test_conversion_runs_in_another_process_with_its_own_temp_dir(self) -> None:
        job = self.process(report_temp_dir)
        pid, temp_dir = Path(job.output_path).read_text(encoding="utf-8").split("|")

        self.assertNotEqual(os.getpid(), int(pid))
        self.assertIn(f"boost-{job.id[:8]}-", temp_dir)
        self.assertFalse(Path(temp_dir).exists())

    def test_python_conversion_that_hangs_is_stopped(self) -> None:
        settings = LaneSettings("teste", 1, timeout_seconds=1, niceness=5)

        with patch.object(DOCUMENT_LANE, "settings", settings):
            job = self.process(never_finish)

        self.assertEqual("failed", job.status)
        self.assertIn("mais tempo do que o limite", job.error_message)

    def test_process_that_dies_only_fails_its_job(self) -> None:
        job = self.process(exit_process)

        self.assertEqual("failed", job.status)
        self.assertTrue(job.error_message)

    def test_function_that_cannot_be_sent_runs_in_the_server(self) -> None:
        job = self.process(lambda input_path, output_path: write_output(input_path, output_path))

        self.assertEqual("done", job.status)


class LaneTests(unittest.TestCase):
    def test_libreoffice_tool_names_exist(self) -> None:
        self.assertLessEqual(LIBREOFFICE_TOOLS, converters_by_tool().keys())

    def test_video_and_ocr_do_not_share_the_document_lane(self) -> None:
        for tool_name in ("mp4_to_webm", "avi_to_mp4", "mp4_to_mp3"):
            self.assertIs(VIDEO_LANE, get_lane(tool_name))

        for tool_name in ("pdf_ocr", "pdf_ocr_docx", "pdf_ocr_txt"):
            self.assertIs(OCR_LANE, get_lane(tool_name))

        for tool_name in ("pdf_merge", "text_to_pdf", "png_to_jpg", "mp3_to_wav"):
            self.assertIs(DOCUMENT_LANE, get_lane(tool_name))

        for tool_name in ("docx_to_pdf", "odt_to_docx", "xls_to_pdf"):
            self.assertIs(OFFICE_LANE, get_lane(tool_name))

    def test_one_person_does_not_hold_the_queue(self) -> None:
        lane = ConversionLane(LaneSettings("teste", 1, 1, 0))
        first_started, release, finished = threading.Event(), threading.Event(), threading.Event()
        order = []

        def hold() -> None:
            first_started.set()
            release.wait(5)

        lane.submit("ana", hold)
        self.assertTrue(first_started.wait(5))

        for index in range(3):
            lane.submit("ana", lambda index=index: order.append(f"ana-{index}"))

        lane.submit("bia", lambda: order.append("bia-0"))
        lane.submit("caio", finished.set)
        release.set()
        self.assertTrue(finished.wait(5))

        self.assertLess(order.index("bia-0"), 2)

    def test_lane_survives_a_broken_task(self) -> None:
        lane = ConversionLane(LaneSettings("teste", 1, 1, 0))
        finished = threading.Event()

        def fail() -> None:
            raise SystemExit

        lane.submit("ana", fail)
        lane.submit("ana", finished.set)

        self.assertTrue(finished.wait(5))


class CleanupTests(QueueTestCase):
    def test_abandoned_temp_dir_is_removed_and_active_one_is_kept(self) -> None:
        active_job_ids.add("ativo123-job")

        with tempfile.TemporaryDirectory() as directory, patch.object(tempfile, "tempdir", directory):
            abandoned = Path(directory) / "boost-abcdef12-x"
            active = Path(directory) / "boost-ativo123-x"
            unrelated = Path(directory) / "outro"

            for path in (abandoned, active, unrelated):
                path.mkdir()

            try:
                remove_abandoned_temp_dirs(time.time() + 60)
            finally:
                active_job_ids.discard("ativo123-job")

            self.assertFalse(abandoned.exists())
            self.assertTrue(active.exists())
            self.assertTrue(unrelated.exists())

    def test_one_broken_step_does_not_stop_the_file_removal(self) -> None:
        job_id = self.qa.add_job("done", finished_at=utc_now() - timedelta(minutes=30))

        def recover_pending_jobs(_app) -> None:
            raise RuntimeError

        with self.qa.app.app_context(), patch.object(file_cleanup, "recover_pending_jobs", recover_pending_jobs):
            file_cleanup.clean_conversion_files(self.qa.app)

        self.assertFalse((self.qa.conversions_root / job_id).exists())


if __name__ == "__main__":
    unittest.main()
