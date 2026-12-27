import base64
import io
import struct
import sys
import tempfile
import unittest
import zlib
from pathlib import Path

import pymupdf
from PIL import Image, ImageChops, ImageDraw


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents.pdf_sign_service import convert_pdf_sign


RED = (220, 0, 0, 255)
BLUE = (0, 0, 220, 255)
PAGE_TEXT = "Procuração: o réu não compareceu à audiência."


def to_data_url(image: Image.Image) -> str:
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")

    return f"data:image/png;base64,{base64.b64encode(buffer.getvalue()).decode()}"


def create_signature(size: tuple[int, int] = (300, 100)) -> Image.Image:
    width, height = size
    image = Image.new("RGBA", size, (0, 0, 0, 0))
    drawing = ImageDraw.Draw(image)
    drawing.rectangle((0, 0, width // 2 - 1, height // 2 - 1), fill=RED)
    drawing.rectangle((width // 2, height // 2, width, height), fill=BLUE)

    return image


def create_huge_png() -> str:
    def chunk(name: bytes, data: bytes) -> bytes:
        return struct.pack(">I", len(data)) + name + data + struct.pack(">I", zlib.crc32(name + data))

    header = struct.pack(">IIBBBBB", 5000, 5000, 8, 6, 0, 0, 0)
    png = b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", header) + chunk(b"IDAT", zlib.compress(b"")) + chunk(b"IEND", b"")

    return f"data:image/png;base64,{base64.b64encode(png).decode()}"


class PdfSignTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.source = Path(folder.name) / "contrato.pdf"
        self.output = Path(folder.name) / "assinado.pdf"
        self.options = {
            "signature_image": to_data_url(create_signature()),
            "signature_page": "1",
            "signature_x": "500",
            "signature_y": "700",
            "signature_width": "300",
        }

    def write_pdf(self, page_count: int = 1, rotation: int = 0, cropbox: tuple | None = None) -> None:
        with pymupdf.open() as document:
            for _ in range(page_count):
                page = document.new_page(width=600, height=800)
                page.insert_text((150, 300), PAGE_TEXT, fontsize=12)

                if cropbox:
                    page.set_cropbox(pymupdf.Rect(cropbox))

                page.set_rotation(rotation)

            document.save(self.source)

    def sign(self, **changes) -> None:
        convert_pdf_sign(self.source, self.output, options={**self.options, **changes})

    def assert_sign_error(self, expected_text: str, **changes) -> None:
        with self.assertRaises(ValueError) as raised:
            self.sign(**changes)

        self.assertIn(expected_text, str(raised.exception))
        self.assertFalse(self.output.exists())

    def find_ink(self, main_channel: int, page_index: int = 0) -> tuple[int, int, int, int] | None:
        with pymupdf.open(self.output) as document:
            pixmap = document[page_index].get_pixmap()

        channels = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples).split()
        mask = channels[main_channel].point(lambda value: 255 if value > 180 else 0)

        for channel in channels[:main_channel] + channels[main_channel + 1 :]:
            mask = ImageChops.multiply(mask, channel.point(lambda value: 255 if value < 60 else 0))

        return mask.getbbox()

    def find_red(self, page_index: int = 0) -> tuple[int, int, int, int] | None:
        return self.find_ink(main_channel=0, page_index=page_index)

    def find_blue(self) -> tuple[int, int, int, int] | None:
        return self.find_ink(main_channel=2)

    def assert_box(self, actual: tuple | None, expected: tuple[float, ...]) -> None:
        self.assertIsNotNone(actual)

        for actual_side, expected_side in zip(actual, expected, strict=True):
            self.assertAlmostEqual(actual_side, expected_side, delta=2)

    def assert_upright_signature(self, page_width: float, page_height: float) -> None:
        left = page_width * 0.5
        top = page_height * 0.7
        width = page_width * 0.3
        height = width / 3

        self.assert_box(self.find_red(), (left, top, left + width / 2, top + height / 2))
        self.assert_box(self.find_blue(), (left + width / 2, top + height / 2, left + width, top + height))

    def test_signature_goes_to_the_chosen_place_and_text_is_kept(self):
        self.write_pdf()
        self.sign()

        self.assert_upright_signature(600, 800)

        with pymupdf.open(self.output) as document:
            self.assertEqual(document[0].get_text().strip(), PAGE_TEXT)

    def test_signature_is_upright_on_rotated_pages(self):
        for rotation in (90, 180, 270):
            with self.subTest(rotation=rotation):
                self.write_pdf(rotation=rotation)
                self.sign()

                self.assert_upright_signature(*((600, 800) if rotation == 180 else (800, 600)))

    def test_signature_respects_displaced_cropbox(self):
        for rotation in (0, 90, 180, 270):
            with self.subTest(rotation=rotation):
                self.write_pdf(rotation=rotation, cropbox=(100, 150, 500, 750))
                self.sign()

                self.assert_upright_signature(*((400, 600) if rotation in (0, 180) else (600, 400)))

    def test_only_the_chosen_page_is_signed(self):
        self.write_pdf(page_count=3)
        self.sign(signature_page="2")

        self.assertIsNone(self.find_red(page_index=0))
        self.assertIsNotNone(self.find_red(page_index=1))
        self.assertIsNone(self.find_red(page_index=2))

    def test_transparent_background_does_not_cover_the_text(self):
        self.write_pdf()

        with pymupdf.open(self.source) as document:
            text_box = document[0].search_for("Procuração")[0]
            text_before = document[0].get_pixmap(clip=text_box).samples

        signature = Image.new("RGBA", (600, 800), (0, 0, 0, 0))
        ImageDraw.Draw(signature).rectangle((0, 700, 599, 799), fill=RED)
        self.sign(
            signature_image=to_data_url(signature),
            signature_x="0",
            signature_y="0",
            signature_width="1000",
        )

        self.assert_box(self.find_red(), (0, 700, 600, 800))

        with pymupdf.open(self.output) as document:
            text_after = document[0].get_pixmap(clip=text_box).samples

        self.assertLess(min(text_before), 60)
        self.assertLessEqual(max(abs(before - after) for before, after in zip(text_before, text_after, strict=True)), 2)

    def test_half_transparent_ink_stays_half_transparent(self):
        self.write_pdf()
        signature = create_signature()
        signature.putpixel((299, 0), (0, 0, 0, 0))
        signature.paste((0, 0, 0, 128), (0, 0, 150, 100))
        self.sign(signature_image=to_data_url(signature))

        with pymupdf.open(self.output) as document:
            red, green, blue = document[0].get_pixmap().pixel(340, 580)

        self.assertAlmostEqual(red, 127, delta=4)
        self.assertEqual((red, red), (green, blue))

    def test_signature_never_leaves_the_page(self):
        self.write_pdf()
        self.sign(signature_x="1000", signature_y="1000")

        self.assert_box(self.find_red(), (420, 740, 510, 770))
        self.assert_box(self.find_blue(), (510, 770, 600, 800))

    def test_tall_signature_is_reduced_to_fit_the_page(self):
        self.write_pdf()
        self.sign(signature_image=to_data_url(create_signature((100, 400))), signature_width="1000")

        self.assert_box(self.find_red(), (300, 0, 400, 400))
        self.assert_box(self.find_blue(), (400, 400, 500, 800))

    def test_form_fields_stay_editable(self):
        with pymupdf.open() as document:
            page = document.new_page(width=600, height=800)
            field = pymupdf.Widget()
            field.field_name = "nome"
            field.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
            field.field_value = "João da Conceição"
            field.rect = pymupdf.Rect(50, 50, 300, 80)
            page.add_widget(field)
            document.save(self.source)

        self.sign()

        with pymupdf.open(self.output) as document:
            self.assertEqual([widget.field_value for widget in document[0].widgets()], ["João da Conceição"])

        self.assertIsNotNone(self.find_red())

    def test_page_must_exist(self):
        self.write_pdf(page_count=2)

        self.assert_sign_error("vai até a página 2", signature_page="3")
        self.assert_sign_error("vai até a página 2", signature_page="-1")

    def test_invalid_position_is_refused(self):
        self.write_pdf()

        self.assert_sign_error("posição da assinatura", signature_x="abc")
        self.assert_sign_error("posição da assinatura", signature_width="nan")

    def test_missing_signature_is_refused(self):
        self.write_pdf()

        self.assert_sign_error("Desenhe ou envie", signature_image="")

    def test_blank_signature_is_refused(self):
        self.write_pdf()
        noisy_transparent = Image.new("RGBA", (50, 20), (0, 0, 0, 0))
        noisy_transparent.putpixel((3, 3), (255, 0, 0, 0))
        transparent = Image.new("RGBA", (50, 20), (0, 0, 0, 0))
        white = Image.new("RGB", (50, 20), "white")

        for blank in (noisy_transparent, transparent, white):
            self.assert_sign_error("em branco", signature_image=to_data_url(blank))

    def test_invalid_images_are_refused(self):
        self.write_pdf()
        jpeg = io.BytesIO()
        Image.new("RGB", (50, 20), "red").save(jpeg, format="JPEG")
        jpeg_text = base64.b64encode(jpeg.getvalue()).decode()
        truncated_png = base64.b64encode(base64.b64decode(self.options["signature_image"].split(",")[1])[:120]).decode()

        for data_url in (
            "assinatura",
            "data:image/svg+xml;base64,PHN2Zy8+",
            "data:image/png;base64,###",
            "data:image/png;base64,",
            f"data:image/jpeg;base64,{jpeg_text}",
            f"data:image/png;base64,{jpeg_text}",
            f"data:image/png;base64,{truncated_png}",
        ):
            with self.subTest(data_url=data_url[:40]):
                self.assert_sign_error("Não foi possível ler a imagem", signature_image=data_url)

    def test_oversized_images_are_refused(self):
        self.write_pdf()

        self.assert_sign_error("dimensões grandes", signature_image=create_huge_png())
        self.assert_sign_error("grande demais", signature_image="data:image/png;base64," + "A" * 400_000)

    def test_protected_pdf_is_refused(self):
        with pymupdf.open() as document:
            document.new_page()
            document.save(self.source, encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="segredo", owner_pw="segredo")

        self.assert_sign_error("protegido por senha")


if __name__ == "__main__":
    unittest.main()
