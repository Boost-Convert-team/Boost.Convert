import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
from PIL import Image


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents import ghostscript_runner, pdf_to_pdfa_service
from Blueprints.services.convertions_services.documents.ghostscript_runner import find_ghostscript, run_ghostscript
from Blueprints.services.convertions_services.documents.pdf_to_pdfa_service import convert_pdf_pdfa


TITLE = "Petição – ação nº 1 “São João”"
TEXT = "PROCURAÇÃO: não houve notificação à ré"
XMP_TEMPLATE = (
    "<x:xmpmeta xmlns:x='adobe:ns:meta/'><rdf:RDF xmlns:rdf='http://www.w3.org/1999/02/22-rdf-syntax-ns#'>"
    "<rdf:Description xmlns:pdfaid='http://www.aiim.org/pdfa/ns/id/' pdfaid:part='{part}' pdfaid:conformance='B'/>"
    "</rdf:RDF></x:xmpmeta>"
)


def ghostscript_is_available() -> bool:
    try:
        find_ghostscript()
    except RuntimeError:
        return False

    return True


def write_archived_pdf(
    path: str,
    part: int = 2,
    page_count: int = 1,
    has_output_intent: bool = True,
) -> None:
    with pymupdf.open() as document:
        for _page_number in range(page_count):
            document.new_page().insert_text((72, 72), "Texto")

        document.set_xml_metadata(XMP_TEMPLATE.format(part=part))

        if has_output_intent:
            document.xref_set_key(document.pdf_catalog(), "OutputIntents", "[<</S/GTS_PDFA1>>]")

        document.save(path)


def create_png(mode: str, color: tuple[int, ...]) -> bytes:
    stream = io.BytesIO()
    Image.new(mode, (60, 60), color).save(stream, "PNG")

    return stream.getvalue()


def create_jpeg(mode: str, color: int | tuple[int, ...]) -> bytes:
    stream = io.BytesIO()
    Image.new(mode, (60, 60), color).save(stream, "JPEG", quality=95)

    return stream.getvalue()


