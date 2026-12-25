import base64
import io
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

from PIL import Image

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.images import svg_rendering
from Blueprints.services.convertions_services.images.svg_document import (
    MAX_SVG_PIXELS,
    read_svg_document,
)
from Blueprints.services.convertions_services.images.svg_to_jpg_service import convert_svg_jpg
from Blueprints.services.convertions_services.images.svg_to_png_service import convert_svg_png

NAMESPACE = 'xmlns="http://www.w3.org/2000/svg" xmlns:xlink="http://www.w3.org/1999/xlink"'
USE_BOMB = (
    f'<svg {NAMESPACE} width="10" height="10"><defs><rect id="a0" width="1" height="1"/>'
    + "".join(f'<g id="a{level + 1}">' + f'<use xlink:href="#a{level}"/>' * 10 + "</g>" for level in range(9))
    + '</defs><use xlink:href="#a9"/></svg>'
)
ENTITY_BOMB = (
    '<!DOCTYPE svg [<!ENTITY a "lollollollol">'
    + "".join(f'<!ENTITY {chr(98 + level)} "{f"&{chr(97 + level)};" * 10}">' for level in range(9))
    + f']><svg {NAMESPACE} width="10" height="10"><text>&j;</text></svg>'
)


class SvgTestCase(unittest.TestCase):
    def setUp(self) -> None:
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.directory = Path(directory.name)
        self.source = self.directory / "desenho.svg"
        self.output = self.directory / "saida.png"

    def write_svg(self, content: str) -> Path:
        self.source.write_text(content, encoding="utf-8")

        return self.source

    def convert_to_png(self, content: str) -> Image.Image:
        convert_svg_png(self.write_svg(content), self.output)

        with Image.open(self.output) as image:
            return image.convert("RGBA")


class HostileSvgTests(SvgTestCase):
    def test_hostile_files_fail_fast_with_a_clear_message(self) -> None:
        secret = self.directory / "segredo.txt"
        secret.write_text("segredo", encoding="utf-8")
        cases = {
            "entidade externa": (
                f'<!DOCTYPE svg [<!ENTITY x SYSTEM "{secret.as_uri()}">]>'
                f'<svg {NAMESPACE} width="10" height="10"><text>&x;</text></svg>',
                "corrompido",
            ),
            "billion laughs": (ENTITY_BOMB, "corrompido"),
            "bomba de use": (USE_BOMB, "elementos demais"),
            "use recursivo": (
                f'<svg {NAMESPACE} width="9" height="9"><g id="a"><use href="#a"/></g></svg>',
                "elementos demais",
            ),
            "grupos aninhados": (
                f'<svg {NAMESPACE} width="9" height="9">{"<g>" * 50000}{"</g>" * 50000}</svg>',
                "corrompido",
            ),
            "imagem local": (
                f'<svg {NAMESPACE} width="9" height="9"><image href="{secret.as_uri()}"/></svg>',
                "imagem externa",
            ),
            "imagem da rede interna": (
                f'<svg {NAMESPACE} width="9" height="9"><image xlink:href="http://127.0.0.1/x.png"/></svg>',
                "imagem externa",
            ),
            "sem tamanho": (f'<svg {NAMESPACE} width="0" height="0"/>', "largura e altura"),
            "cortado": (f'<svg {NAMESPACE} width="9" height="9"><rect', "corrompido"),
            "vazio": ("", "corrompido"),
        }

        for name, (content, message) in cases.items():
            with self.subTest(name), patch.object(svg_rendering, "render_with_browser") as browser:
                started_at = time.monotonic()

                with self.assertRaisesRegex(ValueError, message):
                    convert_svg_png(self.write_svg(content), self.output)

                self.assertLess(time.monotonic() - started_at, 20)
                browser.assert_not_called()

    def test_huge_embedded_image_is_refused_before_drawing(self) -> None:
        buffer = io.BytesIO()
        Image.new("1", (8000, 7000)).save(buffer, "PNG")
        encoded_image = base64.b64encode(buffer.getvalue()).decode("ascii")
        self.write_svg(
            f'<svg {NAMESPACE} width="9" height="9"><image href="data:image/png;base64,{encoded_image}"/></svg>'
        )

        with (
            patch.object(svg_rendering, "render_with_browser") as browser,
            self.assertRaisesRegex(ValueError, "megapixels"),
        ):
            convert_svg_png(self.source, self.output)

        browser.assert_not_called()

    def test_giant_drawing_is_reduced_to_a_safe_size(self) -> None:
        document = read_svg_document(
            self.write_svg(f'<svg {NAMESPACE} width="1000000" height="500000"><rect width="9" height="9"/></svg>')
        )

        self.assertLessEqual(document.width * document.height, MAX_SVG_PIXELS * 1.01)
        self.assertAlmostEqual(document.width / document.height, 2, places=2)
        self.assertEqual(document.root.get("viewBox"), "0 0 1e+06 500000")


