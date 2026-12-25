import io
import unittest
import zipfile
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from qa_seguranca_app import QaApp, with_csrf

from extensions import db
from models import ConversionJob, utc_now
from Blueprints.services.convertions_services.validation.file_security import (
    PROTECTED_OFFICE_MESSAGE,
    SIGNATURES,
    validate_saved_file,
    validate_upload_mime,
)
from Blueprints.services.convertions_services.validation.filenames import (
    MAX_FILENAME_BYTES,
    get_readable_filename,
    get_unique_filename,
)
from Blueprints.services.privacy.download_stream import build_content_disposition
from Blueprints.services.privacy.file_retention import cleanup_expired_conversion_files

SUBMIT_JOB = "Blueprints.services.convertions_services.upload_flow.job_submission.submit_conversion_job"


def zip_bytes(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)

    return buffer.getvalue()


class ReadableFilenameTests(unittest.TestCase):
    def test_accents_and_legal_symbols_are_kept(self) -> None:
        for filename in ("Petição inicial.docx", "Ação § 2º “réu”.pdf", "文档.docx"):
            with self.subTest(filename=filename):
                self.assertEqual(filename, get_readable_filename(filename))

    def test_decomposed_accents_from_mac_are_joined(self) -> None:
        self.assertEqual("Petição.pdf", get_readable_filename("Petic\u0327a\u0303o.pdf"))

    def test_dangerous_names_become_safe(self) -> None:
        cases = {
            "../../etc/passwd": "passwd",
            "C:\\Users\\ana\\contrato.pdf": "contrato.pdf",
            "a\r\nSet-Cookie: x=1.pdf": "a Set-Cookie_ x=1.pdf",
            "contrato\u202efdp.exe": "contratofdp.exe",
            'a"b<c>.pdf': "a_b_c_.pdf",
            "con.pdf": "con_.pdf",
            "..": "",
            "\x00": "",
        }

        for filename, expected in cases.items():
            with self.subTest(filename=filename):
                self.assertEqual(expected, get_readable_filename(filename))

    def test_long_name_keeps_the_extension(self) -> None:
        filename = get_readable_filename(f"{'ção' * 200}.docx")

        self.assertTrue(filename.endswith(".docx"))
        self.assertLessEqual(len(filename.encode("utf-8")), MAX_FILENAME_BYTES)

    def test_repeated_names_do_not_collide(self) -> None:
        used: set[str] = set()

        names = [get_unique_filename("Ação.pdf", used) for _index in range(3)]

        self.assertEqual(["Ação.pdf", "Ação_2.pdf", "Ação_3.pdf"], names)

    def test_download_header_has_ascii_and_utf8_names(self) -> None:
        header = build_content_disposition("Petição inicial.pdf")

        self.assertIn('filename="Peticao_inicial.pdf"', header)
        self.assertIn("filename*=UTF-8''Peti%C3%A7%C3%A3o%20inicial.pdf", header)


class SignatureTests(unittest.TestCase):
    def test_formats_that_had_no_signature_are_checked(self) -> None:
        for extension in ("webm", "docx", "xlsx", "pptx"):
            with self.subTest(extension=extension):
                self.assertFalse(SIGNATURES[extension](b"MZ executavel"))

    def test_real_variations_are_accepted(self) -> None:
        cases = (
            ("pdf", b"\r\n\xef\xbb\xbf%PDF-1.7"),
            ("doc", b"{\\rtf1 peticao"),
            ("mov", b"\x00\x00\x00\x08wide\x00\x00"),
            *(("mov", b"\x00\x00\x00\x08" + atom) for atom in (b"ftyp", b"moov", b"mdat", b"free", b"skip")),
            *(("aac", bytes((0xFF, second, 0x50))) for second in (0xF0, 0xF1, 0xF8, 0xF9)),
            ("aac", b"ID3\x04"),
            ("heic", b"\x00\x00\x00\x18ftypheis"),
            ("webm", b"\x1a\x45\xdf\xa3"),
        )

        for extension, data in cases:
            with self.subTest(extension=extension, data=data):
                self.assertTrue(SIGNATURES[extension](data))


