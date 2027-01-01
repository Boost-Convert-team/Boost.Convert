import io
import os
import tempfile
import unittest
import zipfile
from datetime import timedelta
from pathlib import Path
from unittest.mock import patch

import pymupdf
from flask import g
from PIL import Image
from qa_seguranca_app import QaApp, with_csrf

from Blueprints.auth.authentication import create_local_user
from Blueprints.auth.mail_settings import MailSettings
from Blueprints.document_requests import request_files, request_service
from Blueprints.document_requests.request_files import clean_expired_document_requests
from Blueprints.document_requests.routes import document_requests_bp
from Blueprints.services.access.access_service import as_utc, brazil_date_label
from Blueprints.services.convertions_services.documents.requested_documents_service import (
    convert_requested_documents,
)
from extensions import db
from models import ConversionJob, DocumentRequest, DocumentRequestFile, Usuario, utc_now

OWNER = "dona@example.com"
STRANGER = "outra@example.com"
PASSWORD = "senha-segura"
JSON = {"Accept": "application/json"}
SUBMIT_JOB = "Blueprints.services.convertions_services.upload_flow.job_submission.submit_conversion_job"


def photo_bytes(
    image_format: str = "JPEG",
    size: tuple[int, int] = (60, 90),
    exif: bytes = b"",
) -> bytes:
    buffer = io.BytesIO()
    options = {"exif": exif} if exif else {}
    Image.new("RGB", size, "orange").save(buffer, image_format, **options)

    return buffer.getvalue()


def sideways_exif() -> bytes:
    exif = Image.Exif()
    exif[0x0112] = 6

    return exif.tobytes()


def pdf_bytes(text: str = "documento", password: str | None = None) -> bytes:
    with pymupdf.open() as document:
        document.new_page().insert_text((72, 72), text)
        options = {"encryption": pymupdf.PDF_ENCRYPT_AES_256, "user_pw": password} if password else {}

        return document.tobytes(**options)


class DocumentRequestTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.qa = QaApp()
        self.app = self.qa.app
        self.app.config["MAIL"] = MailSettings(username="suporte@example.com", password="")

        if document_requests_bp.name not in self.app.blueprints:
            self.app.register_blueprint(document_requests_bp)

        self.context = self.app.app_context()
        self.context.push()
        self.owner = self.pro_user(OWNER)
        self.storage = Path(self.app.instance_path).resolve() / "document_requests"

    def tearDown(self) -> None:
        self.context.pop()
        self.qa.close()

    def pro_user(self, email: str) -> Usuario:
        user = create_local_user(email, PASSWORD)
        user.plano = "pro"
        user.pro_until = utc_now() + timedelta(days=30)
        db.session.commit()

        return user

    def browser(self, user: Usuario | None = None):
        g.pop("_login_user", None)

        return self.qa.visitor(user_id=user.id if user else None)

    def create(self, user: Usuario | None = None, **form) -> DocumentRequest:
        data = {"title": "Documentos da Maria", "items": "RG\nComprovante", "validity": "7", **form}
        response = self.browser(user or self.owner).post("/pedidos", data=with_csrf(data))
        self.assertEqual(302, response.status_code)

        return db.session.get(DocumentRequest, response.location.rsplit("/", 1)[-1])

    def send(
        self,
        document_request: DocumentRequest,
        *files: tuple[str, bytes],
        position: int = 0,
        headers: dict[str, str] | None = None,
    ):
        item_id = document_request.items[position].id
        uploads = [(io.BytesIO(content), name) for name, content in files]

        return self.browser().post(
            f"/enviar/{document_request.token}/documentos/{item_id}",
            data=with_csrf({"files": uploads}),
            headers=JSON if headers is None else headers,
        )

    def post_public(self, document_request: DocumentRequest, path: str):
        return self.browser().post(
            f"/enviar/{document_request.token}/{path}",
            data=with_csrf(),
            headers=JSON,
        )

    def stored_files(self, document_request: DocumentRequest) -> list[Path]:
        folder = self.storage / document_request.id

        return sorted(folder.iterdir()) if folder.is_dir() else []

    def expire(self, document_request: DocumentRequest) -> None:
        document_request.expires_at = utc_now() - timedelta(minutes=1)
        db.session.commit()


