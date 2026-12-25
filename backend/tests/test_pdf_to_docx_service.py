import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import pymupdf


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents import pdf_to_docx_service


class PdfToDocxServiceTests(unittest.TestCase):
    def test_page_with_too_many_drawings_is_kept_as_image(self) -> None:
        profile = pdf_to_docx_service.PageProfile(images=0, drawings=9000, is_scan=False)

        with patch.dict(os.environ, {pdf_to_docx_service.MODE_ENV: "auto"}, clear=False):
            self.assertTrue(pdf_to_docx_service.should_keep_page_as_image(profile))

    def test_ordinary_page_stays_editable(self) -> None:
        profile = pdf_to_docx_service.PageProfile(images=2, drawings=400, is_scan=False)

        with patch.dict(os.environ, {pdf_to_docx_service.MODE_ENV: "auto"}, clear=False):
            self.assertFalse(pdf_to_docx_service.should_keep_page_as_image(profile))

    def test_editable_mode_keeps_complex_page_editable(self) -> None:
        profile = pdf_to_docx_service.PageProfile(images=300, drawings=9000, is_scan=False)

        with patch.dict(os.environ, {pdf_to_docx_service.MODE_ENV: "editable"}, clear=False):
            self.assertFalse(pdf_to_docx_service.should_keep_page_as_image(profile))

    def test_visual_mode_embeds_one_image_per_page(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            source = Path(temp_dir) / "source.pdf"
            output = Path(temp_dir) / "output.docx"

            pdf = pymupdf.open()
            for page_number in range(2):
                page = pdf.new_page(width=300, height=420)
                page.insert_text((30, 40), f"Pagina {page_number + 1}", fontsize=12)
                page.draw_rect((30, 70, 270, 160), color=(0, 0, 0), width=0.5)
            pdf.save(source)
            pdf.close()

            environment = {
                pdf_to_docx_service.MODE_ENV: "visual",
                pdf_to_docx_service.VISUAL_DPI_ENV: "72",
            }
            with patch.dict(os.environ, environment, clear=False):
                pdf_to_docx_service.convert_pdf_docx(source, output)

            with zipfile.ZipFile(output) as docx:
                media_files = [name for name in docx.namelist() if name.startswith("word/media/")]

        self.assertEqual(len(media_files), 2)


if __name__ == "__main__":
    unittest.main()
