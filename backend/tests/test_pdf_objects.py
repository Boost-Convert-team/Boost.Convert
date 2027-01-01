import tempfile
import unittest
from pathlib import Path

import pymupdf
from PIL import Image

from Blueprints.services.convertions_services.documents.pdf_compress_service import convert_pdf_compress
from Blueprints.services.convertions_services.documents.pdf_objects import remove_null_keys
from Blueprints.services.convertions_services.documents.pdf_redact_service import convert_pdf_redact


PICTURE_AREA = pymupdf.Rect(150, 300, 400, 650)


def write_compressed_scan(folder: Path) -> Path:
    photo_path = folder / "foto.jpg"
    scan_path = folder / "escaneado.pdf"
    compressed_path = folder / "comprimido.pdf"
    Image.effect_noise((1653, 2339), 60).convert("RGB").save(photo_path, quality=95)

    with pymupdf.open() as document:
        page = document.new_page()
        page.insert_image(PICTURE_AREA, filename=photo_path)
        page.insert_text((72, 72), "CPF 123.456.789-09", fontsize=14)
        document.save(scan_path)

    convert_pdf_compress(scan_path, compressed_path, {"compression_level": "balanced"})

    return compressed_path


def has_picture(document: pymupdf.Document) -> bool:
    pixmap = document[0].get_pixmap(dpi=20, clip=PICTURE_AREA)

    return Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples).convert("L").getextrema()[0] < 250


class RemoveNullKeysTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)

    def test_image_of_a_saved_file_survives(self) -> None:
        with pymupdf.open(write_compressed_scan(self.folder)) as document:
            image_xref = document[0].get_images()[0][0]
            self.assertEqual("null", document.xref_get_key(image_xref, "DecodeParms")[0])

            remove_null_keys(document)
            document.save(self.folder / "limpo.pdf", garbage=3)

        with pymupdf.open(self.folder / "limpo.pdf") as document:
            image_xref = document[0].get_images()[0][0]
            self.assertTrue(has_picture(document))
            self.assertNotIn("DecodeParms", document.xref_get_keys(image_xref))

    def test_redacted_scan_keeps_the_rest_of_the_page(self) -> None:
        output_path = self.folder / "tarjado.pdf"

        convert_pdf_redact(write_compressed_scan(self.folder), output_path, {"redact_terms": "123.456.789-09"})

        with pymupdf.open(output_path) as document:
            self.assertTrue(has_picture(document))


if __name__ == "__main__":
    unittest.main()