class CreateRequestTests(DocumentRequestTestCase):
    def test_owner_creates_a_request(self) -> None:
        created = self.create(items="RG\n  CPF \n\nrg\nComprovante  de residência", validity="3")

        self.assertEqual(["RG", "CPF", "Comprovante de residência"], [item.label for item in created.items])
        self.assertEqual(
            brazil_date_label(utc_now() + timedelta(days=3)),
            brazil_date_label(as_utc(created.expires_at)),
        )
        self.assertGreaterEqual(len(created.token), 32)

    def test_only_pro_can_create(self) -> None:
        free = create_local_user(STRANGER, PASSWORD)
        page = self.browser(free).get("/pedidos")
        created = self.browser(free).post("/pedidos", data=with_csrf({"title": "A", "items": "RG"}))

        self.assertIn("/planos", page.location)
        self.assertIn("/planos", created.location)
        self.assertEqual(0, DocumentRequest.query.count())

    def test_form_starts_empty(self) -> None:
        page = self.browser(self.owner).get("/pedidos")

        self.assertRegex(page.text, r'<textarea id="request-items"[^>]*></textarea>')
        self.assertRegex(page.text, r'<textarea id="request-message"[^>]*></textarea>')

    def test_wrong_form_keeps_what_was_typed(self) -> None:
        too_many = "\n".join(f"Documento {number}" for number in range(21))

        for form, message in (
            ({"title": " ", "items": "RG"}, "Dê um nome para o pedido."),
            ({"title": "Maria", "items": " \n "}, "Escreva pelo menos um documento"),
            ({"title": "Maria", "items": too_many}, "Cada pedido aceita até 20 documentos."),
        ):
            with self.subTest(message=message):
                response = self.browser(self.owner).post("/pedidos", data=with_csrf(form))

                self.assertEqual(400, response.status_code)
                self.assertIn(message, response.text)
                self.assertIn(form["items"].split("\n")[0].strip(), response.text)

        self.assertEqual(0, DocumentRequest.query.count())

    def test_strange_validity_uses_the_default(self) -> None:
        created = self.create(validity="999")

        self.assertEqual(
            brazil_date_label(utc_now() + timedelta(days=7)),
            brazil_date_label(as_utc(created.expires_at)),
        )

    def test_account_has_a_limit_of_open_requests(self) -> None:
        with patch.object(request_service, "MAX_ACTIVE_REQUESTS", 1):
            self.create()
            response = self.browser(self.owner).post("/pedidos", data=with_csrf({"title": "B", "items": "RG"}))

        self.assertEqual(400, response.status_code)
        self.assertEqual(1, DocumentRequest.query.count())

    def test_login_and_csrf_are_required(self) -> None:
        self.assertIn("/login", self.browser().get("/pedidos").location)
        self.assertEqual(400, self.browser(self.owner).post("/pedidos", data={"title": "A"}).status_code)


class OwnerPageTests(DocumentRequestTestCase):
    def test_page_shows_link_and_whatsapp(self) -> None:
        created = self.create()
        page = self.browser(self.owner).get(f"/pedidos/{created.id}")

        self.assertIn(f"/enviar/{created.token}", page.text)
        self.assertIn("https://wa.me/?text=", page.text)
        self.assertIn("noindex", page.headers["X-Robots-Tag"])

    def test_other_accounts_get_404(self) -> None:
        created = self.create()
        stranger = self.browser(self.pro_user(STRANGER))

        self.assertEqual(404, stranger.get(f"/pedidos/{created.id}").status_code)

        for action in ("baixar", "apagar", "reabrir"):
            with self.subTest(action=action):
                response = stranger.post(f"/pedidos/{created.id}/{action}", data=with_csrf())

                self.assertEqual(404, response.status_code)

        self.assertEqual(1, DocumentRequest.query.count())

    def test_delete_removes_rows_and_files(self) -> None:
        created = self.create()
        request_id, token = created.id, created.token
        self.send(created, ("rg.jpg", photo_bytes()))
        self.assertTrue((self.storage / request_id).is_dir())

        self.browser(self.owner).post(f"/pedidos/{request_id}/apagar", data=with_csrf())

        self.assertEqual(0, DocumentRequest.query.count())
        self.assertEqual(0, DocumentRequestFile.query.count())
        self.assertFalse((self.storage / request_id).exists())
        self.assertEqual(404, self.browser().get(f"/enviar/{token}").status_code)

    def test_account_that_left_pro_still_reaches_its_requests(self) -> None:
        created = self.create()
        self.owner.pro_until = utc_now() - timedelta(days=1)
        db.session.commit()
        page = self.browser(self.owner).get("/pedidos")

        self.assertEqual(200, page.status_code)
        self.assertIn(created.title, page.text)
        self.assertNotIn('name="items"', page.text)

    def test_reopen_accepts_files_again(self) -> None:
        created = self.create()
        self.send(created, ("rg.jpg", photo_bytes()))
        self.post_public(created, "terminar")
        self.assertEqual(400, self.send(created, ("outro.jpg", photo_bytes())).status_code)

        self.browser(self.owner).post(f"/pedidos/{created.id}/reabrir", data=with_csrf())

        self.assertEqual(200, self.send(created, ("outro.jpg", photo_bytes())).status_code)


