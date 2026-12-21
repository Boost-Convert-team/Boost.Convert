import subprocess
import sys
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import openpyxl
import pymupdf
from docx import Document
from flask import Flask


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents.csv_to_xlsx_service import convert_csv_xlsx
from Blueprints.services.convertions_services.documents.md_to_pdf_service import convert_markdown_pdf
from Blueprints.services.convertions_services.documents.page_ranges import parse_page_ranges
from Blueprints.services.convertions_services.documents.txt_to_docx_service import convert_txt_docx
from Blueprints.services.convertions_services.documents.txt_to_pdf_service import convert_txt_pdf
from Blueprints.services.convertions_services.documents.xlsx_to_docx_service import convert_excel_docx
from Blueprints.services.convertions_services.errors.conversion_errors import build_friendly_conversion_error
from Blueprints.services.convertions_services.runtime.ffmpeg_runner import run_ffmpeg
from Blueprints.services.convertions_services.videos.mp4_to_mp3_service import convert_mp4_mp3
from Blueprints.services.convertions_services.runtime.job_recovery import recover_pending_jobs
from Blueprints.services.privacy.conversion_options import REDACTED_OPTION_VALUE
from Blueprints.services.privacy.file_retention import STALE_JOB_ERROR_MESSAGE
from extensions import db
from models import ConversionAuditLog, ConversionJob, utc_now


UNICODE_TEXT = "Aspas “curvas” — travessão, euro €, ação ÃÉ, Ωπ, 中文"


