import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
from docx import Document
from PIL import Image


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from app import create_app
from Blueprints.converter_routes.registry import SIMPLE_CONVERTER_ROUTES
from Blueprints.main.tools_registry import TOOLS
from Blueprints.services.convertions_services.documents.pdf_ocr_docx_service import convert_pdf_ocr_docx
from Blueprints.services.convertions_services.documents.pdf_ocr_service import convert_pdf_ocr
from Blueprints.services.convertions_services.documents.pdf_ocr_txt_service import convert_pdf_ocr_txt
from Blueprints.services.convertions_services.documents.pdf_organize_service import convert_pdf_organize
from Blueprints.services.convertions_services.documents.pdf_remove_pages_service import convert_pdf_remove_pages
from Blueprints.services.convertions_services.documents.pdf_watermark_service import convert_pdf_watermark
from Blueprints.services.convertions_services.images.image_compress_service import convert_image_compress
from Blueprints.services.convertions_services.images.image_resize_service import convert_image_resize
from config import Config
from extensions import db
from models import ConversionJob, Usuario
from security import CSRF_FIELD_NAME, CSRF_SESSION_KEY, clear_rate_limit_state


def tesseract_is_available() -> bool:
    try:
        pymupdf.get_tessdata()
    except RuntimeError:
        return False

    return True


def write_numbered_pdf(path: Path, page_count: int) -> None:
    with pymupdf.open() as document:
        for page_number in range(1, page_count + 1):
            document.new_page().insert_text((72, 72), f"Pagina {page_number}", fontsize=14)

        document.save(path)


def read_page_texts(path: Path) -> list[str]:
    with pymupdf.open(path) as document:
        return [page.get_text().strip() for page in document]


def write_scanned_pdf(path: Path, text: str) -> None:
    with pymupdf.open() as source:
        page = source.new_page()
        page.insert_text((72, 120), text, fontsize=22)
        pixmap = page.get_pixmap(dpi=200)

    with pymupdf.open() as scanned:
        scanned_page = scanned.new_page()
        scanned_page.insert_image(scanned_page.rect, stream=pixmap.tobytes("png"))
        scanned.save(path)


def write_noisy_image(path: Path, image_format: str, size: tuple[int, int] = (800, 600)) -> None:
    image = Image.effect_noise(size, 60).convert("RGB")
    image.save(path, image_format, quality=100)


