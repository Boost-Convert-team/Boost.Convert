import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
from PIL import Image, ImageCms, ImageOps

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents.jpg_to_pdf_service import convert_jpg_pdf
from Blueprints.services.convertions_services.images import image_loading
from Blueprints.services.convertions_services.images.heic_to_jpg_service import convert_heic_jpg
from Blueprints.services.convertions_services.images.image_compress_service import convert_image_compress
from Blueprints.services.convertions_services.images.image_loading import PixelBudget, register_heif_support
from Blueprints.services.convertions_services.images.image_resize_service import convert_image_resize
from Blueprints.services.convertions_services.images.images_to_pdf_service import convert_images_pdf
from Blueprints.services.convertions_services.images.jpg_to_png_service import convert_jpg_png
from Blueprints.services.convertions_services.images.jpg_to_svg_service import convert_jpg_svg
from Blueprints.services.convertions_services.images.jpg_to_webp_service import convert_jpg_webp
from Blueprints.services.convertions_services.images.png_to_jpg_service import convert_png_jpg
from Blueprints.services.convertions_services.images.png_to_svg_service import convert_png_svg
from Blueprints.services.convertions_services.images.png_to_webp_service import convert_png_webp
from Blueprints.services.convertions_services.images.webp_to_jpg_service import convert_webp_jpg
from Blueprints.services.convertions_services.images.webp_to_png_service import convert_webp_png

EXIF_ORIENTATION = 0x0112
RED = (200, 30, 30)
CONVERTERS_BY_EXTENSION = {
    "jpg": (
        (convert_jpg_png, "png"),
        (convert_jpg_webp, "webp"),
        (convert_jpg_svg, "svg"),
        (convert_jpg_pdf, "pdf"),
        (convert_image_compress, "jpg"),
        (convert_image_resize, "jpg"),
    ),
    "png": (
        (convert_png_jpg, "jpg"),
        (convert_png_webp, "webp"),
        (convert_png_svg, "svg"),
        (convert_image_compress, "png"),
        (convert_image_resize, "png"),
    ),
    "webp": (
        (convert_webp_jpg, "jpg"),
        (convert_webp_png, "png"),
        (convert_image_compress, "webp"),
        (convert_image_resize, "webp"),
    ),
    "heic": ((convert_heic_jpg, "jpg"),),
}


def run_converter(converter, input_path: Path, output_path: Path) -> None:
    if converter is convert_image_resize:
        converter(input_path, output_path, {"resize_mode": "percent", "resize_percent": "50"})
        return

    converter(input_path, output_path)


class ImageTestCase(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)

    def path(self, name: str) -> Path:
        return self.directory / name

    def write_sideways_photo(self, name: str) -> Path:
        exif = Image.Exif()
        exif[EXIF_ORIENTATION] = 6
        photo = Image.new("RGB", (80, 40), "white")
        photo.paste(RED, (0, 0, 40, 40))
        photo.save(self.path(name), exif=exif.tobytes(), quality=95)

        return self.path(name)

    def assert_color_close(self, actual, expected, tolerance: int = 12) -> None:
        for actual_channel, expected_channel in zip(actual, expected):
            self.assertAlmostEqual(actual_channel, expected_channel, delta=tolerance)


