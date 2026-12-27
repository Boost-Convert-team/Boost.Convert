import io
import random
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
from PIL import Image, ImageDraw


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents import pdf_compress_target_service
from Blueprints.services.convertions_services.documents.pdf_compress_target_service import convert_pdf_compress_target
from Blueprints.services.convertions_services.documents.pdf_document import PROTECTED_PDF_MESSAGE
from Blueprints.services.convertions_services.documents.pdf_image_compression import find_images
from Blueprints.services.convertions_services.documents.size_limits import parse_size_limit
from Blueprints.services.convertions_services.errors.conversion_errors import get_user_friendly_conversion_error


SCAN_DPI = 200
PETITION_LINE = "O autor contratou, em 05/03/2026, os serviços da ré pelo valor de R$ 1.234,56."


def draw_scanned_page(page_number: int) -> Image.Image:
    with pymupdf.open() as document:
        page = document.new_page(width=595, height=842)

        for index in range(24):
            page.insert_text((60, 80 + index * 28), f"{page_number}.{index} {PETITION_LINE}", fontsize=11)

        pixmap = page.get_pixmap(dpi=SCAN_DPI)

    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)

    return Image.blend(image, Image.effect_noise(image.size, 40).convert("RGB"), 0.1)


def write_scanned_pdf(path: Path, page_count: int, rotation: int = 0) -> None:
    with pymupdf.open() as document:
        for page_number in range(1, page_count + 1):
            buffer = io.BytesIO()
            draw_scanned_page(page_number).save(buffer, "JPEG", quality=90)
            page = document.new_page(width=595, height=842)
            page.insert_image(page.rect, stream=buffer.getvalue())
            page.insert_text((40, 830), f"Assinado por João, folha {page_number}", fontsize=7)
            page.set_rotation(rotation)

        document.save(path)


def write_text_pdf(path: Path, page_count: int) -> None:
    generator = random.Random(7)

    with pymupdf.open() as document:
        for _page_number in range(page_count):
            lines = [f"Petição {generator.getrandbits(256):064x}" for _index in range(50)]
            document.new_page().insert_text((40, 50), lines, fontsize=9)

        document.save(path, garbage=4, deflate=True, use_objstms=1)


def write_wasteful_pdf(path: Path, page_count: int) -> None:
    with pymupdf.open() as document:
        for page_number in range(1, page_count + 1):
            lines = [f"{page_number}.{index} {PETITION_LINE}" for index in range(50)]
            document.new_page().insert_text((40, 50), lines, fontsize=9)

        document.save(path, expand=255)