class TemporaryFolderTestCase(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.input_path = Path(folder.name, "entrada.pdf")
        self.output_path = Path(folder.name, "saida 100% ação.pdf")

    def write_input(self, document: pymupdf.Document, **save_options) -> None:
        document.save(self.input_path, **save_options)
        document.close()


def create_petition() -> pymupdf.Document:
    document = pymupdf.open()
    document.new_page().insert_text((72, 72), TEXT, fontsize=14)
    document.set_metadata({"title": TITLE, "author": "José"})

    return document


class PdfaVerificationTest(TemporaryFolderTestCase):
    def setUp(self) -> None:
        super().setUp()
        self.write_input(create_petition())
        self.arguments: list[str] = []

    def convert(self, warnings: str = "", options: dict | None = None, **archived_options) -> None:
        def run_fake_ghostscript(arguments: list[str]) -> str:
            self.arguments = arguments
            archived_path = next(argument for argument in arguments if argument.startswith("-sOutputFile="))
            write_archived_pdf(archived_path.removeprefix("-sOutputFile="), **archived_options)

            return warnings

        with patch.object(pdf_to_pdfa_service, "run_ghostscript", run_fake_ghostscript):
            convert_pdf_pdfa.__wrapped__(self.input_path, self.output_path, options=options)

    def assert_rejected(self, expected_message: str, **convert_options) -> None:
        with self.assertRaisesRegex(ValueError, expected_message):
            self.convert(**convert_options)

        self.assertFalse(self.output_path.exists())

    def test_accepts_a_marked_file(self) -> None:
        self.convert()

        self.assertTrue(self.output_path.is_file())
        self.assertIn("-dPDFA=2", self.arguments)

    def test_uses_the_chosen_level(self) -> None:
        self.convert(options={"pdfa_level": "1b"}, part=1)

        self.assertIn("-dPDFA=1", self.arguments)

    def test_unknown_level_uses_the_default(self) -> None:
        self.convert(options={"pdfa_level": "9z"})

        self.assertIn("-dPDFA=2", self.arguments)

    def test_rejects_a_file_reverted_to_normal_pdf(self) -> None:
        self.assert_rejected(
            "não pode ser guardado em PDF/A",
            warnings="A CIDFont uses CID 0, which is not legal for PDF/A, reverting to normal PDF output.",
        )

    def test_rejects_a_file_with_lost_content(self) -> None:
        self.assert_rejected(
            "ficaria de fora",
            warnings="**** Error: Page drawing error occurred.\n Output may be incorrect.",
        )

    def test_rejects_missing_pages(self) -> None:
        self.assert_rejected("ficaria de fora", page_count=2)

    def test_rejects_the_wrong_part(self) -> None:
        self.assert_rejected("não pode ser guardado em PDF/A", part=1)

    def test_rejects_a_file_without_output_intent(self) -> None:
        self.assert_rejected("não pode ser guardado em PDF/A", has_output_intent=False)


class GhostscriptRunnerTest(unittest.TestCase):
    def test_missing_program(self) -> None:
        with patch.dict(os.environ, {"GHOSTSCRIPT_PATH": ""}), patch.object(
            ghostscript_runner.shutil, "which", return_value=None
        ):
            with self.assertRaisesRegex(RuntimeError, "Ghostscript nao encontrado"):
                run_ghostscript([])

    def test_configured_path_comes_first(self) -> None:
        with patch.dict(os.environ, {"GHOSTSCRIPT_PATH": sys.executable}):
            self.assertEqual(Path(find_ghostscript()), Path(sys.executable))

    def test_errors_do_not_show_paths(self) -> None:
        failures = (
            subprocess.CalledProcessError(1, ["/srv/boost/gs"], stderr=b"/srv/boost/uploads/a.pdf"),
            subprocess.TimeoutExpired(["/srv/boost/gs"], 5),
            OSError("/srv/boost/gs"),
        )

        for failure in failures:
            with self.subTest(failure=type(failure).__name__):
                with self.assertRaises(ValueError) as caught:
                    self.run_with(failure)

                self.assertNotIn("/srv", str(caught.exception))

    def test_runs_in_safe_mode_and_stops_before_the_worker(self) -> None:
        with patch.dict(os.environ, {"CONVERSION_TIMEOUT_SECONDS": "300"}):
            runner = self.run_with(None)

        command, timeout_seconds = runner.call_args.args
        self.assertIn("-dSAFER", command)
        self.assertLess(timeout_seconds, 300)

    def run_with(self, failure: Exception | None):
        with patch.object(ghostscript_runner, "find_ghostscript", return_value="gs"), patch.object(
            ghostscript_runner, "run_office_process", side_effect=failure, return_value=b""
        ) as runner:
            run_ghostscript(["-sDEVICE=pdfwrite"])

        return runner


@unittest.skipUnless(ghostscript_is_available(), "Ghostscript nao instalado")
class PdfaConversionTest(TemporaryFolderTestCase):
    def convert(self, document: pymupdf.Document, level: str = "2b", **save_options) -> pymupdf.Document:
        self.write_input(document, **save_options)
        convert_pdf_pdfa(self.input_path, self.output_path, options={"pdfa_level": level})
        archived_document = pymupdf.open(self.output_path)
        self.addCleanup(archived_document.close)

        return archived_document

    def test_embeds_fonts_and_keeps_text_and_title(self) -> None:
        for level, part in (("1b", 1), ("2b", 2)):
            with self.subTest(level=level):
                archived_document = self.convert(create_petition(), level)
                fonts = archived_document.get_page_fonts(0)

                self.assertEqual(archived_document[0].get_text().strip(), TEXT)
                self.assertEqual(archived_document.metadata["title"], TITLE)
                self.assertEqual(archived_document.metadata["author"], "José")
                self.assertIn(f"pdfaid:part='{part}'", archived_document.get_xml_metadata())
                self.assertNotIn("null", archived_document.get_xml_metadata())
                self.assertTrue(fonts and all(extension != "n/a" for _xref, extension, *_details in fonts))

    def test_output_intent_has_a_real_srgb_profile(self) -> None:
        archived_document = self.convert(create_petition())
        profiles = [
            archived_document.xref_stream(xref)
            for xref in range(1, archived_document.xref_length())
            if archived_document.xref_is_stream(xref) and archived_document.xref_get_key(xref, "N")[1] == "3"
        ]

        self.assertIn(pdf_to_pdfa_service.SRGB_PROFILE_PATH.read_bytes(), profiles)

    def test_keeps_size_of_rotated_and_cropped_pages(self) -> None:
        document = create_petition()
        document[0].set_rotation(90)
        cropped_page = document.new_page(width=700, height=900)
        cropped_page.set_cropbox((50, 20, 500, 600))
        cropped_page.insert_text((10, 100), "Recorte")
        expected_sizes = [tuple(page.rect.round()) for page in document]

        archived_document = self.convert(document)

        self.assertEqual([tuple(page.rect.round()) for page in archived_document], expected_sizes)
        self.assertIn("Recorte", archived_document[1].get_text())

    def test_accepts_pages_with_empty_keys(self) -> None:
        document = create_petition()

        for key in ("CropBox", "Rotate", "UserUnit"):
            document.xref_set_key(document[0].xref, key, "null")

        self.write_input(document)
        convert_pdf_pdfa(self.input_path, self.output_path)

        with pymupdf.open(self.output_path) as archived_document:
            self.assertIn(TEXT, archived_document[0].get_text())

    def test_converts_cmyk_content_to_rgb(self) -> None:
        document = create_petition()
        page = document[0]
        page.draw_rect((72, 100, 172, 200), fill=(0, 1, 1, 0), color=(0, 1, 1, 0))
        page.insert_image((200, 100, 300, 200), stream=create_jpeg("CMYK", (0, 255, 255, 0)))
        document.xref_set_key(page.xref, "Group", "<</S/Transparency/CS/DeviceCMYK>>")

        archived_document = self.convert(document)
        definitions = [archived_document.xref_object(xref) for xref in range(1, archived_document.xref_length())]
        pixmap = archived_document[0].get_pixmap()

        self.assertFalse(any("DeviceCMYK" in definition for definition in definitions))
        self.assertGreater(pixmap.pixel(120, 150)[0], 180)
        self.assertLess(pixmap.pixel(120, 150)[1], 80)

    def test_transparent_image_stays_visible(self) -> None:
        for level in ("1b", "2b"):
            with self.subTest(level=level):
                document = create_petition()
                document[0].insert_image((72, 100, 172, 200), stream=create_png("RGBA", (0, 0, 255, 128)))

                red, _green, blue = self.convert(document, level)[0].get_pixmap().pixel(120, 150)

                self.assertAlmostEqual(red, 127, delta=12)
                self.assertGreater(blue, 240)

    def test_form_values_become_page_text(self) -> None:
        document = create_petition()
        widget = pymupdf.Widget()
        widget.field_name = "nome"
        widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
        widget.rect = pymupdf.Rect(72, 150, 300, 170)
        widget.field_value = "João da Conceição"
        document[0].add_widget(widget)

        archived_document = self.convert(document)

        self.assertIn("João da Conceição", archived_document[0].get_text())
        self.assertFalse(archived_document.is_form_pdf)

    def test_keeps_links_and_bookmarks_and_drops_scripts(self) -> None:
        document = create_petition()
        document.new_page()
        page = document[0]
        area = pymupdf.Rect(72, 60, 200, 80)
        page.insert_link({"kind": pymupdf.LINK_URI, "from": area, "uri": "https://example.com/a"})
        page.insert_link({"kind": pymupdf.LINK_GOTO, "from": area + (0, 50, 0, 50), "page": 1})
        page.insert_link({"kind": pymupdf.LINK_LAUNCH, "from": area + (0, 90, 0, 90), "file": "a.exe"})
        document.set_toc([[1, "Início", 1], [1, "Ação", 2]])
        document.xref_set_key(document.pdf_catalog(), "OpenAction", "<</S/JavaScript/JS(app.beep\\(0\\))>>")

        archived_document = self.convert(document)
        links = archived_document[0].get_links()

        self.assertCountEqual([link["kind"] for link in links], [pymupdf.LINK_URI, pymupdf.LINK_GOTO])
        self.assertEqual([title for _level, title, _page in archived_document.get_toc()], ["Início", "Ação"])
        self.assertNotIn("JavaScript", archived_document.xref_object(archived_document.pdf_catalog()))

    def test_drops_attachments(self) -> None:
        document = create_petition()
        document.embfile_add("a.txt", b"conteudo", filename="a.txt")

        self.assertEqual(self.convert(document).embfile_count(), 0)

    def test_scanned_page_keeps_its_image(self) -> None:
        document = pymupdf.open()
        document.new_page().insert_image((0, 0, 595, 842), stream=create_jpeg("L", 90))

        archived_document = self.convert(document)

        self.assertEqual(archived_document[0].get_pixmap().pixel(300, 400), (90, 90, 90))

    def test_accepts_a_file_that_only_blocks_editing(self) -> None:
        archived_document = self.convert(
            create_petition(),
            encryption=pymupdf.PDF_ENCRYPT_AES_256,
            owner_pw="dono",
            user_pw="",
        )

        self.assertEqual(archived_document.metadata["title"], TITLE)
        self.assertFalse(archived_document.metadata["encryption"])


if __name__ == "__main__":
    unittest.main()