class PdfOrganizeTests(unittest.TestCase):
    def test_moves_the_chosen_pages_to_the_front(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "entrada.pdf"
            output_path = Path(temp_dir) / "saida.pdf"
            write_numbered_pdf(input_path, 5)

            convert_pdf_organize(input_path, output_path, {"page_order": "3,1"})

            texts = read_page_texts(output_path)

        self.assertEqual(["Pagina 3", "Pagina 1", "Pagina 2", "Pagina 4", "Pagina 5"], texts)


class PdfRemovePagesTests(unittest.TestCase):
    def test_removes_pages_and_ranges_keeping_the_order(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "entrada.pdf"
            output_path = Path(temp_dir) / "saida.pdf"
            write_numbered_pdf(input_path, 6)

            convert_pdf_remove_pages(input_path, output_path, {"pages_to_delete": "1,4-5"})

            texts = read_page_texts(output_path)

        self.assertEqual(["Pagina 2", "Pagina 3", "Pagina 6"], texts)

    def test_refuses_an_empty_or_unknown_page(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "entrada.pdf"
            write_numbered_pdf(input_path, 2)

            for pages in ("", ",", "3"):
                with self.subTest(pages=pages):
                    with self.assertRaises(ValueError):
                        convert_pdf_remove_pages(input_path, Path(temp_dir) / "saida.pdf", {"pages_to_delete": pages})

    def test_refuses_to_delete_every_page(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "entrada.pdf"
            write_numbered_pdf(input_path, 2)

            with self.assertRaises(ValueError):
                convert_pdf_remove_pages(input_path, Path(temp_dir) / "saida.pdf", {"pages_to_delete": "1-2"})


class PdfWatermarkTests(unittest.TestCase):
    def test_every_page_gets_the_watermark_inside_the_page(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "entrada.pdf"
            output_path = Path(temp_dir) / "saida.pdf"
            write_numbered_pdf(input_path, 3)

            with pymupdf.open(input_path) as document:
                document[1].set_rotation(90)
                document[2].set_rotation(270)
                document.saveIncr()

            for position in ("diagonal", "center", "top", "bottom"):
                with self.subTest(position=position):
                    convert_pdf_watermark(
                        input_path,
                        output_path,
                        {"watermark_text": "CONFIDENCIAL", "watermark_position": position},
                    )

                    with pymupdf.open(output_path) as document:
                        for page in document:
                            matches = page.search_for("CONFIDENCIAL")
                            visible_matches = [match * page.rotation_matrix for match in matches]

                            self.assertEqual(1, len(matches))
                            self.assertTrue(page.rect.contains(visible_matches[0]))

                            if position != "diagonal":
                                self.assertGreater(visible_matches[0].width, visible_matches[0].height)

    def test_requires_text(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "entrada.pdf"
            write_numbered_pdf(input_path, 1)

            with self.assertRaises(ValueError):
                convert_pdf_watermark(input_path, Path(temp_dir) / "saida.pdf", {"watermark_text": "  "})


class ImageCompressTests(unittest.TestCase):
    def test_compression_keeps_format_and_reduces_size(self) -> None:
        for image_format, extension in (("JPEG", "jpg"), ("PNG", "png"), ("WEBP", "webp")):
            with self.subTest(image_format=image_format), tempfile.TemporaryDirectory() as temp_dir:
                input_path = Path(temp_dir) / f"foto.{extension}"
                output_path = Path(temp_dir) / f"saida.{extension}"
                write_noisy_image(input_path, image_format)

                convert_image_compress(input_path, output_path, {"compression_level": "strong"})

                with Image.open(output_path) as image:
                    self.assertEqual(image_format, image.format)

                self.assertLessEqual(output_path.stat().st_size, input_path.stat().st_size)

    def test_output_is_never_bigger_than_input(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "pequena.png"
            output_path = Path(temp_dir) / "saida.png"
            Image.new("RGB", (10, 10), (255, 0, 0)).save(input_path, "PNG", optimize=True)

            convert_image_compress(input_path, output_path, {"compression_level": "light"})

            self.assertLessEqual(output_path.stat().st_size, input_path.stat().st_size)


class ImageResizeTests(unittest.TestCase):
    def resize(self, size: tuple[int, int], options: dict) -> tuple[int, int]:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "foto.png"
            output_path = Path(temp_dir) / "saida.png"
            Image.new("RGB", size, (0, 128, 255)).save(input_path, "PNG")

            convert_image_resize(input_path, output_path, options)

            with Image.open(output_path) as image:
                return image.size

    def test_resizes_by_percent(self) -> None:
        self.assertEqual((400, 300), self.resize((800, 600), {"resize_mode": "percent", "resize_percent": "50"}))

    def test_keeps_proportion_with_one_or_two_dimensions(self) -> None:
        self.assertEqual((200, 150), self.resize((800, 600), {"resize_mode": "dimensions", "resize_width": "200"}))
        self.assertEqual((400, 300), self.resize((800, 600), {"resize_mode": "dimensions", "resize_height": "300"}))
        self.assertEqual((200, 150), self.resize((800, 600), {"resize_mode": "dimensions", "resize_width": "200", "resize_height": "500"}))

    def test_refuses_missing_or_huge_sizes(self) -> None:
        with self.assertRaises(ValueError):
            self.resize((800, 600), {"resize_mode": "dimensions", "resize_width": "0", "resize_height": "0"})

        with self.assertRaises(ValueError):
            self.resize((4000, 3000), {"resize_mode": "percent", "resize_percent": "400"})


@unittest.skipUnless(tesseract_is_available(), "Tesseract (tessdata) nao instalado")
class PdfOcrTests(unittest.TestCase):
    def test_scanned_pdf_becomes_searchable(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "escaneado.pdf"
            output_path = Path(temp_dir) / "pesquisavel.pdf"
            write_scanned_pdf(input_path, "Contrato de aluguel 2026")

            convert_pdf_ocr(input_path, output_path, {"ocr_language": "por+eng"})

            with pymupdf.open(output_path) as document:
                matches = document[0].search_for("Contrato")

        self.assertTrue(matches)

    def test_scanned_pdf_to_txt_and_docx(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            input_path = Path(temp_dir) / "escaneado.pdf"
            txt_path = Path(temp_dir) / "texto.txt"
            docx_path = Path(temp_dir) / "texto.docx"
            write_scanned_pdf(input_path, "Recibo de pagamento")

            convert_pdf_ocr_txt(input_path, txt_path)
            convert_pdf_ocr_docx(input_path, docx_path)

            txt_text = txt_path.read_text(encoding="utf-8")
            docx_text = "\n".join(paragraph.text for paragraph in Document(docx_path).paragraphs)

        self.assertIn("Recibo", txt_text)
        self.assertIn("Recibo", docx_text)


class NewToolRouteTests(unittest.TestCase):
    token = "test-csrf-token-with-enough-length-123"

    def setUp(self) -> None:
        clear_rate_limit_state()
        self.temp_dir = tempfile.TemporaryDirectory()
        Config.SQLALCHEMY_DATABASE_URI = "sqlite:///:memory:"
        Config.SQLALCHEMY_ENGINE_OPTIONS = {}
        self.app = create_app()
        self.app.config.update(TESTING=True)
        self.app.instance_path = self.temp_dir.name

        with self.app.app_context():
            db.create_all()

        self.client = self.app.test_client()

        with self.client.session_transaction() as session:
            session[CSRF_SESSION_KEY] = self.token

    def tearDown(self) -> None:
        with self.app.app_context():
            db.session.remove()
            db.drop_all()

        self.temp_dir.cleanup()

    def post_files(self, route: str, files: list[tuple[bytes, str]]):
        uploads = [(io.BytesIO(content), name) for content, name in files]

        with patch("Blueprints.services.convertions_services.upload_flow.job_submission.submit_conversion_job"):
            return self.client.post(
                route,
                data={CSRF_FIELD_NAME: self.token, "files": uploads},
                content_type="multipart/form-data",
            )

    def login_as_pro(self) -> None:
        with self.app.app_context():
            user = Usuario(email="pro@example.com", plano="pro")
            db.session.add(user)
            db.session.commit()
            user_id = user.id

        with self.client.session_transaction() as session:
            session["_user_id"] = str(user_id)
            session["_fresh"] = True

    def png_bytes(self) -> bytes:
        buffer = io.BytesIO()
        Image.new("RGB", (20, 20), (10, 20, 30)).save(buffer, "PNG")

        return buffer.getvalue()

    def test_free_user_is_sent_to_plans_page_for_ocr(self) -> None:
        response = self.post_files("/convert/pdf-ocr", [(b"%PDF-1.4", "escaneado.pdf")])

        self.assertEqual(302, response.status_code)
        self.assertTrue(response.headers["Location"].endswith("/planos"))

    def test_pro_user_can_start_ocr(self) -> None:
        self.login_as_pro()
        response = self.post_files("/convert/pdf-ocr", [(self.minimal_pdf_bytes(), "escaneado.pdf")])

        self.assertEqual(302, response.status_code)
        self.assertIn("/conversions/", response.headers["Location"])

    def minimal_pdf_bytes(self) -> bytes:
        with pymupdf.open() as document:
            document.new_page()
            return document.tobytes()

    def test_image_tool_keeps_the_input_format_in_the_output_name(self) -> None:
        response = self.post_files("/convert/image-compress", [(self.png_bytes(), "logo.png")])

        self.assertEqual(302, response.status_code)

        with self.app.app_context():
            job = ConversionJob.query.one()

        self.assertEqual("logo_comprimida.png", job.output_filename)

    def test_image_tool_refuses_mixed_formats(self) -> None:
        jpg_buffer = io.BytesIO()
        Image.new("RGB", (20, 20)).save(jpg_buffer, "JPEG")

        response = self.post_files(
            "/convert/image-resize",
            [(self.png_bytes(), "a.png"), (jpg_buffer.getvalue(), "b.jpg")],
        )

        self.assertEqual(400, response.status_code)

    def test_new_tool_pages_render(self) -> None:
        for slug in ("pdf-organize", "pdf-remove-pages", "pdf-extract-pages", "pdf-split-size", "pdf-compress-target", "pdf-number-pages", "pdf-redact", "pdf-to-pdfa", "pdf-sign", "pdf-watermark", "pdf-ocr", "pdf-ocr-docx", "pdf-ocr-txt", "image-compress", "image-resize"):
            with self.subTest(slug=slug):
                response = self.client.get(f"/tools/{slug}")
                self.assertEqual(200, response.status_code)

        ocr_page = self.client.get("/tools/pdf-ocr").get_data(as_text=True)
        self.assertIn("exclusiva do plano PRO", ocr_page)


class ProOnlyCatalogTests(unittest.TestCase):
    def test_catalog_and_routes_agree_on_pro_only_tools(self) -> None:
        pro_routes = {route.url_rule for route in SIMPLE_CONVERTER_ROUTES if route.pro_only}
        pro_catalog = {tool["route"] for tools in TOOLS.values() for tool in tools if tool.get("pro_only")}

        self.assertEqual(
            {
                "/convert/pdf-ocr",
                "/convert/pdf-ocr-docx",
                "/convert/pdf-ocr-txt",
                "/convert/pdf-redact",
            },
            pro_routes,
        )
        self.assertEqual(pro_routes, pro_catalog)


if __name__ == "__main__":
    unittest.main()