class SenderPageTests(DocumentRequestTestCase):
    def test_page_shows_who_asked_and_the_warning(self) -> None:
        created = self.create(message="Frente e verso <b>")
        page = self.browser().get(f"/enviar/{created.token}")

        self.assertIn(OWNER, page.text)
        self.assertIn("Só envie se você conhece essa pessoa.", page.text)
        self.assertIn("Frente e verso &lt;b&gt;", page.text)
        self.assertIn(brazil_date_label(as_utc(created.expires_at)), page.text)

    def test_page_is_private(self) -> None:
        response = self.browser().get(f"/enviar/{self.create().token}")

        self.assertIn("noindex", response.headers["X-Robots-Tag"])
        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertEqual("same-origin", response.headers["Referrer-Policy"])

    def test_unknown_and_expired_links_look_the_same(self) -> None:
        created = self.create()
        token, item_id = created.token, created.items[0].id
        self.expire(created)
        expired = self.browser().get(f"/enviar/{token}")
        unknown = self.browser().get("/enviar/nao-existe")

        self.assertEqual((404, 404), (expired.status_code, unknown.status_code))
        self.assertIn("Este link não vale mais", expired.text)
        self.assertEqual(
            expired.text.replace(token, ""),
            unknown.text.replace("nao-existe", ""),
        )
        self.assertEqual(
            404,
            self.browser().post(f"/enviar/{token}/documentos/{item_id}", data=with_csrf()).status_code,
        )

    def test_receives_photos_and_pdf(self) -> None:
        created = self.create()
        response = self.send(
            created,
            ("frente.jpg", photo_bytes()),
            ("verso.png", photo_bytes("PNG")),
            ("foto.webp", photo_bytes("WEBP")),
            ("conta.pdf", pdf_bytes()),
        )

        self.assertEqual(200, response.status_code, response.text)
        self.assertEqual(4, len(self.stored_files(created)))
        self.assertTrue(all("frente" not in path.name for path in self.stored_files(created)))

    def test_real_content_decides_the_type(self) -> None:
        created = self.create()

        self.assertEqual(200, self.send(created, ("foto.jpg", photo_bytes("PNG"))).status_code)
        self.assertEqual(".png", self.stored_files(created)[0].suffix)

    def test_refuses_what_is_not_a_document(self) -> None:
        created = self.create()

        for name, content in (
            ("virus.pdf", b"MZ\x90\x00 programa"),
            ("pagina.html", b"<script>alert(1)</script>"),
            ("quebrada.jpg", b"\xff\xd8\xff\xe0" + b"0" * 200),
            ("vazio.pdf", b""),
        ):
            with self.subTest(name=name):
                response = self.send(created, (name, content))

                self.assertEqual(400, response.status_code)
                self.assertTrue(response.json["error"])

        self.assertEqual([], self.stored_files(created))
        self.assertEqual(0, DocumentRequestFile.query.count())

    def test_one_bad_file_discards_the_whole_upload(self) -> None:
        created = self.create()
        response = self.send(created, ("boa.jpg", photo_bytes()), ("ruim.jpg", b"\xff\xd8\xff\xe0" + b"0" * 200))

        self.assertEqual(400, response.status_code)
        self.assertEqual([], self.stored_files(created))

    def test_limits_leave_nothing_behind(self) -> None:
        created = self.create()
        size = len(photo_bytes())

        for limit, value in (
            ("MAX_FILES_PER_ITEM", 1),
            ("MAX_FILE_BYTES", size - 1),
            ("MAX_REQUEST_BYTES", size + 1),
            ("MAX_ACCOUNT_BYTES", size + 1),
        ):
            with self.subTest(limit=limit), patch.object(request_files, limit, value):
                response = self.send(created, ("a.jpg", photo_bytes()), ("b.jpg", photo_bytes()))

                self.assertEqual(400, response.status_code)
                self.assertEqual([], self.stored_files(created))

    def test_account_limit_counts_every_request(self) -> None:
        first, second = self.create(), self.create(title="Outro")
        self.send(first, ("a.jpg", photo_bytes()))

        with patch.object(request_files, "MAX_ACCOUNT_BYTES", len(photo_bytes()) + 1):
            self.assertEqual(400, self.send(second, ("b.jpg", photo_bytes())).status_code)

    def test_item_of_another_request_is_refused(self) -> None:
        mine, other = self.create(), self.create(title="Outro")
        response = self.browser().post(
            f"/enviar/{mine.token}/documentos/{other.items[0].id}",
            data=with_csrf({"files": [(io.BytesIO(photo_bytes()), "a.jpg")]}),
        )

        self.assertEqual(404, response.status_code)

    def test_sender_removes_only_files_of_this_link(self) -> None:
        mine, other = self.create(), self.create(title="Outro")
        self.send(mine, ("a.jpg", photo_bytes()))
        self.send(other, ("b.jpg", photo_bytes()))
        mine_id, other_id = mine.items[0].files[0].id, other.items[0].files[0].id

        self.post_public(mine, f"arquivos/{other_id}/remover")
        self.assertEqual(1, len(self.stored_files(other)))

        self.post_public(mine, f"arquivos/{mine_id}/remover")
        self.assertEqual([], self.stored_files(mine))

    def test_received_files_cannot_be_downloaded_by_the_link(self) -> None:
        created = self.create()
        self.send(created, ("rg-da-maria.jpg", photo_bytes()))
        file = created.items[0].files[0]
        page = self.browser().get(f"/enviar/{created.token}")

        self.assertNotIn("rg-da-maria", page.text)
        self.assertNotIn(file.storage_filename, page.text)
        self.assertIn(
            self.browser().get(f"/enviar/{created.token}/arquivos/{file.id}").status_code,
            (404, 405),
        )

    def test_finish_needs_a_file_and_closes_the_link(self) -> None:
        created = self.create()
        self.assertEqual(400, self.post_public(created, "terminar").status_code)

        self.send(created, ("a.jpg", photo_bytes()))
        self.assertEqual(200, self.post_public(created, "terminar").status_code)
        page = self.browser().get(f"/enviar/{created.token}")

        self.assertIn("Pronto, tudo enviado", page.text)
        self.assertEqual(400, self.send(created, ("b.jpg", photo_bytes())).status_code)
        self.assertEqual(1, len(self.stored_files(created)))

    def test_finish_warns_the_owner_by_email(self) -> None:
        self.app.config["MAIL"] = MailSettings(username="suporte@example.com", password="app-password")
        created = self.create()
        self.send(created, ("a.jpg", photo_bytes()))

        with patch("Blueprints.document_requests.routes.send_in_background") as send:
            self.post_public(created, "terminar")
            self.post_public(created, "terminar")

        message = send.call_args.args[1]
        self.assertEqual(1, send.call_count)
        self.assertEqual(OWNER, message["To"])
        self.assertIn(f"/pedidos/{created.id}", message.get_content())

    def test_works_without_javascript(self) -> None:
        created = self.create()
        browser = self.browser()
        response = browser.post(
            f"/enviar/{created.token}/documentos/{created.items[0].id}",
            data=with_csrf({"files": [(io.BytesIO(b"texto"), "a.jpg")]}),
            headers={"Accept": "text/html,*/*"},
        )

        self.assertEqual(302, response.status_code)
        self.assertIn("não é uma foto nem um PDF", browser.get(response.location).text)

    def test_public_upload_needs_csrf(self) -> None:
        created = self.create()
        response = self.browser().post(f"/enviar/{created.token}/documentos/{created.items[0].id}")

        self.assertEqual(400, response.status_code)


