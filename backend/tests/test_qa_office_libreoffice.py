import subprocess
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import pymupdf
from docx import Document


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents import docx_to_pdf_service, libreoffice_service, office_process
from Blueprints.services.convertions_services.documents.docx_to_pdf_service import convert_docx_pdf
from Blueprints.services.convertions_services.documents.office_password import (
    ProtectedOfficeFileError,
    has_office_password,
)
from Blueprints.services.convertions_services.documents.office_profiles import (
    OfficeProfilePool,
    build_profile_settings,
)


LOAD_ERROR = b"Error: source file could not be loaded\n"


def has_libreoffice() -> bool:
    try:
        return bool(libreoffice_service.find_office_converter())
    except RuntimeError:
        return False


class FakeOffice:
    def __init__(self, failures: list[object] | None = None) -> None:
        self.failures = failures or []
        self.commands: list[list[str]] = []
        self.active_profiles: set[str] = set()
        self.max_active = 0
        self.lock = threading.Lock()

    def run(self, command, timeout) -> bytes:
        profile = command[1]

        with self.lock:
            if profile in self.active_profiles:
                raise AssertionError("Perfil usado por duas conversoes ao mesmo tempo")

            self.active_profiles.add(profile)
            self.max_active = max(self.max_active, len(self.active_profiles))
            self.commands.append(command)
            failure = self.failures.pop(0) if self.failures else None

        try:
            time.sleep(0.02)
            return self.finish(command, failure)
        finally:
            with self.lock:
                self.active_profiles.remove(profile)

    def finish(self, command, failure) -> bytes:
        if isinstance(failure, Exception):
            raise failure

        if failure is not None:
            return failure

        result_dir = Path(command[command.index("--outdir") + 1])
        (result_dir / "documento.pdf").write_bytes(b"%PDF-1.7")

        return b""


class IsolatedProfileTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)
        self.source = self.root / "input.doc"
        self.source.write_bytes(b"doc")
        self.pool = OfficeProfilePool(2)

    def convert(self, office: FakeOffice, output_name: str = "saida.pdf") -> Path:
        output = self.root / output_name

        with (
            patch.object(libreoffice_service, "find_office_converter", return_value="soffice"),
            patch.object(libreoffice_service, "run_office_process", office.run),
            patch.object(libreoffice_service, "office_profiles", self.pool),
        ):
            libreoffice_service.run_libreoffice_conversion(self.source, output, "pdf")

        return output

    def test_parallel_conversions_never_share_a_profile(self) -> None:
        office = FakeOffice()

        with (
            patch.object(libreoffice_service, "find_office_converter", return_value="soffice"),
            patch.object(libreoffice_service, "run_office_process", office.run),
            patch.object(libreoffice_service, "office_profiles", self.pool),
        ):
            threads = [
                threading.Thread(
                    target=libreoffice_service.run_libreoffice_conversion,
                    args=(self.source, self.root / f"{index}.pdf", "pdf"),
                )
                for index in range(8)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

        self.assertEqual(8, len(list(self.root.glob("*.pdf"))))
        self.assertEqual(2, office.max_active)

    def test_failure_with_a_used_profile_is_retried_with_a_new_one(self) -> None:
        first_office = FakeOffice()
        self.convert(first_office)
        profile = Path(self.pool._root) / "profile-0"
        (profile / "user" / "extensions").mkdir()
        office = FakeOffice(failures=[subprocess.CalledProcessError(77, ["soffice"])])

        output = self.convert(office, "repetida.pdf")

        self.assertTrue(output.exists())
        self.assertEqual(2, len(office.commands))
        self.assertFalse((profile / "user" / "extensions").exists())

    def test_unreadable_file_fails_once_without_technical_message(self) -> None:
        office = FakeOffice(failures=[LOAD_ERROR])

        with self.assertRaisesRegex(RuntimeError, "Nao foi possivel converter este arquivo"):
            self.convert(office)

        self.assertEqual(1, len(office.commands))

    def test_timeout_is_not_hidden_by_another_error(self) -> None:
        office = FakeOffice(failures=[subprocess.TimeoutExpired(["soffice"], 1)])

        with self.assertRaises(subprocess.TimeoutExpired):
            self.convert(office)

    def test_profile_blocks_macros_links_and_network(self) -> None:
        settings = build_profile_settings()

        for name in (
            "DisableMacrosExecution",
            "DisableActiveContent",
            "BlockUntrustedRefererLinks",
            "ooInetHTTPProxyName",
            "ooInetHTTPSProxyName",
        ):
            self.assertIn(name, settings)


class OfficeProcessTests(unittest.TestCase):
    def test_timeout_kills_the_whole_process_tree(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            heartbeat = Path(temp_dir) / "vivo.txt"
            child = f"import time\nwhile True:\n    open({str(heartbeat)!r}, 'a').write('x')\n    time.sleep(0.05)"
            parent = f"import subprocess, sys\nsubprocess.run([sys.executable, '-c', {child!r}])"

            with self.assertRaises(subprocess.TimeoutExpired):
                office_process.run_office_process([sys.executable, "-c", parent], 3)

            time.sleep(0.3)
            size_after_timeout = heartbeat.stat().st_size
            time.sleep(0.5)

            self.assertGreater(size_after_timeout, 0)
            self.assertEqual(size_after_timeout, heartbeat.stat().st_size)

    def test_secrets_are_not_passed_to_the_office_process(self) -> None:
        environment = office_process.get_office_environment(
            {"PATH": "/usr/bin", "LC_ALL": "pt_BR.UTF-8", "SECRET_KEY": "x", "DATABASE_URL": "y"}
        )

        self.assertEqual({"PATH": "/usr/bin", "LC_ALL": "pt_BR.UTF-8"}, environment)


class OfficePasswordTests(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def write_ole(self, content: bytes) -> Path:
        path = self.root / "arquivo.doc"
        path.write_bytes(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1".ljust(512, b"\0") + content)

        return path

    def test_detects_protected_files(self) -> None:
        odt = self.root / "a.odt"
        with zipfile.ZipFile(odt, "w") as archive:
            archive.writestr("META-INF/manifest.xml", "<manifest:encryption-data/>")

        self.assertTrue(has_office_password(odt))
        self.assertTrue(has_office_password(self.write_ole(b"\xec\xa5\xc1\x00".ljust(10, b"\0") + b"\x00\x01")))
        self.assertTrue(has_office_password(self.write_ole("EncryptedPackage".encode("utf-16-le"))))

    def test_common_files_are_not_reported_as_protected(self) -> None:
        self.assertFalse(has_office_password(self.write_ole(b"\xec\xa5\xc1\x00".ljust(10, b"\0") + b"\xf0\x12")))
        self.assertFalse(has_office_password(self.root / "inexistente.doc"))


class DocxToPdfFallbackTests(unittest.TestCase):
    def convert_with_failure(self, document, error: Exception) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "peticao.docx"
            document.save(source)

            with (
                patch.object(docx_to_pdf_service, "_convert_with_word", return_value=False),
                patch.object(docx_to_pdf_service, "run_libreoffice_conversion", side_effect=error),
            ):
                convert_docx_pdf(source, Path(temp_dir) / "peticao.pdf")

    def test_office_failure_never_becomes_a_lossy_pdf(self) -> None:
        for error in (libreoffice_service.OfficeConversionError(), ProtectedOfficeFileError()):
            with self.subTest(error=type(error).__name__), self.assertRaises(type(error)):
                self.convert_with_failure(Document(), error)

    def test_document_with_header_is_not_converted_without_office(self) -> None:
        document = Document()
        document.sections[0].header.paragraphs[0].text = "Escritório"

        with self.assertRaisesRegex(RuntimeError, "LibreOffice nao encontrado"):
            self.convert_with_failure(document, RuntimeError("LibreOffice nao encontrado."))


@unittest.skipUnless(has_libreoffice(), "LibreOffice ausente")
class RealLibreOfficeTests(unittest.TestCase):
    def test_petition_keeps_text_notes_and_accents_in_parallel(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            root = Path(temp_dir)
            document = Document()
            document.sections[0].header.paragraphs[0].text = "CONCEIÇÃO ADVOGADOS — OAB nº 1"
            document.add_paragraph("§ 1º A “parte autora” requer a condenação.")
            document.add_page_break()
            document.add_paragraph("Segunda página")
            document.save(root / "peticao.docx")
            threads = [
                threading.Thread(
                    target=libreoffice_service.run_libreoffice_conversion,
                    args=(root / "peticao.docx", root / f"{index}.pdf", "pdf"),
                )
                for index in range(3)
            ]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join()

            for index in range(3):
                with pymupdf.open(root / f"{index}.pdf") as pdf:
                    self.assertEqual(2, pdf.page_count)
                    self.assertIn("§ 1º A “parte autora” requer", pdf[0].get_text())
                    self.assertIn("CONCEIÇÃO ADVOGADOS", pdf[1].get_text())


if __name__ == "__main__":
    unittest.main()