class TextToPdfTests(unittest.TestCase):
    def test_txt_to_pdf_keeps_characters_outside_latin1(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "nota.txt"
            output_path = Path(temp_dir) / "nota.pdf"
            input_path.write_text(f"{UNICODE_TEXT}\nSegunda linha\n", encoding="utf-8")

            convert_txt_pdf(input_path, output_path)

            with pymupdf.open(output_path) as document:
                text = document[0].get_text()

        self.assertIn("“curvas” — travessão, euro €", text)
        self.assertIn("中文", text)
        self.assertIn("Segunda linha", text)

    def test_markdown_to_pdf_breaks_long_text_into_pages(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "notas.md"
            output_path = Path(temp_dir) / "notas.pdf"
            input_path.write_text("\n".join(f"Linha {index}" for index in range(200)), encoding="utf-8")

            convert_markdown_pdf(input_path, output_path)

            with pymupdf.open(output_path) as document:
                page_count = document.page_count
                last_page_text = document[-1].get_text()

        self.assertGreater(page_count, 1)
        self.assertIn("Linha 199", last_page_text)

    def test_windows_1252_text_is_read_without_losing_accents(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "antigo.txt"
            output_path = Path(temp_dir) / "antigo.docx"
            input_path.write_bytes("Ação e coração\r\nFim".encode("cp1252"))

            convert_txt_docx(input_path, output_path)

            paragraphs = [paragraph.text for paragraph in Document(output_path).paragraphs]

        self.assertEqual(["Ação e coração", "Fim"], paragraphs)


class SpreadsheetConversionTests(unittest.TestCase):
    def test_csv_to_xlsx_keeps_leading_zeros_and_detects_semicolon(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "clientes.csv"
            output_path = Path(temp_dir) / "clientes.xlsx"
            input_path.write_text(
                "nome;cpf;cep;idade;saldo\nAna;01234567890;01310-100;30;10.5\nBia;;;;\n",
                encoding="utf-8",
            )

            convert_csv_xlsx(input_path, output_path)

            sheet = openpyxl.load_workbook(output_path).active
            rows = list(sheet.iter_rows(values_only=True))

        self.assertEqual(("nome", "cpf", "cep", "idade", "saldo"), rows[0])
        self.assertEqual(("Ana", "01234567890", "01310-100", 30, 10.5), rows[1])
        self.assertEqual("Bia", rows[2][0])

    def test_xlsx_to_docx_leaves_empty_cells_blank(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "tabela.xlsx"
            output_path = Path(temp_dir) / "tabela.docx"
            workbook = openpyxl.Workbook()
            workbook.active.append(["produto", "quantidade"])
            workbook.active.append(["Arroz", 2])
            workbook.active.append(["Feijao", None])
            workbook.save(input_path)

            convert_excel_docx(input_path, output_path)

            table = Document(output_path).tables[0]
            cells = [[cell.text for cell in row.cells] for row in table.rows]

        self.assertEqual([["produto", "quantidade"], ["Arroz", "2"], ["Feijao", ""]], cells)


class PageRangeTests(unittest.TestCase):
    def test_parses_ranges_and_single_pages(self) -> None:
        self.assertEqual([[0, 1, 2], [4]], parse_page_ranges("1-3, 5", 5))
        self.assertEqual([[1, 2, 3]], parse_page_ranges("4-2", 5))
        self.assertEqual([[0], [1]], parse_page_ranges("", 2))

    def test_invalid_range_becomes_friendly_page_error(self) -> None:
        for page_ranges in ("abc", "1-", "2-x"):
            with self.subTest(page_ranges=page_ranges):
                with self.assertRaises(ValueError) as context:
                    parse_page_ranges(page_ranges, 5)

                friendly_error = build_friendly_conversion_error(context.exception)
                self.assertEqual("P\u00e1gina fora do intervalo", friendly_error.title)
                self.assertNotIn("invalid literal", friendly_error.message)


SUBMIT_JOB = "Blueprints.services.convertions_services.runtime.job_recovery.submit_conversion_job"


class StaleJobTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.app = Flask(__name__, instance_path=self.temp_dir.name)
        self.app.config.update(
            SQLALCHEMY_DATABASE_URI="sqlite:///:memory:",
            SQLALCHEMY_TRACK_MODIFICATIONS=False,
            CONVERSION_STALE_JOB_MINUTES=60,
        )
        db.init_app(self.app)
        with self.app.app_context():
            db.create_all()

    def tearDown(self) -> None:
        with self.app.app_context():
            db.session.remove()
            db.drop_all()
        self.temp_dir.cleanup()

    def add_job(self, job_id: str, status: str, created_minutes_ago: int) -> None:
        db.session.add(
            ConversionJob(
                id=job_id,
                tool_name="docx_to_pdf",
                status=status,
                original_filename="a.docx",
                output_filename="a.pdf",
                input_path="",
                output_path="",
                created_at=utc_now() - timedelta(minutes=created_minutes_ago),
            )
        )
        db.session.add(ConversionAuditLog(job_id=job_id, tool_name="docx_to_pdf", status=status))

    def test_jobs_lost_by_restart_are_marked_as_failed(self) -> None:
        with self.app.app_context():
            self.add_job("old-processing", "processing", created_minutes_ago=120)
            self.add_job("old-queued", "queued", created_minutes_ago=90)
            self.add_job("recent-processing", "processing", created_minutes_ago=5)
            db.session.commit()

            recover_pending_jobs(self.app)

            statuses = {job.id: job.status for job in ConversionJob.query.all()}
            old_job = db.session.get(ConversionJob, "old-processing")
            audit = ConversionAuditLog.query.filter_by(job_id="old-queued").one()

        self.assertEqual("failed", statuses["old-processing"])
        self.assertEqual("failed", statuses["old-queued"])
        self.assertEqual("processing", statuses["recent-processing"])
        self.assertEqual(STALE_JOB_ERROR_MESSAGE, old_job.error_message)
        self.assertIsNotNone(old_job.finished_at)
        self.assertEqual("failed", audit.status)

    def test_jobs_created_before_process_boot_are_marked_as_failed(self) -> None:
        self.app.config["CONVERSION_PROCESS_STARTED_AT"] = utc_now() - timedelta(minutes=2)

        with self.app.app_context():
            self.add_job("before-boot", "queued", created_minutes_ago=5)
            self.add_job("after-boot", "processing", created_minutes_ago=1)
            db.session.commit()

            recover_pending_jobs(self.app)

            statuses = {job.id: job.status for job in ConversionJob.query.all()}

        self.assertEqual("failed", statuses["before-boot"])
        self.assertEqual("processing", statuses["after-boot"])

    def add_job_with_input(self, job_id: str, status: str, options=None, attempts: int = 0) -> None:
        input_path = Path(self.temp_dir.name) / f"{job_id}.docx"
        input_path.write_bytes(b"docx")
        self.add_job(job_id, status, created_minutes_ago=5)
        job = db.session.get(ConversionJob, job_id)
        job.input_path = str(input_path)
        job.output_path = str(Path(self.temp_dir.name) / f"{job_id}.pdf")
        job.options = options or {}
        job.attempts = attempts

    def test_jobs_interrupted_by_a_restart_go_back_to_the_queue(self) -> None:
        self.app.config["CONVERSION_PROCESS_STARTED_AT"] = utc_now() - timedelta(minutes=2)

        with self.app.app_context(), patch(SUBMIT_JOB) as submit:
            self.add_job_with_input("queued-before-boot", "queued", options={"quality": "alta"})
            self.add_job_with_input("processing-before-boot", "processing", attempts=1)
            db.session.commit()

            recover_pending_jobs(self.app)

            statuses = {job.id: job.status for job in ConversionJob.query.all()}

        self.assertEqual("queued", statuses["queued-before-boot"])
        self.assertEqual("queued", statuses["processing-before-boot"])
        resubmitted = {call.args[1]: call.args[3] for call in submit.call_args_list}
        self.assertEqual({"quality": "alta"}, resubmitted["queued-before-boot"])
        self.assertIn("processing-before-boot", resubmitted)

    def test_jobs_that_cannot_be_resumed_fail_with_a_clear_message(self) -> None:
        self.app.config["CONVERSION_PROCESS_STARTED_AT"] = utc_now() - timedelta(minutes=2)

        with self.app.app_context(), patch(SUBMIT_JOB) as submit:
            self.add_job_with_input("needs-password", "queued", options={"pdf_password": REDACTED_OPTION_VALUE})
            self.add_job_with_input("crashed-twice", "processing", attempts=2)
            db.session.commit()

            recover_pending_jobs(self.app)

            jobs = {job.id: job for job in ConversionJob.query.all()}

            self.assertEqual("failed", jobs["needs-password"].status)
            self.assertEqual("failed", jobs["crashed-twice"].status)
            self.assertEqual(STALE_JOB_ERROR_MESSAGE, jobs["crashed-twice"].error_message)

        submit.assert_not_called()


class MediaErrorTests(unittest.TestCase):
    def test_video_without_audio_gets_specific_message(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            video_path = Path(temp_dir) / "mudo.mp4"
            audio_path = Path(temp_dir) / "mudo.mp3"
            run_ffmpeg(["-f", "lavfi", "-i", "color=c=black:s=64x64:d=1", "-c:v", "mpeg4", video_path])

            with self.assertRaises(subprocess.CalledProcessError) as context:
                convert_mp4_mp3(video_path, audio_path)

        friendly_error = build_friendly_conversion_error(context.exception)
        self.assertEqual("Arquivo sem \u00e1udio", friendly_error.title)

    def test_timeout_gets_specific_message(self) -> None:
        friendly_error = build_friendly_conversion_error(subprocess.TimeoutExpired(["ffmpeg"], 300))

        self.assertEqual("Convers\u00e3o demorou demais", friendly_error.title)


if __name__ == "__main__":
    unittest.main()