BROWSER_MIME_TYPES = {
    "aac": ("audio/aac", "audio/x-aac", "audio/vnd.dlna.adts", "audio/aacp", "audio/x-m4a"),
    "avi": ("video/avi", "video/x-msvideo", "video/msvideo", "video/vnd.avi"),
    "csv": ("text/csv", "application/vnd.ms-excel", "text/comma-separated-values", "text/plain"),
    "doc": ("application/msword", "application/vnd.ms-word", "application/rtf"),
    "docx": (
        "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        "application/x-zip-compressed",
        "application/zip",
    ),
    "flac": ("audio/flac", "audio/x-flac"),
    "heic": ("image/heic", "image/heif", "image/heic-sequence", "image/heif-sequence"),
    "htm": ("text/html", "application/xhtml+xml"),
    "html": ("text/html", "application/xhtml+xml"),
    "jpeg": ("image/jpeg", "image/pjpeg", "image/jpg"),
    "jpg": ("image/jpeg", "image/pjpeg", "image/jpg"),
    "json": ("application/json", "text/json"),
    "md": ("text/markdown", "text/x-markdown", "text/plain"),
    "mkv": ("video/matroska", "video/x-matroska", "application/x-matroska"),
    "mov": ("video/quicktime",),
    "mp3": ("audio/mpeg", "audio/mp3", "audio/x-mp3", "audio/mpeg3"),
    "mp4": ("video/mp4", "audio/mp4", "video/x-m4v", "application/mp4"),
    "odp": ("application/vnd.oasis.opendocument.presentation", "application/zip"),
    "ods": ("application/vnd.oasis.opendocument.spreadsheet", "application/zip"),
    "odt": ("application/vnd.oasis.opendocument.text", "application/x-vnd.oasis.opendocument.text"),
    "ogg": ("audio/ogg", "video/ogg", "application/ogg", "audio/opus", "audio/x-vorbis+ogg"),
    "pdf": ("application/pdf", "application/x-pdf"),
    "png": ("image/png", "image/x-png"),
    "ppt": ("application/vnd.ms-powerpoint", "application/mspowerpoint"),
    "pptx": (
        "application/vnd.openxmlformats-officedocument.presentationml.presentation",
        "application/x-zip-compressed",
    ),
    "svg": ("image/svg+xml", "text/xml", "application/xml"),
    "txt": ("text/plain",),
    "wav": ("audio/wav", "audio/x-wav", "audio/wave", "audio/vnd.wave"),
    "webm": ("video/webm", "audio/webm"),
    "webp": ("image/webp",),
    "wma": ("audio/x-ms-wma", "video/x-ms-asf"),
    "xls": ("application/vnd.ms-excel", "application/x-msexcel", "application/excel"),
    "xlsx": (
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        "application/x-zip-compressed",
    ),
    "zip": ("application/zip", "application/x-zip-compressed", "application/x-zip"),
}


class MimeTypeTests(unittest.TestCase):
    def is_accepted(self, extension: str, mimetype: str) -> bool:
        return validate_upload_mime(SimpleNamespace(mimetype=mimetype), extension)[0]

    def test_names_used_by_browsers_and_systems_are_accepted(self) -> None:
        for extension, mimetypes in BROWSER_MIME_TYPES.items():
            for mimetype in ("", "application/octet-stream", *mimetypes):
                with self.subTest(extension=extension, mimetype=mimetype):
                    self.assertTrue(self.is_accepted(extension, mimetype))

    def test_another_kind_of_file_is_refused(self) -> None:
        for extension, mimetype in (
            ("pdf", "text/html"),
            ("png", "video/mp4"),
            ("mkv", "image/png"),
            ("docx", "application/pdf"),
        ):
            with self.subTest(extension=extension, mimetype=mimetype):
                self.assertFalse(self.is_accepted(extension, mimetype))


class SavedFileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.qa = QaApp()
        self.folder = Path(self.qa.temp_dir.name)

    def tearDown(self) -> None:
        self.qa.close()

    def validate(self, extension: str, content: bytes) -> tuple[bool, str | None]:
        path = self.folder / f"arquivo.{extension}"
        path.write_bytes(content)

        return validate_saved_file(str(path), extension)

    def test_open_document_bomb_is_refused(self) -> None:
        bomb = zip_bytes({"content.xml": b"0" * (20 * 1024 * 1024)})

        for extension in ("odt", "ods", "odp"):
            with self.subTest(extension=extension):
                self.assertFalse(self.validate(extension, bomb)[0])

    def test_open_document_needs_its_structure(self) -> None:
        self.assertFalse(self.validate("odt", zip_bytes({"qualquer.txt": b"x"}))[0])
        self.assertTrue(self.validate("odt", zip_bytes({"content.xml": b"<x/>"}))[0])

    def test_password_protected_office_has_a_clear_message(self) -> None:
        protected_docx = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 600
        protected_odt = zip_bytes(
            {
                "content.xml": b"cifrado",
                "META-INF/manifest.xml": b"<manifest:encryption-data/>",
            }
        )

        self.assertEqual((False, PROTECTED_OFFICE_MESSAGE), self.validate("docx", protected_docx))
        self.assertEqual((False, PROTECTED_OFFICE_MESSAGE), self.validate("odt", protected_odt))

    def test_large_presentation_with_many_parts_is_accepted(self) -> None:
        entries = {f"ppt/slides/slide{index}.xml": b"<x/>" for index in range(1500)}
        entries["[Content_Types].xml"] = b"<x/>"

        self.assertEqual((True, None), self.validate("pptx", zip_bytes(entries)))


