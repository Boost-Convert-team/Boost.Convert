import importlib
import subprocess
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest.mock import Mock, patch


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents import libreoffice_service


CONVERTERS = (
    ("doc_to_docx_service", "convert_doc_docx", "docx"),
    ("doc_to_pdf_service", "convert_doc_pdf", "pdf"),
    ("odp_to_pdf_service", "convert_odp_pdf", "pdf"),
    ("odp_to_pptx_service", "convert_odp_pptx", "pptx"),
    ("ods_to_pdf_service", "convert_ods_pdf", "pdf"),
    ("ods_to_xlsx_service", "convert_ods_xlsx", "xlsx"),
    ("odt_to_docx_service", "convert_odt_docx", "docx"),
    ("odt_to_pdf_service", "convert_odt_pdf", "pdf"),
    ("ppt_to_pdf_service", "convert_ppt_pdf", "pdf"),
    ("ppt_to_pptx_service", "convert_ppt_pptx", "pptx"),
    ("pptx_to_pdf_service", "convert_pptx_pdf", "pdf"),
    ("xls_to_pdf_service", "convert_xls_pdf", "pdf"),
    ("xls_to_xlsx_service", "convert_xls_xlsx", "xlsx"),
    ("xlsx_to_pdf_service", "convert_excel_pdf", "pdf"),
)


def import_converter(module_name: str) -> types.ModuleType:
    return importlib.import_module(
        f"Blueprints.services.convertions_services.documents.{module_name}"
    )


SPREADSHEET_PDF_MODULES = {"ods_to_pdf_service", "xls_to_pdf_service", "xlsx_to_pdf_service"}