class DownloadTests(DocumentRequestTestCase):
    def test_download_goes_through_the_queue(self) -> None:
        created = self.create(title="Maria / José")
        self.send(created, ("rg.jpg", photo_bytes()))

        with patch(SUBMIT_JOB):
            response = self.browser(self.owner).post(f"/pedidos/{created.id}/baixar", data=with_csrf())

        job = ConversionJob.query.one()
        self.assertIn(f"/conversions/{job.id}", response.location)
        self.assertEqual("requested_documents", job.tool_name)
        self.assertEqual(self.owner.id, job.user_id)
        self.assertTrue(job.output_filename.endswith(".zip"))
        self.assertEqual(1, len(self.stored_files(created)))

        convert_requested_documents(job.input_path, job.output_path, job.options)

        with zipfile.ZipFile(job.output_path) as archive:
            self.assertEqual(["01_RG.pdf"], archive.namelist())

    def test_empty_request_has_nothing_to_download(self) -> None:
        created = self.create()
        self.browser(self.owner).post(f"/pedidos/{created.id}/baixar", data=with_csrf())

        self.assertEqual(0, ConversionJob.query.count())


class CleanupTests(DocumentRequestTestCase):
    def test_expired_requests_and_orphan_folders_are_removed(self) -> None:
        expired, alive = self.create(), self.create(title="Ativo")
        self.send(expired, ("a.jpg", photo_bytes()))
        self.send(alive, ("b.jpg", photo_bytes()))
        expired_id = expired.id
        orphan, recent = self.storage / "orfa", self.storage / "recente"
        orphan.mkdir()
        recent.mkdir()
        os.utime(orphan, (0, 0))
        os.utime(self.storage / alive.id, (0, 0))
        self.expire(expired)

        clean_expired_document_requests(self.app)

        self.assertEqual([alive.id], [row.id for row in DocumentRequest.query.all()])
        self.assertEqual(1, DocumentRequestFile.query.count())
        self.assertFalse((self.storage / expired_id).exists())
        self.assertFalse(orphan.exists())
        self.assertTrue(recent.exists())
        self.assertEqual(1, len(self.stored_files(alive)))


class RequestedDocumentsConverterTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.folder = Path(self.temp_dir.name)

    def convert(self, label: str, files: dict[str, bytes], position: int = 1) -> zipfile.ZipFile:
        for name, content in files.items():
            (self.folder / name).write_bytes(content)

        output = self.folder / "output.zip"
        documents = [{"position": position, "label": label, "files": list(files)}]
        convert_requested_documents(str(self.folder), str(output), {"documents": documents})
        archive = zipfile.ZipFile(output)
        self.addCleanup(archive.close)

        return archive

    def test_photos_and_pdf_become_one_upright_pdf(self) -> None:
        sideways = photo_bytes(size=(90, 60), exif=sideways_exif())
        archive = self.convert("RG", {"a.jpg": sideways, "b.pdf": pdf_bytes(), "c.png": photo_bytes("PNG")})

        self.assertEqual(["01_RG.pdf"], archive.namelist())

        with pymupdf.open(stream=archive.read("01_RG.pdf")) as document:
            self.assertEqual(3, document.page_count)
            self.assertGreater(document[0].rect.height, document[0].rect.width)
            self.assertIn("documento", document[1].get_text())

    def test_single_pdf_is_kept_untouched(self) -> None:
        content = pdf_bytes()
        archive = self.convert("Comprovante de residência", {"a.pdf": content}, position=12)

        self.assertEqual(["12_Comprovante_de_residência.pdf"], archive.namelist())
        self.assertEqual(content, archive.read(archive.namelist()[0]))

    def test_locked_pdf_goes_as_it_came(self) -> None:
        archive = self.convert("RG", {"a.jpg": photo_bytes(), "b.pdf": pdf_bytes(password="1234")})

        self.assertEqual(["01_RG.pdf", "01_RG_original_2.pdf"], archive.namelist())

    def test_label_cannot_escape_the_archive(self) -> None:
        archive = self.convert("../../etc/passwd", {"a.pdf": pdf_bytes()})

        self.assertNotIn("/", archive.namelist()[0])
        self.assertNotIn("\\", archive.namelist()[0])


if __name__ == "__main__":
    unittest.main()