class UploadAndDownloadTests(unittest.TestCase):
    def setUp(self) -> None:
        self.qa = QaApp()
        self.client = self.qa.visitor()

    def tearDown(self) -> None:
        self.qa.close()

    def upload(self, route: str, files: list[tuple[str, bytes]]):
        uploads = [(io.BytesIO(content), name) for name, content in files]

        with patch(SUBMIT_JOB):
            return self.client.post(
                route,
                data=with_csrf({"file": uploads}),
                content_type="multipart/form-data",
            )

    def test_converted_file_keeps_the_readable_name(self) -> None:
        self.upload("/convert/txt-to-pdf", [("Petição inicial.txt", b"texto")])

        with self.qa.app.app_context():
            job = ConversionJob.query.one()

        self.assertEqual("Petição inicial.txt", job.original_filename)
        self.assertEqual("Petição inicial.pdf", job.output_filename)

    def test_mkv_sent_by_edge_is_accepted_by_both_tools(self) -> None:
        for route in ("/convert/mkv-to-mp4", "/convert/files-to-zip"):
            with self.subTest(route=route), patch(SUBMIT_JOB):
                video = (io.BytesIO(b"\x1a\x45\xdf\xa3" + b"\x00" * 64), "audiência.mkv", "video/matroska")
                response = self.client.post(
                    route,
                    data=with_csrf({"file": video}),
                    content_type="multipart/form-data",
                )

                self.assertEqual(302, response.status_code)

    def test_zip_tool_receives_readable_and_unique_names(self) -> None:
        uploads = [(io.BytesIO(b"texto"), "Petição § 1º.txt") for _index in range(2)]

        with patch(SUBMIT_JOB) as submit:
            self.client.post(
                "/convert/files-to-zip",
                data=with_csrf({"file": uploads}),
                content_type="multipart/form-data",
            )

        names = submit.call_args.args[3]["archive_filenames"].values()
        self.assertEqual(["Petição § 1º.txt", "Petição § 1º_2.txt"], list(names))

    def test_files_of_a_refused_batch_do_not_stay_on_disk(self) -> None:
        response = self.upload(
            "/convert/txt-to-pdf",
            [("bom.txt", b"texto"), ("ruim.txt", b"\x00\x00binario")],
        )

        self.assertEqual(400, response.status_code)
        self.assertEqual([], list(self.qa.conversions_root.iterdir()))

    def test_complete_download_removes_the_file(self) -> None:
        job_id = self.qa.add_job("done")

        response = self.client.get(f"/conversions/{job_id}/download")

        self.assertEqual(b"resultado", response.data)
        response.close()

        self.assertIn("no-store", response.headers["Cache-Control"])
        self.assertFalse((self.qa.conversions_root / job_id).exists())
        self.assertEqual("arquivo_removido", self.qa.job(job_id).original_filename)

    def test_head_request_does_not_consume_the_file(self) -> None:
        job_id = self.qa.add_job("done")

        self.client.head(f"/conversions/{job_id}/download").close()

        self.assertEqual(b"resultado", self.client.get(f"/conversions/{job_id}/download").data)

    def test_interrupted_download_can_be_tried_again(self) -> None:
        job_id = self.qa.add_job("done", content=b"x" * (3 * 1024 * 1024))

        response = self.client.get(f"/conversions/{job_id}/download", buffered=False)
        next(response.iter_encoded())
        response.close()

        self.assertEqual(3 * 1024 * 1024, len(self.client.get(f"/conversions/{job_id}/download").data))

    def test_batch_zip_keeps_names_and_leaves_nothing_behind(self) -> None:
        job_ids = [self.qa.add_job("done") for _index in range(2)]
        url = f"/conversions/batch/{','.join(job_ids)}/download"

        self.client.head(url).close()
        response = self.client.get(url)
        content = response.data
        response.close()

        with zipfile.ZipFile(io.BytesIO(content)) as archive:
            self.assertEqual(["Petição inicial.pdf", "Petição inicial_2.pdf"], archive.namelist())

        self.assertEqual([], list(self.qa.conversions_root.iterdir()))

    def test_another_visitor_reaches_nothing(self) -> None:
        job_id = self.qa.add_job("done")
        stranger = self.qa.visitor("visitante-b")

        for path in ("", "/status", "/download"):
            self.assertEqual(404, stranger.get(f"/conversions/{job_id}{path}").status_code)

        for path in ("", "/download"):
            self.assertEqual(404, stranger.get(f"/conversions/batch/{job_id}{path}").status_code)

    def test_odd_job_id_is_not_found(self) -> None:
        self.assertEqual(404, self.client.get("/conversions/%00abc").status_code)

    def test_expired_files_are_removed_and_already_clean_jobs_are_not_loaded_again(self) -> None:
        old = utc_now() - timedelta(minutes=30)
        job_id = self.qa.add_job("done", finished_at=old)

        with self.qa.app.app_context():
            cleanup_expired_conversion_files(self.qa.app)

        self.assertFalse((self.qa.conversions_root / job_id).exists())

        with (
            self.qa.app.app_context(),
            patch("Blueprints.services.privacy.file_retention.remove_and_anonymize_job_files") as remove,
        ):
            cleanup_expired_conversion_files(self.qa.app)

        remove.assert_not_called()

    def test_file_that_could_not_be_removed_is_tried_again_later(self) -> None:
        old = utc_now() - timedelta(minutes=30)
        job_id = self.qa.add_job("done", finished_at=old)

        with self.qa.app.app_context():
            with patch("Blueprints.services.privacy.file_retention.shutil.rmtree", side_effect=OSError), patch(
                "Blueprints.services.privacy.file_retention.os.remove", side_effect=OSError
            ):
                cleanup_expired_conversion_files(self.qa.app)

            cleanup_expired_conversion_files(self.qa.app)

        self.assertFalse((self.qa.conversions_root / job_id).exists())


if __name__ == "__main__":
    unittest.main()