class LibreOfficeServiceTests(unittest.TestCase):
    def test_find_office_converter_prefers_path_command(self) -> None:
        with patch.object(
            libreoffice_service.shutil,
            "which",
            return_value="/usr/bin/soffice",
        ) as which:
            converter = libreoffice_service.find_office_converter()

        self.assertEqual(converter, "/usr/bin/soffice")
        which.assert_called_once_with("soffice")

    def test_find_office_converter_uses_windows_fallback(self) -> None:
        with (
            patch.object(libreoffice_service.shutil, "which", return_value=None),
            patch.object(
                libreoffice_service.os.path,
                "exists",
                side_effect=[False, True],
            ),
        ):
            converter = libreoffice_service.find_office_converter()

        self.assertEqual(
            converter,
            r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        )

    def test_find_office_converter_raises_when_unavailable(self) -> None:
        with (
            patch.object(libreoffice_service.shutil, "which", return_value=None),
            patch.object(libreoffice_service.os.path, "exists", return_value=False),
        ):
            with self.assertRaisesRegex(RuntimeError, "LibreOffice nao encontrado"):
                libreoffice_service.find_office_converter()

    def test_find_converted_file_prefers_expected_filename(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            expected = Path(temp_dir) / "document.pdf"
            expected.touch()

            result = libreoffice_service.find_converted_file(
                temp_dir,
                "document.doc",
                "pdf",
            )

        self.assertEqual(result, str(expected))

    def test_find_converted_file_accepts_renamed_output(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            converted = Path(temp_dir) / "renamed.PDF"
            converted.touch()

            result = libreoffice_service.find_converted_file(
                temp_dir,
                "document.doc",
                "pdf",
            )

        self.assertEqual(result, str(converted))

    def test_run_libreoffice_conversion_isolates_profile_and_moves_result(self) -> None:
        commands = []

        def run(command: list[str], timeout: int) -> bytes:
            commands.append((command, timeout))
            output_dir = Path(command[command.index("--outdir") + 1])
            (output_dir / "documento.pdf").write_bytes(b"%PDF")
            return b""

        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "document.doc"
            output = Path(temp_dir) / "document.pdf"
            source.write_bytes(b"doc")

            with (
                patch.object(libreoffice_service, "find_office_converter", return_value="soffice"),
                patch.object(libreoffice_service, "run_office_process", run),
            ):
                libreoffice_service.run_libreoffice_conversion(source, output, "pdf")

            self.assertEqual(b"%PDF", output.read_bytes())

        command, timeout = commands[0]
        self.assertEqual(300, timeout)
        self.assertTrue(command[1].startswith("-env:UserInstallation=file:///"))
        self.assertEqual("pdf", command[command.index("--convert-to") + 1])
        self.assertTrue(command[-1].endswith("documento.doc"))

    def test_run_libreoffice_conversion_translates_process_error(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "document.doc"
            source.write_bytes(b"doc")

            with (
                patch.object(libreoffice_service, "find_office_converter", return_value="soffice"),
                patch.object(
                    libreoffice_service,
                    "run_office_process",
                    side_effect=subprocess.CalledProcessError(1, ["soffice"]),
                ),
                self.assertRaisesRegex(
                    RuntimeError,
                    "Nao foi possivel converter este arquivo com LibreOffice",
                ),
            ):
                libreoffice_service.run_libreoffice_conversion(source, Path(temp_dir) / "document.pdf", "pdf")

    def test_converter_entry_points_delegate_to_shared_service(self) -> None:
        for module_name, function_name, extension in CONVERTERS:
            if module_name in SPREADSHEET_PDF_MODULES:
                continue
            with self.subTest(module=module_name):
                module = import_converter(module_name)
                runner = Mock()

                with patch.object(module, "run_libreoffice_conversion", runner):
                    getattr(module, function_name)("input.file", "output.file")

                runner.assert_called_once_with(
                    "input.file",
                    "output.file",
                    extension,
                )

    def test_converter_modules_share_libreoffice_runner(self) -> None:
        module_names = [name for name, _function, _extension in CONVERTERS]
        module_names.append("docx_to_pdf_service")

        for module_name in module_names:
            with self.subTest(module=module_name):
                module = import_converter(module_name)
                self.assertIs(
                    module.run_libreoffice_conversion,
                    libreoffice_service.run_libreoffice_conversion,
                )

    def test_docx_converter_uses_libreoffice_when_word_is_unavailable(self) -> None:
        module = import_converter("docx_to_pdf_service")
        runner = Mock()
        fallback = Mock()
        docx2pdf = types.SimpleNamespace(
            convert=Mock(side_effect=RuntimeError("Word unavailable"))
        )

        with (
            patch.dict(sys.modules, {"docx2pdf": docx2pdf}),
            patch.object(module, "docx_needs_office_layout", return_value=False),
            patch.object(module, "convert_docx_to_pdf_fallback", fallback),
            patch.object(module, "run_libreoffice_conversion", runner),
            patch.object(module, "_has_pdf_output", return_value=True),
        ):
            module.convert_docx_pdf("input.docx", "output.pdf")

        runner.assert_called_once_with("input.docx", "output.pdf", "pdf")
        fallback.assert_not_called()

    def test_docx_converter_prefers_word_over_lossy_fallback(self) -> None:
        module = import_converter("docx_to_pdf_service")
        runner = Mock()
        fallback = Mock()
        docx2pdf = types.SimpleNamespace(convert=Mock())

        with (
            patch.dict(sys.modules, {"docx2pdf": docx2pdf}),
            patch.object(module, "run_libreoffice_conversion", runner),
            patch.object(module, "docx_needs_office_layout", return_value=False),
            patch.object(module, "convert_docx_to_pdf_fallback", fallback),
            patch.object(module, "_has_pdf_output", return_value=True),
        ):
            module.convert_docx_pdf("input.docx", "output.pdf")

        docx2pdf.convert.assert_called_once_with("input.docx", "output.pdf")
        runner.assert_not_called()
        fallback.assert_not_called()

    def test_docx_converter_uses_python_fallback_only_without_office(self) -> None:
        module = import_converter("docx_to_pdf_service")
        fallback = Mock()
        runner = Mock(side_effect=RuntimeError("LibreOffice nao encontrado."))
        docx2pdf = types.SimpleNamespace(
            convert=Mock(side_effect=RuntimeError("Word unavailable"))
        )

        with (
            patch.dict(sys.modules, {"docx2pdf": docx2pdf}),
            patch.object(module, "run_libreoffice_conversion", runner),
            patch.object(module, "docx_needs_office_layout", return_value=False),
            patch.object(module, "convert_docx_to_pdf_fallback", fallback),
            patch.object(module, "_has_pdf_output", return_value=True),
        ):
            module.convert_docx_pdf("input.docx", "output.pdf")

        fallback.assert_called_once_with("input.docx", "output.pdf")
        runner.assert_called_once_with("input.docx", "output.pdf", "pdf")

    def test_xlsx_converter_uses_python_fallback_without_office(self) -> None:
        module = import_converter("xlsx_to_pdf_service")
        fallback = Mock()
        runner = Mock(side_effect=RuntimeError("LibreOffice nao encontrado."))

        with (
            patch.object(module, "run_libreoffice_conversion", runner),
            patch.object(module, "convert_xlsx_to_pdf_fallback", fallback),
        ):
            module.convert_excel_pdf("input.xlsx", "output.pdf")

        fallback.assert_called_once_with("input.xlsx", "output.pdf")
        runner.assert_called_once_with("input.xlsx", "output.pdf", "pdf")


if __name__ == "__main__":
    unittest.main()