class PhoneOrientationTests(ImageTestCase):
    def test_every_raster_conversion_delivers_the_photo_upright(self) -> None:
        converters = (
            (convert_jpg_png, "foto.jpg", "png"),
            (convert_jpg_webp, "foto.jpg", "webp"),
            (convert_png_jpg, "foto.png", "jpg"),
            (convert_png_webp, "foto.png", "webp"),
            (convert_webp_jpg, "foto.webp", "jpg"),
            (convert_webp_png, "foto.webp", "png"),
        )

        for converter, source_name, extension in converters:
            with self.subTest(converter=converter.__name__):
                output_path = self.path(f"{converter.__name__}.{extension}")
                converter(self.write_sideways_photo(source_name), output_path)

                with Image.open(output_path) as image:
                    self.assertEqual(image.size, (40, 80))
                    self.assertEqual(image.getexif().get(EXIF_ORIENTATION, 1), 1)
                    self.assert_color_close(image.convert("RGB").getpixel((20, 15)), RED)
                    self.assert_color_close(image.convert("RGB").getpixel((20, 65)), (255, 255, 255))

    def test_jpg_to_pdf_delivers_the_photo_upright(self) -> None:
        convert_jpg_pdf(self.write_sideways_photo("foto.jpg"), self.path("foto.pdf"))

        with pymupdf.open(self.path("foto.pdf")) as document:
            self.assertEqual((document[0].rect.width, document[0].rect.height), (40, 80))
            self.assert_color_close(document[0].get_pixmap().pixel(20, 15), RED)

    def test_svg_wrappers_use_the_upright_size(self) -> None:
        for converter, source_name in ((convert_jpg_svg, "foto.jpg"), (convert_png_svg, "foto.png")):
            with self.subTest(converter=converter.__name__):
                converter(self.write_sideways_photo(source_name), self.path("foto.svg"))

                self.assertIn('width="40" height="80"', self.path("foto.svg").read_text(encoding="utf-8"))

    def test_broken_exif_does_not_stop_the_conversion(self) -> None:
        Image.new("RGB", (20, 10)).save(self.path("foto.jpg"), exif=b"Exif\x00\x00lixo sem sentido")

        convert_jpg_png(self.path("foto.jpg"), self.path("foto.png"))

        with Image.open(self.path("foto.png")) as image:
            self.assertEqual(image.size, (20, 10))


class ColorAndTransparencyTests(ImageTestCase):
    def test_transparent_color_key_becomes_white_in_jpg(self) -> None:
        cases = (("RGB", (0, 0, 0), RED), ("L", 0, 200))

        for mode, transparent_color, visible_color in cases:
            with self.subTest(mode=mode):
                image = Image.new(mode, (40, 20), transparent_color)
                image.paste(visible_color, (0, 0, 20, 20))
                image.save(self.path("logo.png"), transparency=transparent_color)

                convert_png_jpg(self.path("logo.png"), self.path("logo.jpg"))

                with Image.open(self.path("logo.jpg")) as converted:
                    self.assertGreater(min(converted.convert("RGB").getpixel((34, 10))), 245)

    def test_png_with_transparent_color_key_can_be_compressed(self) -> None:
        image = Image.effect_noise((80, 60), 60).convert("RGB")
        image.paste((0, 0, 0), (40, 0, 80, 60))
        image.save(self.path("logo.png"), transparency=(0, 0, 0))

        convert_image_compress(self.path("logo.png"), self.path("menor.png"))

        with Image.open(self.path("menor.png")) as compressed:
            self.assertEqual(compressed.convert("RGBA").getpixel((60, 30))[3], 0)

    def test_16_bit_png_keeps_its_shades(self) -> None:
        shades = Image.linear_gradient("L")
        shades.convert("I").point(lambda value: value * 257).convert("I;16").save(self.path("raio_x.png"))

        for converter, extension in ((convert_png_jpg, "jpg"), (convert_png_webp, "webp")):
            with self.subTest(extension=extension):
                converter(self.path("raio_x.png"), self.path(f"saida.{extension}"))

                with Image.open(self.path(f"saida.{extension}")) as converted:
                    self.assertAlmostEqual(converted.convert("L").getpixel((128, 128)), 128, delta=3)

    def test_cmyk_jpg_becomes_png(self) -> None:
        Image.new("RGB", (20, 20), RED).convert("CMYK").save(self.path("grafica.jpg"), quality=95)

        convert_jpg_png(self.path("grafica.jpg"), self.path("grafica.png"))

        with Image.open(self.path("grafica.png")) as converted:
            self.assert_color_close(converted.convert("RGB").getpixel((10, 10)), RED)

    def test_icc_profile_is_kept_only_when_it_matches_the_output_colors(self) -> None:
        rgb_profile = ImageCms.ImageCmsProfile(ImageCms.createProfile("sRGB")).tobytes()
        cmyk_profile = rgb_profile[:16] + b"CMYK" + rgb_profile[20:]
        cases = (("RGB", rgb_profile, True), ("CMYK", cmyk_profile, False))

        for mode, profile, should_keep in cases:
            with self.subTest(mode=mode):
                Image.new(mode, (20, 20)).save(self.path("foto.jpg"), icc_profile=profile)

                convert_image_compress(self.path("foto.jpg"), self.path("saida.jpg"))
                convert_jpg_webp(self.path("foto.jpg"), self.path("saida.webp"))

                with Image.open(self.path("saida.webp")) as converted:
                    self.assertEqual("icc_profile" in converted.info, should_keep)

    def test_paletted_png_is_resized_with_smooth_edges(self) -> None:
        image = Image.new("P", (200, 200))
        image.putpalette([255, 255, 255, 0, 0, 0])
        image.paste(1, (0, 0, 101, 200))
        image.save(self.path("texto.png"))

        convert_image_resize(self.path("texto.png"), self.path("menor.png"), {"resize_percent": "50"})

        with Image.open(self.path("menor.png")) as resized:
            shades = {resized.convert("L").getpixel((column, 50)) for column in range(100)}
        self.assertTrue(any(20 < shade < 235 for shade in shades))


