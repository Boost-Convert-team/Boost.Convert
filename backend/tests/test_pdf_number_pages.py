import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf
from PIL import Image, ImageChops


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents.pdf_number_pages_service import convert_pdf_number_pages
from Blueprints.services.convertions_services.documents.pdf_watermark_service import convert_pdf_watermark


BODY_TEXT = "Petição com ação e razões"
CROP_BOX = pymupdf.Rect(60, 90, 500, 700)
ROTATIONS = (0, 90, 180, 270)
MARGIN_LIMIT = 45


class PdfNumberPagesTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.input_path = Path(folder.name) / "entrada.pdf"
        self.output_path = Path(folder.name) / "saida.pdf"

    def write_pdf(self, page_count: int, **page_size: float) -> None:
        with pymupdf.open() as document:
            for _ in range(page_count):
                document.new_page(**page_size).insert_text((72, 200), BODY_TEXT, fontsize=14)

            document.save(self.input_path)

    def write_cropped_pdf(self) -> None:
        with pymupdf.open() as document:
            for rotation in ROTATIONS:
                page = document.new_page()
                page.insert_text((100, 400), BODY_TEXT, fontsize=14)
                page.set_cropbox(CROP_BOX)
                page.set_rotation(rotation)

            document.save(self.input_path)

    def number_pages(self, **options: str) -> pymupdf.Document:
        convert_pdf_number_pages(self.input_path, self.output_path, options)
        document = pymupdf.open("pdf", self.output_path.read_bytes())
        self.addCleanup(document.close)

        return document

    def read_labels(self, document: pymupdf.Document) -> list[str]:
        return [page.get_text().replace(BODY_TEXT, "").strip() for page in document]

    def test_numbers_every_page_and_keeps_the_text(self) -> None:
        self.write_pdf(3)

        document = self.number_pages()

        self.assertEqual(["1", "2", "3"], self.read_labels(document))
        self.assertTrue(all(page.search_for(BODY_TEXT) for page in document))

    def test_writes_each_format(self) -> None:
        self.write_pdf(2)
        expected_labels = {
            "plain": ["1", "2"],
            "of_total": ["1 de 2", "2 de 2"],
            "page": ["Página 1", "Página 2"],
            "sheet": ["Fls. 1", "Fls. 2"],
        }

        for number_format, labels in expected_labels.items():
            with self.subTest(number_format=number_format):
                document = self.number_pages(number_format=number_format)
                self.assertEqual(labels, self.read_labels(document))

    def test_counts_only_the_chosen_pages(self) -> None:
        self.write_pdf(5)

        document = self.number_pages(
            page_ranges="4-5, 2, 4",
            number_start="10",
            number_format="of_total",
        )

        self.assertEqual(["", "10 de 12", "", "11 de 12", "12 de 12"], self.read_labels(document))

    def test_unknown_choices_and_empty_fields_use_the_defaults(self) -> None:
        self.write_pdf(1)

        document = self.number_pages(
            number_format="romano",
            number_position="meio",
            number_start=" ",
            page_ranges="",
        )

        self.assertEqual(["1"], self.read_labels(document))
        self.assert_visible_corner(document[0], "1", "bottom-right")

    def test_rejects_invalid_start_number(self) -> None:
        self.write_pdf(1)

        for number_start in ("abc", "0", "-3", "1,5", "1000000", "²", "9" * 5000):
            with self.subTest(number_start=number_start[:10]), self.assertRaisesRegex(ValueError, "número inicial"):
                convert_pdf_number_pages(self.input_path, self.output_path, {"number_start": number_start})

    def test_rejects_page_outside_the_document(self) -> None:
        self.write_pdf(2)

        with self.assertRaises(ValueError):
            convert_pdf_number_pages(self.input_path, self.output_path, {"page_ranges": "3"})

    def test_number_stays_upright_in_the_visible_corner(self) -> None:
        self.write_cropped_pdf()
        positions = ("bottom-right", "bottom-center", "bottom-left", "top-right", "top-center", "top-left")

        for position in positions:
            document = self.number_pages(number_format="page", number_position=position)

            for page_number, page in enumerate(document, start=1):
                with self.subTest(position=position, rotation=page.rotation):
                    self.assert_visible_corner(page, f"Página {page_number}", position)
                    self.assert_only_the_label_changed(page)

    def test_number_appears_when_the_page_uses_another_unit_or_a_bigger_crop(self) -> None:
        page_keys = (
            {"UserUnit": "2"},
            {"CropBox": "[-100 -200 900 1500]"},
            {"UserUnit": "2", "CropBox": "[60 90 500 700]"},
        )

        for keys in page_keys:
            for rotation in ROTATIONS:
                with self.subTest(keys=keys, rotation=rotation):
                    self.write_page_with_keys({**keys, "Rotate": str(rotation)})

                    for position in ("bottom-right", "top-left"):
                        page = self.number_pages(number_format="page", number_position=position)[0]
                        self.assert_near_corner(page, "Página 1", position)

    def test_keeps_the_scanned_image_inherited_from_the_page_tree(self) -> None:
        self.write_scan_with_images_in_the_page_tree()

        document = self.number_pages(number_format="page")

        self.assertEqual(["Página 1", "Página 2"], self.read_labels(document))

        for page in document:
            self.assert_only_the_label_changed(page)

    def write_page_with_keys(self, keys: dict[str, str]) -> None:
        with pymupdf.open() as document:
            page = document.new_page()

            for key, value in keys.items():
                document.xref_set_key(page.xref, key, value)

            document.save(self.input_path)

    def write_scan_with_images_in_the_page_tree(self) -> None:
        with pymupdf.open() as document:
            pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, 20, 20))
            pixmap.set_rect(pixmap.irect, (200, 0, 0))

            for _ in range(2):
                document.new_page().insert_image(pymupdf.Rect(72, 72, 300, 300), pixmap=pixmap)

            page_tree = int(document.xref_get_key(document.pdf_catalog(), "Pages")[1].split()[0])
            document.xref_set_key(page_tree, "Resources", document.xref_get_key(document[0].xref, "Resources")[1])

            for page in document:
                document.xref_set_key(page.xref, "Resources", "null")

            document.save(self.input_path)

    def assert_near_corner(self, page: pymupdf.Page, label: str, position: str) -> None:
        self.assertEqual(label, page.get_text().strip())

        pixels = ImageChops.invert(self.render(page)).getbbox()
        width, height = page.rect.width, page.rect.height

        if position == "bottom-right":
            corner = pymupdf.Rect(width * 0.6, height * 0.9, width, height)
        else:
            corner = pymupdf.Rect(0, 0, width * 0.4, height * 0.1)

        self.assertIsNotNone(pixels)
        self.assertIn(pymupdf.Rect(pixels), corner)

    def assert_visible_corner(self, page: pymupdf.Page, label: str, position: str) -> None:
        vertical, horizontal = position.split("-")
        line = self.find_line(page, label)
        box = pymupdf.Rect(line["bbox"]) * page.rotation_matrix
        direction = pymupdf.Point(line["dir"]) * pymupdf.Matrix(page.rotation)

        horizontal_gap = {
            "left": box.x0,
            "center": abs((box.x0 + box.x1) / 2 - page.rect.width / 2),
            "right": page.rect.width - box.x1,
        }[horizontal]
        vertical_gap = box.y0 if vertical == "top" else page.rect.height - box.y1

        self.assertIn(box, page.rect)
        self.assertLess(horizontal_gap, MARGIN_LIMIT)
        self.assertLess(vertical_gap, MARGIN_LIMIT)
        self.assertAlmostEqual(1, direction.x, places=3)

    def find_line(self, page: pymupdf.Page, label: str) -> dict:
        lines = [line for block in page.get_text("dict")["blocks"] for line in block.get("lines", [])]

        return next(line for line in lines if "".join(span["text"] for span in line["spans"]) == label)

    def assert_only_the_label_changed(self, page: pymupdf.Page) -> None:
        label_line = next(line for line in page.get_text("words") if line[4] == "Página")
        label_area = pymupdf.Rect(label_line[:4]) * page.rotation_matrix + (-10, -10, 40, 10)

        with pymupdf.open(self.input_path) as original:
            before = self.render(original[page.number])

        changed_area = ImageChops.difference(before, self.render(page)).getbbox()

        self.assertIsNotNone(changed_area)
        self.assertIn(pymupdf.Rect(changed_area), label_area)

    def render(self, page: pymupdf.Page) -> Image.Image:
        pixmap = page.get_pixmap()

        return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)

    def test_number_follows_the_page_size(self) -> None:
        for width, height in ((100, 160), (595, 842), (4000, 3000)):
            with self.subTest(width=width):
                self.write_pdf(1, width=width, height=height)
                document = self.number_pages(number_format="of_total", number_start="999999")
                page = document[0]
                line = self.find_line(page, "999999 de 999999")

                self.assertIn(pymupdf.Rect(line["bbox"]), page.rect)
                self.assertGreaterEqual(line["spans"][0]["size"], min(width, height) * 0.018)

    def test_number_is_readable_over_a_dark_page(self) -> None:
        with pymupdf.open() as document:
            page = document.new_page()
            page.draw_rect(page.rect, color=None, fill=(0, 0, 0))
            document.save(self.input_path)

        page = self.number_pages()[0]
        area = pymupdf.Rect(page.search_for("1")[0])
        samples = page.get_pixmap(clip=area, dpi=200, colorspace=pymupdf.csGRAY).samples

        self.assertGreater(max(samples) - min(samples), 150)

    def test_ignores_state_left_by_the_page_content(self) -> None:
        with pymupdf.open() as document:
            page = document.new_page()
            page.insert_text((72, 72), BODY_TEXT)
            document.update_stream(page.get_contents()[0], b"0.2 0 0 -0.2 300 300 cm 3 Tr 1 0 0 rg 0 0 50 50 re f")
            document.save(self.input_path)

        page = self.number_pages()[0]

        self.assert_visible_corner(page, "1", "bottom-right")
        self.assertLess(min(page.get_pixmap(clip=page.search_for("1")[0], dpi=200).samples), 60)

    def test_accepts_resources_shared_by_reference(self) -> None:
        with pymupdf.open() as document:
            document.new_page()
            document.new_page()
            states_xref = self.add_object(document, "<</Half <</ca 0.5>>>>")
            font_xref = self.add_object(document, "<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>")
            fonts_xref = self.add_object(document, f"<</Text {font_xref} 0 R>>")
            resources = f"<</ExtGState {states_xref} 0 R/Font {fonts_xref} 0 R>>"
            resources_xref = self.add_object(document, resources)

            for page in document:
                contents_xref = self.add_object(document, "<<>>")
                document.update_stream(contents_xref, b"/Half gs BT /Text 20 Tf 100 400 Td (Contrato) Tj ET")
                document.xref_set_key(page.xref, "Resources", f"{resources_xref} 0 R")
                document.xref_set_key(page.xref, "Contents", f"{contents_xref} 0 R")

            document.save(self.input_path)

        document = self.number_pages()

        self.assertEqual([["Contrato", "1"], ["Contrato", "2"]], [page.get_text().split() for page in document])

    def add_object(self, document: pymupdf.Document, source: str) -> int:
        xref = document.get_new_xref()
        document.update_object(xref, source)

        return xref

    def test_numbers_again_a_marked_and_numbered_pdf(self) -> None:
        self.write_pdf(2)
        marked_path = self.input_path.with_name("marcado.pdf")
        numbered_path = self.input_path.with_name("numerado.pdf")

        convert_pdf_watermark(self.input_path, marked_path, {"watermark_text": "CÓPIA"})
        convert_pdf_number_pages(marked_path, numbered_path, {"number_position": "top-left"})
        convert_pdf_number_pages(numbered_path, self.output_path, {"number_format": "sheet", "number_start": "57"})

        with pymupdf.open(self.output_path) as document:
            for text in (BODY_TEXT, "CÓPIA", "2", "Fls. 58"):
                self.assertTrue(document[1].search_for(text), text)

    def test_keeps_form_fields_links_and_outline(self) -> None:
        with pymupdf.open() as document:
            page = document.new_page()
            widget = pymupdf.Widget()
            widget.field_name = "nome"
            widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
            widget.field_value = "João"
            widget.rect = pymupdf.Rect(72, 100, 300, 130)
            page.add_widget(widget)
            page.insert_link({
                "kind": pymupdf.LINK_URI,
                "from": pymupdf.Rect(72, 200, 200, 220),
                "uri": "https://example.com",
            })
            document.set_toc([[1, "Início", 1]])
            document.save(self.input_path)

        document = self.number_pages()

        self.assertEqual([("nome", "João")], [(field.field_name, field.field_value) for field in document[0].widgets()])
        self.assertEqual("https://example.com", document[0].get_links()[0]["uri"])
        self.assertEqual([[1, "Início", 1]], document.get_toc())
        self.assertTrue(document.is_form_pdf)

    def test_embeds_one_font_for_the_whole_document(self) -> None:
        self.write_pdf(500)

        document = self.number_pages(number_format="of_total")
        number_fonts = {font[0] for page in document for font in page.get_fonts() if font[4].startswith("BoostNumbers")}

        self.assertEqual(1, len(number_fonts))
        self.assertEqual("500 de 500", self.read_labels(document)[-1])
        self.assertLess(self.output_path.stat().st_size - self.input_path.stat().st_size, 200_000)


if __name__ == "__main__":
    unittest.main()
