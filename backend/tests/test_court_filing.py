import shutil
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import pymupdf
from PIL import Image
from qa_seguranca_app import QaApp

from Blueprints.services.convertions_services.conversion_rules.conversion_limits import COURT_SCANNED_PAGE_LIMITS
from Blueprints.services.convertions_services.documents import court_filing_service
from Blueprints.services.convertions_services.documents.court_filing_service import (
    REPORT_FILENAME,
    convert_court_filing,
)


def write_text_pdf(path: Path, page_count: int = 1) -> None:
    with pymupdf.open() as document:
        for number in range(1, page_count + 1):
            document.new_page().insert_text((72, 200), f"Folha de prova {number}", fontsize=14)

        document.save(path)


def write_photo(path: Path, size: tuple[int, int] = (600, 800)) -> None:
    Image.effect_noise(size, 60).convert("RGB").save(path, "JPEG", quality=95)


def write_heavy_pdf(path: Path, page_count: int) -> None:
    with tempfile.TemporaryDirectory() as temp_dir, pymupdf.open() as document:
        for number in range(page_count):
            photo_path = Path(temp_dir) / f"{number}.jpg"
            write_photo(photo_path, (1000, 1400))
            page = document.new_page()
            page.insert_image(page.rect, filename=photo_path)

        document.save(path)


def copy_document(input_path, output_path, options=None) -> None:
    shutil.copyfile(input_path, output_path)


def grow_document(input_path, output_path, options=None) -> None:
    content = Path(input_path).read_bytes()
    Path(output_path).write_bytes(content + b"\n" * (len(content) // 2))


def refuse_document(input_path, output_path, options=None) -> None:
    raise ValueError("Não foi possível gerar o PDF/A.")


class CourtFilingTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.job_dir = Path(folder.name)
        self.output_path = self.job_dir / "saida.zip"
        self.original_names: dict[str, str] = {}
        self.recognize = self.replace_converter("convert_pdf_ocr", copy_document)
        self.archive = self.replace_converter("convert_pdf_pdfa", copy_document)

    def replace_converter(self, name: str, replacement):
        patcher = patch.object(court_filing_service, name, side_effect=replacement)
        self.addCleanup(patcher.stop)

        return patcher.start()

    def add_file(self, original_name: str) -> Path:
        position = len(self.original_names) + 1
        path = self.job_dir / f"{position:03d}_input_abc{Path(original_name).suffix}"
        self.original_names[path.name] = original_name

        return path

    def convert(self, **options) -> tuple[list[str], str]:
        convert_court_filing(
            self.job_dir,
            self.output_path,
            {"archive_filenames": self.original_names, **options},
        )

        with zipfile.ZipFile(self.output_path) as archive:
            report = archive.read(REPORT_FILENAME).decode("utf-8-sig")

            return archive.namelist(), report

    def read_entry(self, name: str) -> bytes:
        with zipfile.ZipFile(self.output_path) as archive:
            return archive.read(name)

    def read_pages(self, name: str) -> list[str]:
        with pymupdf.open(stream=self.read_entry(name), filetype="pdf") as document:
            return [page.get_text() for page in document]

    def test_names_follow_the_order_sent_without_accents(self) -> None:
        write_text_pdf(self.add_file("Petição inicial.pdf"))
        write_photo(self.add_file("Procuração João.jpg"))

        names, _report = self.convert()

        self.assertEqual(["01_Peticao_inicial.pdf", "02_Procuracao_Joao.pdf", REPORT_FILENAME], names)

    def test_only_scanned_documents_go_through_ocr(self) -> None:
        write_text_pdf(self.add_file("contrato.pdf"))
        write_photo(self.add_file("foto.jpg"))

        _names, report = self.convert()

        self.assertEqual(1, self.recognize.call_count)
        self.assertIn("texto reconhecido em 1 página", report)

    def test_big_document_is_split_into_parts_within_the_limit(self) -> None:
        write_heavy_pdf(self.add_file("provas.pdf"), 6)

        names, report = self.convert(max_size_mb="1")
        parts = [name for name in names if name != REPORT_FILENAME]

        self.assertGreater(len(parts), 1)
        self.assertEqual("01_provas_parte_01.pdf", parts[0])
        self.assertEqual(6, sum(len(self.read_pages(name)) for name in parts))
        self.assertTrue(all(len(self.read_entry(name)) <= 1_000_000 for name in parts))
        self.assertIn(f"dividido em {len(parts)} partes", report)

    def test_parts_still_fit_when_the_pdfa_grows(self) -> None:
        self.archive.side_effect = grow_document
        write_heavy_pdf(self.add_file("provas.pdf"), 6)

        names, report = self.convert(max_size_mb="1,5")
        parts = [name for name in names if name != REPORT_FILENAME]

        self.assertTrue(all(len(self.read_entry(name)) <= 1_500_000 for name in parts))
        self.assertEqual(6, sum(len(self.read_pages(name)) for name in parts))
        self.assertNotIn("PDF comum", report)

    def test_signed_document_is_kept_byte_by_byte(self) -> None:
        path = self.add_file("assinado.pdf")
        write_text_pdf(path)
        path.write_bytes(path.read_bytes() + b"\n% /ByteRange [0 1 2 3]\n")
        original = path.read_bytes()

        names, report = self.convert(court_numbering="yes")

        self.assertEqual(original, self.read_entry(names[0]))
        self.assertIn("já estava assinado digitalmente", report)
        self.archive.assert_not_called()

    def test_sheet_numbers_continue_in_the_next_document(self) -> None:
        write_text_pdf(self.add_file("um.pdf"), 2)
        write_text_pdf(self.add_file("dois.pdf"), 1)

        names, _report = self.convert(court_numbering="yes")

        self.assertIn("Fls. 2", self.read_pages(names[0])[1])
        self.assertIn("Fls. 3", self.read_pages(names[1])[0])

    def test_report_warns_when_pdfa_is_not_possible(self) -> None:
        self.archive.side_effect = refuse_document
        write_text_pdf(self.add_file("contrato.pdf"))

        names, report = self.convert()

        self.assertEqual("01_contrato.pdf", names[0])
        self.assertIn("não foi possível gerar em PDF/A", report)

    def test_scanned_pages_over_the_plan_are_refused(self) -> None:
        for name in ("a.jpg", "b.jpg"):
            write_photo(self.add_file(name))

        with self.assertRaisesRegex(ValueError, "2 páginas escaneadas"):
            self.convert(scanned_page_limit=1)

    def test_error_tells_which_file_failed(self) -> None:
        write_text_pdf(self.add_file("bom.pdf"))
        self.add_file("ruim.pdf").write_bytes(b"%PDF-1.7 quebrado")

        with self.assertRaisesRegex(ValueError, "2º arquivo"):
            self.convert()


class CourtFilingRouteTests(unittest.TestCase):
    def setUp(self) -> None:
        self.qa = QaApp()
        self.addCleanup(self.qa.close)

    def test_page_asks_for_the_limit_and_has_plan_limits(self) -> None:
        page = self.qa.visitor().get("/tools/pdf-court-filing").get_data(as_text=True)

        self.assertIn('name="max_size_mb"', page)
        self.assertIn('data-max-files="3"', page)
        self.assertLess(COURT_SCANNED_PAGE_LIMITS["free"], COURT_SCANNED_PAGE_LIMITS["pro"])


if __name__ == "__main__":
    unittest.main()