class AnimationTests(ImageTestCase):
    def write_animation(self, name: str) -> Path:
        frames = [Image.effect_noise((60, 40), 50 + index).convert("RGB") for index in range(3)]
        frames[0].save(
            self.path(name),
            save_all=True,
            append_images=frames[1:],
            duration=[100, 200, 300],
            **({"quality": 100} if name.endswith("webp") else {}),
        )

        return self.path(name)

    def test_compress_and_resize_keep_every_frame(self) -> None:
        for extension in ("webp", "png"):
            for converter in (convert_image_compress, convert_image_resize):
                with self.subTest(extension=extension, converter=converter.__name__):
                    output_path = self.path(f"saida.{extension}")
                    run_converter(converter, self.write_animation(f"animada.{extension}"), output_path)

                    with Image.open(output_path) as image:
                        self.assertEqual(image.n_frames, 3)


class BrokenAndHugeImageTests(ImageTestCase):
    def write_source(self, extension: str) -> Path:
        register_heif_support()
        source = self.path(f"origem.{extension}")
        Image.effect_noise((300, 300), 60).convert("RGB").save(source)

        return source

    def test_truncated_file_fails_with_a_clear_message(self) -> None:
        for extension, converters in CONVERTERS_BY_EXTENSION.items():
            source = self.write_source(extension)
            source.write_bytes(source.read_bytes()[: source.stat().st_size // 2])

            for converter, output_extension in converters:
                with self.subTest(converter=converter.__name__, extension=extension):
                    with self.assertRaisesRegex(ValueError, "incompleto ou corrompido"):
                        run_converter(converter, source, self.path(f"saida.{output_extension}"))

    def test_too_many_megapixels_fail_before_decoding(self) -> None:
        for extension, converters in CONVERTERS_BY_EXTENSION.items():
            source = self.write_source(extension)

            for converter, output_extension in converters:
                with (
                    self.subTest(converter=converter.__name__, extension=extension),
                    patch.object(image_loading, "MAX_IMAGE_PIXELS", 50_000),
                    patch.object(image_loading, "load_pixels") as load_pixels,
                    self.assertRaisesRegex(ValueError, "megapixels"),
                ):
                    run_converter(converter, source, self.path(f"saida.{output_extension}"))

                load_pixels.assert_not_called()

    def test_phone_mpo_photo_is_accepted_as_jpg(self) -> None:
        photo = Image.effect_noise((60, 40), 60).convert("RGB")
        photo.save(self.path("retrato.jpg"), "MPO", save_all=True, append_images=[photo], quality=100)

        for converter in (convert_image_compress, convert_image_resize):
            with self.subTest(converter=converter.__name__):
                run_converter(converter, self.path("retrato.jpg"), self.path("saida.jpg"))

                with Image.open(self.path("saida.jpg")) as converted:
                    self.assertEqual(converted.format, "JPEG")

    def test_pixel_budget_makes_heavy_images_wait_for_each_other(self) -> None:
        budget = PixelBudget(100)
        running = 0
        peak = 0
        lock = threading.Lock()

        def convert_heavy_image() -> None:
            nonlocal running, peak

            with budget.reserve(1_000):
                with lock:
                    running += 1
                    peak = max(peak, running)

                time.sleep(0.02)

                with lock:
                    running -= 1

        threads = [threading.Thread(target=convert_heavy_image) for _ in range(5)]

        for thread in threads:
            thread.start()

        for thread in threads:
            thread.join(timeout=5)

        self.assertEqual(peak, 1)
        self.assertEqual(budget.available, 100)


class PhotosToPdfTests(ImageTestCase):
    def test_jpg_to_pdf_does_not_recompress_the_photo(self) -> None:
        source = self.path("foto.jpg")
        Image.effect_noise((320, 240), 60).convert("RGB").save(source, quality=92)

        convert_jpg_pdf(source, self.path("foto.pdf"))

        with pymupdf.open(self.path("foto.pdf")) as document:
            xref = document[0].get_images()[0][0]
            self.assertEqual(document.extract_image(xref)["image"], source.read_bytes())

    def test_rotated_phone_photo_is_turned_without_recompression(self) -> None:
        source = self.path("foto.jpg")

        for orientation in range(2, 9):
            with self.subTest(orientation=orientation):
                exif = Image.Exif()
                exif[EXIF_ORIENTATION] = orientation
                photo = Image.new("RGB", (160, 80), "white")
                photo.paste(RED, (0, 0, 80, 40))
                photo.save(source, exif=exif.tobytes(), quality=95)

                convert_jpg_pdf(source, self.path("foto.pdf"))

                with Image.open(source) as original, pymupdf.open(self.path("foto.pdf")) as document:
                    upright = ImageOps.exif_transpose(original)
                    pixmap = document[0].get_pixmap()
                    self.assertEqual((pixmap.width, pixmap.height), upright.size)

                    for x in (upright.width // 4, upright.width * 3 // 4):
                        for y in (upright.height // 4, upright.height * 3 // 4):
                            self.assert_color_close(pixmap.pixel(x, y), upright.getpixel((x, y)))

                    if orientation in {3, 6, 8}:
                        embedded_image = document.extract_image(document[0].get_images()[0][0])["image"]
                        self.assertEqual(embedded_image, source.read_bytes())

    def test_large_photo_fits_an_a4_page(self) -> None:
        for size, expected in (((3000, 4000), (595, 793)), ((4000, 3000), (793, 595))):
            with self.subTest(size=size):
                Image.new("L", size).save(self.path("foto.jpg"))

                convert_jpg_pdf(self.path("foto.jpg"), self.path("foto.pdf"))

                with pymupdf.open(self.path("foto.pdf")) as document:
                    page = document[0].rect
                    self.assertEqual((round(page.width), round(page.height)), expected)
                    self.assertEqual(document[0].get_images()[0][2:4], size)

    def test_error_says_which_photo_is_broken(self) -> None:
        inputs = self.path("envio")
        inputs.mkdir()
        Image.new("RGB", (20, 20)).save(inputs / "001_input.jpg")
        (inputs / "002_input.jpg").write_bytes(b"\xff\xd8\xff" + b"lixo" * 50)

        with self.assertRaisesRegex(ValueError, "Arquivo 2 da lista"):
            convert_images_pdf(str(inputs), str(self.path("fotos.pdf")))

    def test_black_and_white_scan_stays_lossless(self) -> None:
        inputs = self.path("envio")
        inputs.mkdir()
        scan = Image.effect_noise((200, 300), 90).convert("1")
        scan.save(inputs / "001_input.png")

        convert_images_pdf(str(inputs), str(self.path("scan.pdf")))

        with pymupdf.open(self.path("scan.pdf")) as document:
            pixmap = document[0].get_pixmap(colorspace=pymupdf.csGRAY)
        self.assertEqual(pixmap.samples, scan.convert("L").tobytes())


if __name__ == "__main__":
    unittest.main()
