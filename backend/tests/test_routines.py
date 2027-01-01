import io
import tempfile
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pymupdf
from flask import g
from PIL import Image
from qa_seguranca_app import QaApp, with_csrf
from werkzeug.datastructures import MultiDict

from Blueprints.auth.authentication import create_local_user
from Blueprints.services.access.access_service import PRO_PLAN
from Blueprints.services.convertions_services.documents.saved_routine_service import convert_saved_routine
from extensions import db
from models import ConversionJob, SavedRoutine, Usuario, utc_now

PASSWORD = "senha-segura"
SUBMIT_JOB = "Blueprints.services.convertions_services.upload_flow.job_submission.submit_conversion_job"
NUMBER_STEP = {
    "tool": "pdf-number-pages",
    "options": {"number_format": "page", "number_position": "bottom-center", "number_start": "1"},
}


def write_pdf(path: Path, page_count: int = 1) -> None:
    with pymupdf.open() as document:
        for number in range(1, page_count + 1):
            document.new_page().insert_text((72, 200), f"Folha {number}", fontsize=14)

        document.save(path)


def read_texts(path: Path) -> list[str]:
    with pymupdf.open(path) as document:
        return [page.get_text() for page in document]


def routine_form(*tools: str, name: str = "Cartório", **options) -> MultiDict:
    form = MultiDict(with_csrf({"name": name, **options}))

    for position, tool in enumerate(tools, start=1):
        form.add("step_key", f"step{position}")
        form.add(f"step{position}.tool", tool)

    return form


class SavedRoutineConversionTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        self.output_path = self.folder / "saida.pdf"

    def test_steps_run_in_the_saved_order(self) -> None:
        input_path = self.folder / "entrada.pdf"
        write_pdf(input_path, 3)
        steps = [
            {"tool": "pdf-remove-pages", "options": {"pages_to_delete": "1"}},
            NUMBER_STEP,
        ]

        convert_saved_routine(input_path, self.output_path, {"steps": steps})

        texts = read_texts(self.output_path)
        self.assertEqual(2, len(texts))
        self.assertIn("Folha 2", texts[0])
        self.assertIn("1", texts[0].replace("Folha 2", ""))

    def test_photo_becomes_a_pdf_before_the_first_step(self) -> None:
        input_path = self.folder / "foto.jpg"
        Image.new("RGB", (400, 500), "white").save(input_path)

        convert_saved_routine(input_path, self.output_path, {"steps": [NUMBER_STEP]})

        self.assertEqual(1, len(read_texts(self.output_path)))

    def test_error_tells_the_step_that_stopped(self) -> None:
        input_path = self.folder / "entrada.pdf"
        write_pdf(input_path, 2)
        steps = [NUMBER_STEP, {"tool": "pdf-remove-pages", "options": {"pages_to_delete": "9"}}]

        with self.assertRaisesRegex(ValueError, "passo 2"):
            convert_saved_routine(input_path, self.output_path, {"steps": steps})


class RoutinePagesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.qa = QaApp()
        self.context = self.qa.app.app_context()
        self.context.push()
        self.user = create_local_user("ana@example.com", PASSWORD)

    def tearDown(self) -> None:
        self.context.pop()
        self.qa.close()

    def browser(self, user: Usuario):
        g.pop("_login_user", None)

        return self.qa.visitor(user_id=user.id)

    def turn_pro(self, user: Usuario) -> None:
        user.plano = PRO_PLAN
        user.pro_until = utc_now() + timedelta(days=20)
        db.session.commit()

    def add_routine(self, steps: list[dict], user: Usuario | None = None) -> SavedRoutine:
        routine = SavedRoutine(user_id=(user or self.user).id, name="Cartório", steps=steps)
        db.session.add(routine)
        db.session.commit()

        return routine

    def test_visitor_is_sent_to_login(self) -> None:
        response = self.qa.visitor().get("/rotinas")

        self.assertEqual(302, response.status_code)
        self.assertIn("/login", response.location)

    def test_saves_name_order_and_options(self) -> None:
        form = routine_form("pdf-rotate", "pdf-watermark", **{"step2.watermark_text": "CÓPIA"})

        response = self.browser(self.user).post("/rotinas/nova", data=form)

        routine = SavedRoutine.query.one()
        self.assertTrue(response.location.endswith(f"/rotinas/{routine.id}"))
        self.assertEqual(["pdf-rotate", "pdf-watermark"], [step["tool"] for step in routine.steps])
        self.assertEqual("CÓPIA", routine.steps[1]["options"]["watermark_text"])

    def test_refuses_unknown_tool_empty_name_and_missing_option(self) -> None:
        forms = (
            routine_form("pdf-redact"),
            routine_form("pdf-rotate", name=" "),
            routine_form("pdf-remove-pages"),
            routine_form(),
        )

        for form in forms:
            with self.subTest(form=form):
                response = self.browser(self.user).post("/rotinas/nova", data=form)

                self.assertTrue(response.location.endswith("/rotinas/nova"))

        self.assertEqual(0, SavedRoutine.query.count())

    def test_free_plan_has_one_routine_without_ocr(self) -> None:
        browser = self.browser(self.user)
        refused_forms = (
            routine_form("pdf-ocr"),
            routine_form(*["pdf-rotate"] * 4),
        )

        for form in refused_forms:
            self.assertIn("/planos", browser.post("/rotinas/nova", data=form).location)

        browser.post("/rotinas/nova", data=routine_form("pdf-rotate"))
        self.assertIn("/planos", browser.post("/rotinas/nova", data=routine_form("pdf-rotate")).location)
        self.assertEqual(1, SavedRoutine.query.count())

    def test_pro_plan_saves_ocr_and_more_routines(self) -> None:
        self.turn_pro(self.user)
        browser = self.browser(self.user)

        for _attempt in range(2):
            browser.post("/rotinas/nova", data=routine_form("pdf-ocr", "pdf-compress"))

        self.assertEqual(2, SavedRoutine.query.count())

    def test_other_account_cannot_see_edit_run_or_delete(self) -> None:
        routine = self.add_routine([NUMBER_STEP])
        stranger = create_local_user("bia@example.com", PASSWORD)
        browser = self.browser(stranger)

        self.assertEqual(404, browser.get(f"/rotinas/{routine.id}").status_code)
        self.assertEqual(404, browser.get(f"/rotinas/{routine.id}/editar").status_code)
        self.assertEqual(404, browser.post(f"/rotinas/{routine.id}/excluir", data=with_csrf()).status_code)
        self.assertEqual(404, browser.post(f"/convert/rotina/{routine.id}", data=with_csrf()).status_code)
        self.assertEqual(1, SavedRoutine.query.count())

    def test_routine_with_ocr_stops_when_pro_ends(self) -> None:
        routine = self.add_routine([{"tool": "pdf-ocr", "options": {}}])
        response = self.send(routine)

        self.assertNotEqual(200, response.status_code)
        self.assertEqual(0, ConversionJob.query.count())

    def test_sending_a_file_creates_a_job_with_the_steps(self) -> None:
        routine = self.add_routine([NUMBER_STEP])

        with patch(SUBMIT_JOB):
            self.send(routine)

        job = ConversionJob.query.one()
        self.assertEqual("saved_routine", job.tool_name)
        self.assertEqual("Contrato_pronto.pdf", job.output_filename)

    def test_pages_open(self) -> None:
        routine = self.add_routine([NUMBER_STEP])
        browser = self.browser(self.user)

        for path in ("/rotinas", "/rotinas/nova", f"/rotinas/{routine.id}", f"/rotinas/{routine.id}/editar"):
            with self.subTest(path=path):
                self.assertEqual(200, browser.get(path).status_code)

    def send(self, routine: SavedRoutine):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "entrada.pdf"
            write_pdf(path)
            content = path.read_bytes()

        return self.browser(self.user).post(
            f"/convert/rotina/{routine.id}",
            data=with_csrf({"files": (io.BytesIO(content), "Contrato.pdf")}),
            content_type="multipart/form-data",
        )


if __name__ == "__main__":
    unittest.main()
