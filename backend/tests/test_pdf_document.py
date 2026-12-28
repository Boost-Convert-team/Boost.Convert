import sys
import tempfile
import unittest
from pathlib import Path

import pymupdf


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents.pdf_number_pages_service import convert_pdf_number_pages
from Blueprints.services.convertions_services.documents.pdf_organize_service import convert_pdf_organize
from Blueprints.services.convertions_services.documents.pdf_remove_pages_service import convert_pdf_remove_pages


def write_pdf_with_broken_object(path: Path) -> None:
    with pymupdf.open() as document:
        for page_number in (1, 2, 3):
            document.new_page().insert_text((72, 72), f"Folha {page_number}")

        broken_xref = document.get_new_xref()
        document.update_object(broken_xref, "<</Autor(Boost)>>")
        document.xref_set_key(document.pdf_catalog(), "Extra", f"{broken_xref} 0 R")
        content = document.tobytes()

    header = f"{broken_xref} 0 obj".encode()
    path.write_bytes(content.replace(header, b"9" + header[1:]))


def write_pdf_with_hidden_layer(path: Path) -> None:
    with pymupdf.open() as document:
        page = document.new_page()

        for text, is_visible, top in (("Visível", True, 100), ("Oculta", False, 300)):
            layer_xref = document.add_ocg("Camada", on=is_visible)
            page.insert_text((72, top), text, fontsize=40, oc=layer_xref)

        document.save(path)


class PdfDocumentTests(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.input_path = Path(temp_dir.name) / "entrada.pdf"
        self.output_path = Path(temp_dir.name) / "saida.pdf"

    def test_edits_survive_the_repair_of_a_broken_object(self) -> None:
        write_pdf_with_broken_object(self.input_path)

        for convert, options, expected_texts in (
            (convert_pdf_remove_pages, {"pages_to_delete": "1"}, ["Folha 2", "Folha 3"]),
            (convert_pdf_organize, {"page_order": "3-1"}, ["Folha 3", "Folha 2", "Folha 1"]),
            (convert_pdf_number_pages, {}, ["Folha 1\n1", "Folha 2\n2", "Folha 3\n3"]),
        ):
            with self.subTest(tool=convert.__name__):
                convert(self.input_path, self.output_path, options)

                with pymupdf.open(self.output_path) as document:
                    self.assertEqual(expected_texts, [page.get_text().strip() for page in document])

    def test_layers_with_the_same_name_stay_separate(self) -> None:
        write_pdf_with_hidden_layer(self.input_path)

        convert_pdf_organize(self.input_path, self.output_path, {"page_order": "1"})

        with pymupdf.open(self.input_path) as original, pymupdf.open(self.output_path) as organized:
            self.assertEqual(original[0].get_pixmap().samples, organized[0].get_pixmap().samples)


if __name__ == "__main__":
    unittest.main()