class SvgSizeTests(SvgTestCase):
    def test_size_follows_the_units_of_the_file(self) -> None:
        cases = {
            'width="200" height="100"': (200, 100),
            'width="210mm" height="297mm"': (794, 1123),
            'width="100%" height="100%" viewBox="0 0 400 300"': (400, 300),
            'viewBox="0,0,24,24"': (24, 24),
            'width="80" viewBox="0 0 400 300"': (80, 60),
        }

        for attributes, expected in cases.items():
            with self.subTest(attributes):
                image = self.convert_to_png(f'<svg {NAMESPACE} {attributes}><path d="M0 0h9v9z"/></svg>')
                self.assertEqual(image.size, expected)

    def test_file_without_namespace_is_accepted(self) -> None:
        image = self.convert_to_png('<svg width="20" height="20"><rect width="20" height="20" fill="#ff0000"/></svg>')

        self.assertEqual(image.getpixel((10, 10)), (255, 0, 0, 255))


class SvgRendererChoiceTests(SvgTestCase):
    def test_simple_drawing_does_not_open_the_browser(self) -> None:
        with patch.object(svg_rendering, "render_with_browser") as browser:
            image = self.convert_to_png(
                f'<svg {NAMESPACE} width="20" height="20"><circle cx="10" cy="10" r="8" fill="#00ff00"/></svg>'
            )

        browser.assert_not_called()
        self.assertEqual(image.getpixel((10, 10)), (0, 255, 0, 255))
        self.assertEqual(image.getpixel((0, 0))[3], 0)

    def test_styles_gradients_and_text_go_to_the_browser(self) -> None:
        cases = (
            '<style>.a{fill:red}</style><rect class="a" width="9" height="9"/>',
            '<defs><linearGradient id="g"/></defs><rect fill="url(#g)" width="9" height="9"/>',
            '<text x="1" y="9">Ação</text>',
            '<rect style="opacity:.5" width="9" height="9"/>',
            '<path stroke-dasharray="2 1" d="M0 0h9"/>',
        )
        buffer = io.BytesIO()
        Image.new("RGBA", (9, 9), (1, 2, 3, 255)).save(buffer, "PNG")

        for content in cases:
            with (
                self.subTest(content),
                patch.object(svg_rendering, "render_with_browser", return_value=buffer.getvalue()) as browser,
            ):
                self.convert_to_png(f'<svg {NAMESPACE} width="9" height="9">{content}</svg>')
                browser.assert_called_once()

    def test_server_without_browser_still_converts(self) -> None:
        with patch.object(
            svg_rendering,
            "render_with_browser",
            side_effect=svg_rendering.BrowserUnavailableError,
        ):
            image = self.convert_to_png(f'<svg {NAMESPACE} width="90" height="30"><text x="1" y="20">Ação</text></svg>')

        self.assertEqual(image.size, (90, 30))
        self.assertIsNotNone(image.getbbox())

    def test_svg_to_jpg_uses_the_chosen_quality_and_a_white_background(self) -> None:
        self.write_svg(f'<svg {NAMESPACE} width="200" height="200"><circle cx="100" cy="100" r="80" fill="red"/></svg>')
        sizes = {}

        for quality in ("70", "95"):
            output = self.directory / f"{quality}.jpg"
            convert_svg_jpg(self.source, output, options={"image_quality": quality})
            sizes[quality] = output.stat().st_size

            with Image.open(output) as image:
                self.assertGreater(min(image.getpixel((2, 2))), 250)

        self.assertLess(sizes["70"], sizes["95"])


if __name__ == "__main__":
    unittest.main()
