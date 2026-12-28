import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents.pdf_extract_pages_service import convert_pdf_extract_pages


CROPPED_PAGE = pymupdf.Rect(50, 60, 400, 500)


def write_petition(path: Path, page_count: int) -> None:
    with pymupdf.open() as document:
        for page_number in range(1, page_count + 1):
            document.new_page().insert_text((72, 72), f"Petição {page_number}", fontsize=14)

        document.save(path)


def add_text_field(page: pymupdf.Page, name: str, value: str) -> None:
    widget = pymupdf.Widget()
    widget.field_name = name
    widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    widget.field_value = value
    widget.rect = pymupdf.Rect(72, 300, 300, 320)
    page.add_widget(widget)


def write_form(path: Path, has_separate_form_object: bool) -> None:
    with pymupdf.open() as document:
        for number in (1, 2, 3):
            add_text_field(document.new_page(), f"campo{number}", f"Valor{number}")

        catalog = document.pdf_catalog()
        document.xref_set_key(catalog, "AcroForm/CO", document.xref_get_key(catalog, "AcroForm/Fields")[1])
        document.xref_set_key(catalog, "AcroForm/XFA", "(Valor1 no XFA)")

        if has_separate_form_object:
            add_catalog_object(document, "AcroForm", document.xref_get_key(catalog, "AcroForm")[1])

        document.save(path)


def add_catalog_object(document: pymupdf.Document, key: str, content: str) -> None:
    xref = document.get_new_xref()
    document.update_object(xref, content)
    document.xref_set_key(document.pdf_catalog(), key, f"{xref} 0 R")


def add_image(page: pymupdf.Page, width: int) -> int:
    pixmap = pymupdf.Pixmap(pymupdf.csRGB, pymupdf.IRect(0, 0, width, 20))
    pixmap.set_rect(pixmap.irect, (width, 0, 0))

    return page.insert_image(pymupdf.Rect(72, 100, 172, 200), pixmap=pixmap)


def add_form_drawing(document: pymupdf.Document, resources: str, content: bytes) -> int:
    xref = document.get_new_xref()
    document.update_object(xref, f"<</Type/XObject/Subtype/Form/BBox[0 0 600 800]{resources}>>")
    document.update_stream(xref, content)

    return xref


def replace_page_content(document: pymupdf.Document, page: pymupdf.Page, content: bytes) -> None:
    contents_xref = document.get_new_xref()
    document.update_object(contents_xref, "<<>>")
    document.update_stream(contents_xref, content)
    page.set_contents(contents_xref)


def read_everything(document: pymupdf.Document) -> bytes:
    xrefs = range(1, document.xref_length())
    objects = [document.xref_object(xref).encode() for xref in xrefs]
    streams = [document.xref_stream(xref) for xref in xrefs if document.xref_is_stream(xref)]

    return b"\n".join(objects + streams)


def count_pages_in_objects(document: pymupdf.Document) -> int:
    return sum(document.xref_get_key(xref, "Type")[1] == "/Page" for xref in range(1, document.xref_length()))


def read_image_widths(document: pymupdf.Document) -> list[int]:
    return sorted(
        int(document.xref_get_key(xref, "Width")[1])
        for xref in range(1, document.xref_length())
        if document.xref_get_key(xref, "Subtype")[1] == "/Image"
    )