class PdfCompressTargetTests(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.input_path = Path(temp_dir.name) / "entrada.pdf"
        self.output_path = Path(temp_dir.name) / "saida.pdf"

    def compress(self, target_size_mb: str) -> int:
        convert_pdf_compress_target(self.input_path, self.output_path, {"target_size_mb": target_size_mb})

        return self.output_path.stat().st_size

    def choose_target(self, input_size_ratio: float) -> str:
        return f"{self.input_path.stat().st_size * input_size_ratio / 1_000_000:.2f}".replace(".", ",")

    def get_error(self, target_size_mb: str) -> str:
        with self.assertRaises(ValueError) as caught:
            self.compress(target_size_mb)

        return str(caught.exception)

    def test_file_that_already_fits_is_returned_untouched(self) -> None:
        write_scanned_pdf(self.input_path, page_count=1)

        self.compress("5")

        self.assertEqual(self.input_path.read_bytes(), self.output_path.read_bytes())

    def test_default_target_is_five_megabytes(self) -> None:
        write_text_pdf(self.input_path, page_count=1)

        convert_pdf_compress_target(self.input_path, self.output_path)

        self.assertEqual(self.input_path.read_bytes(), self.output_path.read_bytes())

    def test_scanned_pdf_fits_the_limit_and_keeps_pages_and_text(self) -> None:
        write_scanned_pdf(self.input_path, page_count=4, rotation=90)
        target = self.choose_target(0.4)
        size_limit = parse_size_limit(target)

        size = self.compress(target)

        self.assertLessEqual(size, size_limit)
        self.assertGreater(size, size_limit * 0.6)

        with pymupdf.open(self.output_path) as document:
            self.assertEqual(4, document.page_count)

            for page_number, page in enumerate(document, start=1):
                self.assertIn(f"Assinado por João, folha {page_number}", page.get_text())
                self.assertEqual(90, page.rotation)
                self.assertEqual((842, 595), (round(page.rect.width), round(page.rect.height)))

    def test_bigger_limit_keeps_more_image_quality(self) -> None:
        write_scanned_pdf(self.input_path, page_count=2)

        gentle_size = self.compress(self.choose_target(0.8))
        gentle_width = self.get_image_width()
        strong_size = self.compress(self.choose_target(0.25))

        self.assertLess(strong_size, gentle_size)
        self.assertLess(self.get_image_width(), gentle_width)

    def get_image_width(self) -> int:
        with pymupdf.open(self.output_path) as document:
            return find_images(document)[0].size[0]

    def test_lossless_saving_is_enough_when_the_structure_is_wasteful(self) -> None:
        write_wasteful_pdf(self.input_path, page_count=60)
        target = self.choose_target(0.7)

        with patch.object(pdf_compress_target_service, "reduce_images_to_fit") as reduce_images:
            self.compress(target)

        reduce_images.assert_not_called()

        with pymupdf.open(self.input_path) as original, pymupdf.open(self.output_path) as compressed:
            self.assertEqual(original[-1].get_text(), compressed[-1].get_text())
            self.assertEqual(original[-1].get_pixmap().samples, compressed[-1].get_pixmap().samples)

    def test_black_and_white_scan_shrinks_without_loss(self) -> None:
        with pymupdf.open() as document:
            for page_number in range(1, 5):
                scan = draw_scanned_page(page_number).convert("L").point(lambda value: 255 if value > 130 else 0)
                buffer = io.BytesIO()
                scan.convert("1").save(buffer, "PNG")
                page = document.new_page(width=595, height=842)
                page.insert_image(page.rect, stream=buffer.getvalue())

            document.save(self.input_path)

        self.compress(self.choose_target(0.8))

        with pymupdf.open(self.input_path) as original, pymupdf.open(self.output_path) as compressed:
            for original_page, compressed_page in zip(original, compressed):
                self.assertEqual(original_page.get_pixmap().samples, compressed_page.get_pixmap().samples)

    def test_every_attempt_starts_from_the_same_images(self) -> None:
        write_scanned_pdf(self.input_path, page_count=2)
        target = self.choose_target(0.35)
        attempted_sources: list[bytes] = []
        save_with_level = pdf_compress_target_service.save_with_level

        def record_source(source_path, reduced_path, level) -> None:
            attempted_sources.append(source_path.read_bytes())
            save_with_level(source_path, reduced_path, level)

        with (
            patch.object(pdf_compress_target_service, "save_with_level", side_effect=record_source),
            patch.object(pdf_compress_target_service, "ESTIMATE_TOLERANCE", 100),
        ):
            convert_pdf_compress_target.__wrapped__(self.input_path, self.output_path, {"target_size_mb": target})

        self.assertGreater(len(attempted_sources), 1)
        self.assertEqual(1, len(set(attempted_sources)))

    def test_estimate_avoids_useless_attempts(self) -> None:
        write_scanned_pdf(self.input_path, page_count=6)
        target = self.choose_target(0.2)

        with patch.object(
            pdf_compress_target_service,
            "save_with_level",
            wraps=pdf_compress_target_service.save_with_level,
        ) as attempts:
            convert_pdf_compress_target.__wrapped__(self.input_path, self.output_path, {"target_size_mb": target})

        self.assertLessEqual(attempts.call_count, 2)

    def test_impossible_limit_reports_a_size_that_really_works(self) -> None:
        write_scanned_pdf(self.input_path, page_count=5)

        message = self.get_error("0,1")
        smallest_size = re.search(r"menor tamanho possível foi ([\d,]+) MB", message).group(1)

        self.assertIn("Dividir PDF por Tamanho", message)
        self.assertEqual(message, get_user_friendly_conversion_error(ValueError(message)))
        self.assertLessEqual(self.compress(smallest_size), parse_size_limit(smallest_size))

    def test_pdf_with_only_text_that_does_not_fit_has_a_clear_error(self) -> None:
        write_text_pdf(self.input_path, page_count=60)

        self.assertIn("O menor tamanho possível foi", self.get_error("0,1"))

    def test_transparent_stamp_keeps_its_background(self) -> None:
        write_scanned_pdf(self.input_path, page_count=2)
        stamp = Image.new("RGBA", (400, 400), (200, 30, 30, 0))
        ImageDraw.Draw(stamp).ellipse((50, 50, 350, 350), fill=(200, 30, 30, 255))
        buffer = io.BytesIO()
        stamp.save(buffer, "PNG")

        with pymupdf.open(self.input_path) as document:
            document[0].insert_image(pymupdf.Rect(200, 700, 300, 800), stream=buffer.getvalue())
            document.saveIncr()

        self.compress(self.choose_target(0.5))

        with pymupdf.open(self.output_path) as document:
            pixmap = document[0].get_pixmap()
            corner_red, corner_green, _blue = pixmap.pixel(203, 703)
            center_red, center_green, _blue = pixmap.pixel(250, 750)

        self.assertLess(abs(corner_red - corner_green), 40)
        self.assertGreater(center_red - center_green, 100)

    def test_form_fields_survive(self) -> None:
        write_scanned_pdf(self.input_path, page_count=2)

        with pymupdf.open(self.input_path) as document:
            widget = pymupdf.Widget()
            widget.field_name = "nome"
            widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
            widget.field_value = "José da Conceição"
            widget.rect = pymupdf.Rect(72, 40, 300, 60)
            document[0].add_widget(widget)
            document.saveIncr()

        self.compress(self.choose_target(0.5))

        with pymupdf.open(self.output_path) as document:
            self.assertEqual(["José da Conceição"], [field.field_value for field in document[0].widgets()])

    def test_invalid_sizes_are_refused(self) -> None:
        write_text_pdf(self.input_path, page_count=1)

        for value in ("", "abc", "0", "-3", "9999", "1,2,3"):
            with self.subTest(value=value):
                self.assertIn("tamanho", self.get_error(value))

    def test_broken_file_is_refused(self) -> None:
        self.input_path.write_bytes(b"%PDF-1.4 quebrado")

        with self.assertRaisesRegex(ValueError, "corrompido"):
            self.compress("5")

    def test_file_with_password_is_refused(self) -> None:
        with pymupdf.open() as document:
            document.new_page()
            document.save(self.input_path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="1", owner_pw="2")

        self.assertEqual(PROTECTED_PDF_MESSAGE, self.get_error("5"))


if __name__ == "__main__":
    unittest.main()
