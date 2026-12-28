import io
import random
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import pymupdf
from PIL import Image


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents import pdf_split_size_service
from Blueprints.services.convertions_services.documents.pdf_split_service import build_split_pdf
from Blueprints.services.convertions_services.documents.pdf_split_size_service import convert_pdf_split_size
from Blueprints.services.convertions_services.documents.size_limits import parse_size_limit


def build_noise_jpeg(random_source: random.Random, side: int) -> bytes:
    buffer = io.BytesIO()
    Image.frombytes("RGB", (side, side), random_source.randbytes(side * side * 3)).save(buffer, "JPEG", quality=80)

    return buffer.getvalue()


class PdfSplitSizeTests(unittest.TestCase):
    def setUp(self):
        temporary_directory = tempfile.TemporaryDirectory()
        self.addCleanup(temporary_directory.cleanup)
        self.input_path = Path(temporary_directory.name) / "processo.pdf"
        self.output_path = Path(temporary_directory.name) / "partes.zip"

    def split(self, max_size_mb: str | None = None) -> dict[str, bytes]:
        convert_pdf_split_size(self.input_path, self.output_path, {"max_size_mb": max_size_mb, "document_name": "processo"})

        with zipfile.ZipFile(self.output_path) as archive:
            self.assertTrue(all(item.compress_type == zipfile.ZIP_STORED for item in archive.infolist()))
            return {name: archive.read(name) for name in archive.namelist()}

    def write_scanned_pdf(
        self,
        image_sides: list[int],
        toc: list | None = None,
        shared_image_side: int = 0,
    ) -> None:
        random_source = random.Random(7)

        with pymupdf.open() as document:
            stamp = build_noise_jpeg(random_source, shared_image_side) if shared_image_side else None

            for page_number, side in enumerate(image_sides, start=1):
                page = document.new_page()
                page.insert_text((72, 40), f"Petição, folha {page_number}")
                page.insert_image((72, 100, 372, 400), stream=build_noise_jpeg(random_source, side))

                if stamp:
                    page.insert_image((400, 700, 500, 800), stream=stamp)

            document.set_toc(toc or [])
            document.save(self.input_path, garbage=4)

    def read_page_texts(self, parts: dict[str, bytes]) -> list[str]:
        texts = []

        for content in parts.values():
            with pymupdf.open("pdf", content) as document:
                texts += [page.get_text().strip() for page in document]

        return texts

    def assert_parts_are_full(self, parts: dict[str, bytes], max_bytes: int) -> None:
        first_page = 0

        with pymupdf.open(self.input_path) as source_pdf:
            for content in list(parts.values())[:-1]:
                with pymupdf.open("pdf", content) as part:
                    end_page = first_page + part.page_count

                one_page_more = build_split_pdf(source_pdf, list(range(first_page, end_page + 1)), source_pdf.get_toc())
                self.assertTrue(len(content) >= max_bytes * 0.98 or len(one_page_more) > max_bytes)
                first_page = end_page

    def test_every_part_fits_and_no_page_is_lost_or_repeated(self):
        sides = [120, 300, 80, 80, 260, 40, 310, 200, 90, 150] * 4
        self.write_scanned_pdf(sides)

        parts = self.split("0,3")

        self.assertGreater(len(parts), 2)
        self.assertEqual([f"processo_parte_{number:02d}.pdf" for number in range(1, len(parts) + 1)], list(parts))
        self.assertLessEqual(max(map(len, parts.values())), 300_000)
        self.assertEqual(
            [f"Petição, folha {number}" for number in range(1, len(sides) + 1)],
            self.read_page_texts(parts),
        )
        self.assert_parts_are_full(parts, 300_000)

    def test_image_shared_by_all_pages_counts_in_every_part(self):
        self.write_scanned_pdf([100] * 60, shared_image_side=400)

        parts = self.split("0.3")

        self.assertLessEqual(max(map(len, parts.values())), 300_000)
        self.assertEqual(60, len(self.read_page_texts(parts)))
        self.assert_parts_are_full(parts, 300_000)

    def test_few_attempts_per_part(self):
        self.write_scanned_pdf([100] * 200)

        with patch.object(pdf_split_size_service, "build_split_pdf", wraps=build_split_pdf) as build:
            parts = self.split("0,5")

        self.assertLessEqual(build.call_count, len(parts) * 4)

    def test_wrong_estimate_still_finds_full_parts(self):
        self.write_scanned_pdf([100] * 60)

        with patch.object(pdf_split_size_service, "find_page_streams", return_value=set()):
            parts = self.split("0,3")

        self.assertEqual(60, len(self.read_page_texts(parts)))
        self.assert_parts_are_full(parts, 300_000)

    def test_pdf_within_the_limit_is_delivered_untouched(self):
        self.write_scanned_pdf([50, 50])

        parts = self.split()

        self.assertEqual({"processo_parte_01.pdf": self.input_path.read_bytes()}, parts)

    def test_page_bigger_than_the_limit_is_named(self):
        self.write_scanned_pdf([50, 50, 600, 50])

        with self.assertRaisesRegex(ValueError, "A página 3 sozinha tem .* limite de 0,2 MB.*Comprimir PDF"):
            self.split("0,2")

    def test_accepts_the_unit_as_people_type_it(self):
        for typed_limit in ("1,5", "1.5", "1,5mb", "1,5 MB.", "1,5 megas", "1,5 megabytes", "1,5M"):
            with self.subTest(typed_limit=typed_limit):
                self.assertEqual(1_500_000, parse_size_limit(typed_limit))

    def test_invalid_limits(self):
        self.write_scanned_pdf([50])

        for value in ("abc", "-5", "0", "5000"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.split(value)

    def test_bookmarks_follow_their_pages(self):
        toc = [[1, f"Seção {number}", number] for number in range(1, 13)]
        self.write_scanned_pdf([200] * 12, toc)

        parts = self.split("0,2")
        titles = []

        for content in parts.values():
            with pymupdf.open("pdf", content) as document:
                for _level, title, page_number in document.get_toc():
                    folio = title.removeprefix("Seção ")
                    self.assertEqual(f"Petição, folha {folio}", document[page_number - 1].get_text().strip())
                    titles.append(title)

        self.assertGreater(len(parts), 1)
        self.assertEqual([title for _level, title, _page in toc], titles)

    def test_form_fields_rotation_and_cropbox_are_kept(self):
        self.write_scanned_pdf([200] * 8)

        with pymupdf.open(self.input_path) as document:
            for page in document:
                widget = pymupdf.Widget()
                widget.field_name = f"campo{page.number}"
                widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
                widget.field_value = f"valor {page.number}"
                widget.rect = pymupdf.Rect(72, 500, 300, 520)
                page.add_widget(widget)

            document[6].set_rotation(90)
            document[7].set_cropbox(pymupdf.Rect(20, 20, 500, 700))
            document.saveIncr()

        parts = self.split("0,2")
        values = []
        geometry = []

        for content in parts.values():
            with pymupdf.open("pdf", content) as document:
                self.assertTrue(document.is_form_pdf)
                values += [widget.field_value for page in document for widget in page.widgets()]
                geometry += [(page.rotation, page.cropbox) for page in document]

        self.assertGreater(len(parts), 1)
        self.assertEqual([f"valor {number}" for number in range(8)], values)
        self.assertEqual(90, geometry[6][0])
        self.assertEqual(pymupdf.Rect(20, 20, 500, 700), geometry[7][1])


if __name__ == "__main__":
    unittest.main()