class PdfExtractPagesTests(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.input_path = Path(temp_dir.name) / "petição.pdf"
        self.output_path = Path(temp_dir.name) / "saida.pdf"

    def extract(self, pages: str | None) -> pymupdf.Document:
        convert_pdf_extract_pages(self.input_path, self.output_path, {"pages_to_extract": pages})
        document = pymupdf.open(stream=self.output_path.read_bytes())
        self.addCleanup(document.close)

        return document

    def test_keeps_the_typed_order_without_repeating_pages(self) -> None:
        write_petition(self.input_path, 7)
        expected_pages = {
            "1-3,7": [1, 2, 3, 7],
            "7, 2; 2-3": [7, 2, 3],
            "5–3,4": [5, 4, 3],
            "1-7": [1, 2, 3, 4, 5, 6, 7],
        }

        for pages, page_numbers in expected_pages.items():
            with self.subTest(pages=pages):
                texts = [page.get_text().strip() for page in self.extract(pages)]

                self.assertEqual([f"Petição {page_number}" for page_number in page_numbers], texts)

    def test_understands_the_words_people_type(self) -> None:
        write_petition(self.input_path, 7)
        expected_pages = {
            "1 a 3": [1, 2, 3],
            "5 até 3": [5, 4, 3],
            "1 e 3": [1, 3],
            "Páginas 1 a 3, 5 e 7.": [1, 2, 3, 5, 7],
            "pág. 2": [2],
            "1--3": [1, 2, 3],
        }

        for pages, page_numbers in expected_pages.items():
            with self.subTest(pages=pages):
                texts = [page.get_text().strip() for page in self.extract(pages)]

                self.assertEqual([f"Petição {page_number}" for page_number in page_numbers], texts)

    def test_explains_how_to_fix_the_list(self) -> None:
        write_petition(self.input_path, 5)

        for pages in ("1 3", "1/3", "1_2", "1-", "9" * 5000):
            with self.subTest(pages=pages[:10]), self.assertRaisesRegex(ValueError, "vírgula .* como 1-3,7"):
                self.extract(pages)

        with self.assertRaisesRegex(ValueError, "permitido: 999. Este PDF tem 5 páginas."):
            self.extract("999")

    def test_asks_for_the_pages_when_the_list_has_no_number(self) -> None:
        write_petition(self.input_path, 2)

        for pages in (None, "", " , ", "todas"):
            with self.subTest(pages=pages), self.assertRaisesRegex(ValueError, "Digite as páginas"):
                self.extract(pages)

        with self.assertRaisesRegex(ValueError, "Digite as páginas"):
            convert_pdf_extract_pages(self.input_path, self.output_path)

    def test_refuses_pages_that_do_not_exist(self) -> None:
        write_petition(self.input_path, 2)

        for pages in ("0", "3", "1-9", "1-a"):
            with self.subTest(pages=pages), self.assertRaises(ValueError):
                self.extract(pages)

    def test_refuses_a_protected_pdf(self) -> None:
        with pymupdf.open() as document:
            document.new_page()
            document.save(self.input_path, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="1", owner_pw="2")

        with self.assertRaisesRegex(ValueError, "protegido por senha"):
            self.extract("1")

    def test_keeps_rotation_crop_and_appearance(self) -> None:
        write_petition(self.input_path, 3)

        with pymupdf.open(self.input_path) as document:
            document[1].set_rotation(90)
            document[2].set_cropbox(CROPPED_PAGE)
            document.saveIncr()
            expected_images = [document[page_index].get_pixmap().samples for page_index in (2, 1)]

        result = self.extract("3,2")

        self.assertEqual([0, 90], [page.rotation for page in result])
        self.assertEqual(CROPPED_PAGE, result[0].cropbox)
        self.assertEqual(expected_images, [page.get_pixmap().samples for page in result])

    def test_keeps_bookmarks_of_the_chosen_pages(self) -> None:
        write_petition(self.input_path, 4)

        with pymupdf.open(self.input_path) as document:
            document.set_toc([[1, "Início", 1], [2, "Dos fatos", 2], [1, "Do pedido", 3], [1, "Segredo", 4]])
            document.saveIncr()

        result = self.extract("2-3")

        self.assertEqual([[1, "Dos fatos", 1], [1, "Do pedido", 2]], result.get_toc())
        self.assertNotIn(b"Segredo", read_everything(result))

    def test_keeps_only_the_form_fields_of_the_chosen_pages(self) -> None:
        for has_separate_form_object in (False, True):
            with self.subTest(has_separate_form_object=has_separate_form_object):
                write_form(self.input_path, has_separate_form_object)

                result = self.extract("3,2")
                fields = [(widget.field_name, widget.field_value) for page in result for widget in page.widgets()]
                calculation_order = result.xref_get_key(result.pdf_catalog(), "AcroForm/CO")[1]
                everything = read_everything(result)

                self.assertEqual(2, result.is_form_pdf)
                self.assertEqual([("campo3", "Valor3"), ("campo2", "Valor2")], fields)
                self.assertEqual(2, calculation_order.count(" R"))
                self.assertNotIn(b"campo1", everything)
                self.assertNotIn(b"Valor1", everything)

    def test_refuses_a_form_field_that_points_to_itself(self) -> None:
        for key, value in (("Parent", "{0} 0 R"), ("Kids", "[{0} 0 R]")):
            with self.subTest(key=key):
                write_form(self.input_path, has_separate_form_object=False)

                with pymupdf.open(self.input_path) as document:
                    field_xref = next(document[0].widgets()).xref
                    document.xref_set_key(field_xref, key, value.format(field_xref))
                    document.saveIncr()

                with self.assertRaisesRegex(ValueError, "formulário deste PDF está com defeito"):
                    self.extract("1")

    def test_nothing_of_the_other_pages_stays_in_the_file(self) -> None:
        write_petition(self.input_path, 3)

        with pymupdf.open(self.input_path) as document:
            secret_xref = document[0].xref
            kept_xref = document[1].xref
            document[0].insert_text((72, 200), "SEGREDO")
            document[0].add_text_annot((72, 300), "SEGREDO na nota")
            document[1].insert_link(
                {"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(0, 0, 50, 50), "page": 0, "to": pymupdf.Point(0, 0)}
            )
            document.set_toc([[1, "SEGREDO", 1], [2, "Dos fatos", 2]])
            add_catalog_object(
                document,
                "StructTreeRoot",
                f"<</Type/StructTreeRoot/K[<</S/P/Pg {secret_xref} 0 R/ActualText(SEGREDO)>>]>>",
            )
            document.xref_set_key(document.pdf_catalog(), "OpenAction", f"[{secret_xref} 0 R/Fit]")
            document.xref_set_key(kept_xref, "B", f"[<</P {secret_xref} 0 R>>]")
            document.saveIncr()

        result = self.extract("2")

        self.assertNotIn(b"SEGREDO", read_everything(result))
        self.assertNotIn(b"SEGREDO", self.output_path.read_bytes())
        self.assertEqual(1, count_pages_in_objects(result))

    def test_drops_images_of_other_pages_from_a_shared_list(self) -> None:
        with pymupdf.open() as document:
            for _ in range(3):
                document.new_page()

            images = [add_image(document[index], 21 + index) for index in range(3)]
            image_list = " ".join(f"/Foto#20{number} {xref} 0 R" for number, xref in enumerate(images))
            inner_form = add_form_drawing(document, "", b"/Foto#200 Do")
            outer_form = add_form_drawing(
                document,
                f"/Resources<</XObject<<{image_list} /Dentro {inner_form} 0 R>>>>",
                b"/Foto#201 Do",
            )
            resources = document.get_new_xref()
            document.update_object(
                resources,
                f"<</XObject<<{image_list} /Dentro {inner_form} 0 R /Fora {outer_form} 0 R>>>>",
            )
            page_tree = int(document.xref_get_key(document.pdf_catalog(), "Pages")[1].split()[0])
            document.xref_set_key(page_tree, "Resources", f"{resources} 0 R")

            for page, drawing in zip(document, (b"/Dentro", b"/Fora", b"/Foto#202")):
                replace_page_content(document, page, b"q 100 0 0 100 72 500 cm " + drawing + b" Do Q")
                document.xref_set_key(page.xref, "Resources", "null")

            document.save(self.input_path)

        with pymupdf.open(self.input_path) as document:
            expected_images = [page.get_pixmap().samples for page in document]

        for page_number, image_width in ((1, 21), (2, 22), (3, 23)):
            with self.subTest(page_number=page_number):
                result = self.extract(str(page_number))

                self.assertEqual([image_width], read_image_widths(result))
                self.assertEqual(expected_images[page_number - 1], result[0].get_pixmap().samples)

        self.assertEqual([21, 23], read_image_widths(self.extract("3,1")))


if __name__ == "__main__":
    unittest.main()
