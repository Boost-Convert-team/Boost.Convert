import io
import random
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest.mock import patch

import pymupdf
from docx import Document
from PIL import Image, ImageDraw


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents import pdf_process
from Blueprints.services.convertions_services.documents.files_to_zip_service import convert_files_zip
from Blueprints.services.convertions_services.documents.page_ranges import parse_page_ranges
from Blueprints.services.convertions_services.documents.pdf_compress_service import convert_pdf_compress
from Blueprints.services.convertions_services.documents.pdf_edit_service import convert_pdf_edit
from Blueprints.services.convertions_services.documents.pdf_extract_images_service import convert_pdf_extract_images
from Blueprints.services.convertions_services.documents.pdf_merge_service import convert_pdf_merge
from Blueprints.services.convertions_services.documents.pdf_ocr_docx_service import convert_pdf_ocr_docx
from Blueprints.services.convertions_services.documents.pdf_ocr_service import convert_pdf_ocr
from Blueprints.services.convertions_services.documents.pdf_ocr_txt_service import convert_pdf_ocr_txt
from Blueprints.services.convertions_services.documents.pdf_organize_service import convert_pdf_organize
from Blueprints.services.convertions_services.documents.pdf_protect_service import convert_pdf_protect
from Blueprints.services.convertions_services.documents.pdf_remove_pages_service import convert_pdf_remove_pages
from Blueprints.services.convertions_services.documents.pdf_rotate_service import convert_pdf_rotate
from Blueprints.services.convertions_services.documents.pdf_split_service import convert_pdf_split
from Blueprints.services.convertions_services.documents.pdf_unlock_service import convert_pdf_unlock
from Blueprints.services.convertions_services.documents.pdf_watermark_service import convert_pdf_watermark


PETITION_LINES = (
    "PROCURAÇÃO AD JUDICIA",
    "O autor contratou, em 05/03/2026, os serviços da ré pelo valor",
    "de R$ 1.234,56. Não houve notificação prévia, conforme dispõe o",
    "artigo do Código de Defesa do Consumidor, para a reparação de danos.",
    "Processo 0001234-56.2026.8.19.0066 da Comarca de Volta Redonda.",
)


def tesseract_is_available() -> bool:
    try:
        pymupdf.get_tessdata()
    except RuntimeError:
        return False

    return True


def write_text_pdf(path: Path, page_texts: list[str], toc: list | None = None) -> None:
    with pymupdf.open() as document:
        for text in page_texts:
            document.new_page().insert_text((72, 72), text, fontsize=14)

        document.set_toc(toc or [])
        document.save(path)


def write_form_pdf(path: Path, value: str) -> None:
    with pymupdf.open() as document:
        for page_number in (1, 2):
            page = document.new_page()
            page.insert_text((72, 200), f"Folha {page_number}")
            widget = pymupdf.Widget()
            widget.field_name = f"nome{page_number}"
            widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
            widget.field_value = f"{value} {page_number}"
            widget.rect = pymupdf.Rect(72, 72, 300, 92)
            page.add_widget(widget)

        document.save(path)


def draw_scanned_page(dpi: int = 200, degrees: float = 0) -> Image.Image:
    with pymupdf.open() as document:
        page = document.new_page(width=595, height=842)

        for index, line in enumerate(PETITION_LINES * 4):
            page.insert_text((72, 100 + index * 26), line, fontsize=13)

        pixmap = page.get_pixmap(dpi=dpi)

    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    noisy_image = Image.blend(image, Image.effect_noise(image.size, 40).convert("RGB"), 0.1)

    return noisy_image.rotate(degrees, expand=True, fillcolor="white", resample=Image.Resampling.BICUBIC)


def write_scanned_pdf(path: Path, image: Image.Image, stamp: str = "", dpi: int = 200) -> None:
    buffer = io.BytesIO()
    image.save(buffer, "JPEG", quality=90)

    with pymupdf.open() as document:
        page = document.new_page(width=image.width * 72 / dpi, height=image.height * 72 / dpi)
        page.insert_image(page.rect, stream=buffer.getvalue())

        if stamp:
            page.insert_text((40, page.rect.height - 12), stamp, fontsize=7)

        document.save(path)


def move_form_out_of_the_catalog(path: Path) -> None:
    with pymupdf.open(path) as document:
        catalog = document.pdf_catalog()
        form_xref = document.get_new_xref()
        document.update_object(form_xref, document.xref_get_key(catalog, "AcroForm")[1])
        document.xref_set_key(catalog, "AcroForm", f"{form_xref} 0 R")
        content = document.tobytes()

    path.write_bytes(content)


def tag_first_page(path: Path) -> None:
    with pymupdf.open(path) as document:
        tree_xref = document.get_new_xref()
        document.update_object(
            tree_xref,
            f"<</Type/StructTreeRoot/K<</S/P/Pg {document[0].xref} 0 R/ActualText(Sigiloso)>>>>",
        )
        document.xref_set_key(document.pdf_catalog(), "StructTreeRoot", f"{tree_xref} 0 R")
        content = document.tobytes()

    path.write_bytes(content)


def write_pdf_with_shared_drawing_list(path: Path) -> None:
    with pymupdf.open() as document:
        list_xref = document.get_new_xref()
        document.update_object(list_xref, "<<>>")

        for _page in range(3):
            page = document.new_page()
            page.insert_text((72, 72), "Texto")
            resources_xref = int(document.xref_get_key(page.xref, "Resources")[1].split()[0])
            document.xref_set_key(resources_xref, "XObject", f"{list_xref} 0 R")

        document.save(path)


class PdfTestCase(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.folder = Path(temp_dir.name)
        self.input_path = self.folder / "entrada.pdf"
        self.output_path = self.folder / "saida.pdf"

    def write_merge_inputs(self, *writers) -> Path:
        merge_folder = self.folder / "juntar"
        merge_folder.mkdir()

        for index, write in enumerate(writers, start=1):
            write(merge_folder / f"{index:03d}_input.pdf")

        return merge_folder


class UnreadablePdfTests(PdfTestCase):
    converters = (
        (convert_pdf_compress, {}),
        (convert_pdf_edit, {"edit_text": "x"}),
        (convert_pdf_extract_images, {}),
        (convert_pdf_ocr, {}),
        (convert_pdf_organize, {}),
        (convert_pdf_protect, {"pdf_password": "x"}),
        (convert_pdf_remove_pages, {"pages_to_delete": "1"}),
        (convert_pdf_rotate, {}),
        (convert_pdf_split, {}),
        (convert_pdf_unlock, {"pdf_password": "x"}),
        (convert_pdf_watermark, {"watermark_text": "x"}),
    )

    def assert_every_tool_refuses(self, message: str, skipped=()) -> None:
        for convert, options in self.converters:
            if convert in skipped:
                continue

            with self.subTest(tool=convert.__name__):
                with self.assertRaisesRegex(ValueError, message):
                    convert(self.input_path, self.output_path, options)

    def test_truncated_pdf_is_refused_instead_of_losing_pages(self) -> None:
        with pymupdf.open() as document:
            for _page in range(3):
                document.new_page().insert_text((72, 72), "Texto " * 10)

            for _filler in range(20):
                document.embfile_add(str(random.random()), random.randbytes(2000))

            content = document.tobytes()

        self.input_path.write_bytes(content[: content.index(b"/Contents") + 40])

        self.assert_every_tool_refuses("corrompido ou incompleto")

    def test_garbage_and_empty_files_are_refused(self) -> None:
        for content in (b"", b"%PDF-1.7\nlixo", b"%PDF-1.7\n" + bytes(range(256)) * 20):
            self.input_path.write_bytes(content)
            self.assert_every_tool_refuses("corrompido ou incompleto")

    def test_protected_pdf_points_to_the_unlock_tool(self) -> None:
        write_text_pdf(self.folder / "aberto.pdf", ["Sigiloso"])
        convert_pdf_protect(self.folder / "aberto.pdf", self.input_path, {"pdf_password": "senha"})

        self.assert_every_tool_refuses("Desbloquear PDF", skipped=(convert_pdf_unlock,))


class PdfMergeTests(PdfTestCase):
    def test_keeps_order_bookmarks_and_form_values(self) -> None:
        merge_folder = self.write_merge_inputs(
            lambda path: write_text_pdf(path, ["Petição", "Fatos"], [[1, "Petição", 1], [2, "Fatos", 2]]),
            lambda path: write_form_pdf(path, "Maria"),
            lambda path: write_form_pdf(path, "João"),
            lambda path: write_text_pdf(path, ["Anexo"], [[1, "Anexo", 1]]),
        )

        convert_pdf_merge(merge_folder, self.output_path)

        with pymupdf.open(self.output_path) as document:
            field_values = [widget.field_value for page in document for widget in page.widgets()]
            self.assertEqual([[1, "Petição", 1], [2, "Fatos", 2], [1, "Anexo", 7]], document.get_toc())

        self.assertEqual(["Maria 1", "Maria 2", "João 1", "João 2"], field_values)

    def test_says_which_file_is_broken(self) -> None:
        merge_folder = self.write_merge_inputs(
            lambda path: write_text_pdf(path, ["Bom"]),
            lambda path: path.write_bytes(b"%PDF-1.7\nlixo"),
        )

        with self.assertRaisesRegex(ValueError, "2º arquivo da lista"):
            convert_pdf_merge(merge_folder, self.output_path)


class PdfSplitAndOrganizeTests(PdfTestCase):
    def test_split_keeps_the_bookmarks_of_each_part(self) -> None:
        write_text_pdf(self.input_path, ["Um", "Dois", "Três"], [[1, "Um", 1], [2, "Dois", 2], [1, "Três", 3]])

        convert_pdf_split(self.input_path, self.output_path, {"page_ranges": "2-3"})

        with zipfile.ZipFile(self.output_path) as archive:
            with pymupdf.open("pdf", archive.read("arquivo_parte_01.pdf")) as document:
                self.assertEqual(["Dois", "Três"], [page.get_text().strip() for page in document])
                self.assertEqual([[1, "Dois", 1], [1, "Três", 2]], document.get_toc())

    def test_split_does_not_hide_other_pages_that_share_a_form_field(self) -> None:
        with pymupdf.open() as document:
            widget_xrefs = []

            for page_number in (1, 2, 3):
                page = document.new_page()
                page.insert_text((72, 72), f"Folha {page_number}")
                widget = pymupdf.Widget()
                widget.field_name = f"nome{page_number}"
                widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
                widget.rect = pymupdf.Rect(72, 100, 200, 120)
                widget.field_value = "Ana"
                page.add_widget(widget)
                widget_xrefs.append(next(page.widgets()).xref)

            field_xref = document.get_new_xref()
            kids = " ".join(f"{xref} 0 R" for xref in widget_xrefs)
            document.update_object(field_xref, f"<</FT/Tx/T(nome)/V(Ana)/Kids[{kids}]>>")

            for xref in widget_xrefs:
                document.xref_set_key(xref, "Parent", f"{field_xref} 0 R")
                document.xref_set_key(xref, "T", "null")

            document.save(self.input_path)

        convert_pdf_split(self.input_path, self.output_path, {"page_ranges": "1,2-3"})

        with zipfile.ZipFile(self.output_path) as archive, pymupdf.open("pdf", archive.read("arquivo_parte_01.pdf")) as part:
            page_count = sum(part.xref_get_key(xref, "Type")[1] == "/Page" for xref in range(1, part.xref_length()))

            self.assertEqual(1, page_count)
            self.assertEqual(["Ana"], [widget.field_value for widget in part[0].widgets()])

    def test_split_refuses_endless_repetition(self) -> None:
        write_text_pdf(self.input_path, ["Um", "Dois"])

        with self.assertRaisesRegex(ValueError, "vezes demais"):
            convert_pdf_split(self.input_path, self.output_path, {"page_ranges": ",".join(["1-2"] * 100)})

    def test_organize_follows_a_reversed_range(self) -> None:
        write_text_pdf(self.input_path, ["Um", "Dois", "Três", "Quatro"])

        convert_pdf_organize(self.input_path, self.output_path, {"page_order": "3-1"})

        with pymupdf.open(self.output_path) as document:
            self.assertEqual(["Três", "Dois", "Um", "Quatro"], [page.get_text().strip() for page in document])

    def test_organize_asks_for_the_order_when_the_list_has_no_number(self) -> None:
        write_text_pdf(self.input_path, ["Um", "Dois"])

        for page_order in (" , ", "todas"):
            with self.subTest(page_order=page_order), self.assertRaisesRegex(ValueError, "Digite a nova ordem"):
                convert_pdf_organize(self.input_path, self.output_path, {"page_order": page_order})

    def test_remove_pages_keeps_the_form_and_drops_deleted_fields(self) -> None:
        write_form_pdf(self.input_path, "Segredo")

        convert_pdf_remove_pages(self.input_path, self.output_path, {"pages_to_delete": "1"})

        with pymupdf.open(self.output_path) as document:
            self.assertEqual(1, document.is_form_pdf)
            self.assertEqual(["Segredo 2"], [widget.field_value for widget in document[0].widgets()])
            objects = " ".join(document.xref_object(xref) for xref in range(1, document.xref_length()))

        self.assertNotIn("nome1", objects)

    def test_remove_pages_and_organize_keep_a_form_stored_outside_the_catalog(self) -> None:
        write_form_pdf(self.input_path, "Segredo")
        move_form_out_of_the_catalog(self.input_path)

        for convert, options in (
            (convert_pdf_remove_pages, {"pages_to_delete": "1"}),
            (convert_pdf_organize, {"page_order": "2,1"}),
        ):
            with self.subTest(tool=convert.__name__):
                convert(self.input_path, self.output_path, options)

                with pymupdf.open(self.output_path) as document:
                    self.assertTrue(document.is_form_pdf)
                    self.assertEqual("Segredo 2", next(document[0].widgets()).field_value)

    def test_remove_pages_leaves_nothing_of_the_removed_page_in_a_tagged_pdf(self) -> None:
        write_text_pdf(self.input_path, ["Sigiloso", "Publico"])
        tag_first_page(self.input_path)

        convert_pdf_remove_pages(self.input_path, self.output_path, {"pages_to_delete": "1"})

        with pymupdf.open(self.output_path) as document:
            contents = [document.xref_object(xref) for xref in range(1, document.xref_length())]
            streams = [
                (document.xref_stream(xref) or b"").decode("latin-1")
                for xref in range(1, document.xref_length())
                if document.xref_is_stream(xref)
            ]

        leaked = " ".join(contents + streams)
        self.assertNotIn("Sigiloso", leaked)
        self.assertNotIn(b"Sigiloso".hex(), leaked.lower())

    def test_watermark_accepts_drawings_listed_in_another_object(self) -> None:
        write_pdf_with_shared_drawing_list(self.input_path)

        convert_pdf_watermark(self.input_path, self.output_path, {"watermark_text": "COPIA"})

        with pymupdf.open(self.output_path) as document:
            self.assertTrue(all("COPIA" in page.get_text() for page in document))

    def test_ranges_accept_long_dash_and_semicolon(self) -> None:
        self.assertEqual([[0, 1, 2], [4]], parse_page_ranges(" 1 – 3 ; 5 ", 5))

    def test_rotate_adds_to_the_existing_rotation(self) -> None:
        with pymupdf.open() as document:
            document.new_page().set_rotation(270)
            document.new_page()
            document.save(self.input_path)

        convert_pdf_rotate(self.input_path, self.output_path, {"rotation_angle": "90", "page_ranges": "1"})

        with pymupdf.open(self.output_path) as document:
            self.assertEqual([0, 0], [page.rotation for page in document])


class PdfPasswordTests(PdfTestCase):
    def test_protects_with_aes_256_and_unlocks_an_accented_password(self) -> None:
        write_text_pdf(self.input_path, ["Procuração"])
        convert_pdf_protect(self.input_path, self.output_path, {"pdf_password": "ação§€"})

        with pymupdf.open(self.output_path) as document:
            self.assertTrue(document.needs_pass)
            self.assertTrue(document.authenticate("ação§€"))
            self.assertIn("256-bit AES", document.metadata["encryption"])

        unlocked_path = self.folder / "aberto.pdf"
        convert_pdf_unlock(self.output_path, unlocked_path, {"pdf_password": "ação§€"})

        with pymupdf.open(unlocked_path) as document:
            self.assertEqual("Procuração", document[0].get_text().strip())

        with self.assertRaisesRegex(ValueError, "Senha do PDF invalida."):
            convert_pdf_unlock(self.output_path, unlocked_path, {"pdf_password": "errada"})

    def test_refuses_a_password_longer_than_the_pdf_limit(self) -> None:
        write_text_pdf(self.input_path, ["x"])

        with self.assertRaisesRegex(ValueError, "até 127"):
            convert_pdf_protect(self.input_path, self.output_path, {"pdf_password": "a" * 128})


class PdfCompressTests(PdfTestCase):
    def compress(self, level: str) -> int:
        convert_pdf_compress(self.input_path, self.output_path, {"compression_level": level})

        return self.output_path.stat().st_size

    def test_scanned_pdf_shrinks_according_to_the_level(self) -> None:
        write_scanned_pdf(self.input_path, draw_scanned_page(dpi=300), stamp="Assinado por João", dpi=300)
        original_size = self.input_path.stat().st_size

        light, balanced, strong = (self.compress(level) for level in ("light", "balanced", "strong"))

        self.assertLess(light, original_size * 0.7)
        self.assertLess(balanced, original_size * 0.3)
        self.assertLess(strong, balanced)

        with pymupdf.open(self.output_path) as document:
            self.assertIn("Assinado por João", document[0].get_text())
            self.assertAlmostEqual(595, document[0].rect.width, delta=1)

    def test_never_returns_a_bigger_file(self) -> None:
        write_text_pdf(self.input_path, ["Pequeno"])
        self.compress("strong")
        self.input_path.write_bytes(self.output_path.read_bytes())

        self.assertLessEqual(self.compress("light"), self.input_path.stat().st_size)

    def test_black_and_white_scan_and_transparency_stay_the_same(self) -> None:
        black_and_white = draw_scanned_page().convert("L").point(lambda value: 255 if value > 150 else 0).convert("1")
        badge = Image.new("RGBA", (600, 600), (200, 30, 30, 0))
        ImageDraw.Draw(badge).ellipse((50, 50, 550, 550), fill=(200, 30, 30, 255))

        with pymupdf.open() as document:
            for image in (black_and_white, badge):
                buffer = io.BytesIO()
                image.save(buffer, "PNG")
                page = document.new_page()
                page.draw_rect(page.rect, fill=(1, 0.9, 0.5))
                page.insert_image(pymupdf.Rect(50, 50, 500, 700), stream=buffer.getvalue())

            document.save(self.input_path)

        self.compress("strong")

        with pymupdf.open(self.input_path) as original, pymupdf.open(self.output_path) as compressed:
            self.assertEqual(original[0].get_pixmap().samples, compressed[0].get_pixmap().samples)
            self.assertEqual(original[1].get_pixmap().pixel(60, 60), compressed[1].get_pixmap().pixel(60, 60))


class PdfOverlayTests(PdfTestCase):
    def write_odd_pages(self) -> None:
        with pymupdf.open() as document:
            for rotation in (0, 90, 180, 270):
                page = document.new_page(width=595, height=842)
                page.insert_text((200, 400), "Texto")
                document.xref_set_key(page.xref, "MediaBox", "[-20 -30 575 812]")
                document.xref_set_key(page.xref, "CropBox", "[50 100 500 700]")
                document.xref_set_key(page.xref, "Rotate", str(rotation))

            document.save(self.input_path)

    def test_watermark_is_centered_on_cropped_and_rotated_pages(self) -> None:
        self.write_odd_pages()
        text = "CÓPIA – “Nº 1” €"

        convert_pdf_watermark(self.input_path, self.output_path, {"watermark_text": text, "watermark_position": "center"})

        with pymupdf.open(self.output_path) as document:
            for page in document:
                with self.subTest(rotation=page.rotation):
                    rects = page.search_for(text)
                    self.assertEqual(1, len(rects))
                    visible_rect = rects[0] * page.rotation_matrix
                    self.assertAlmostEqual(page.rect.width / 2, (visible_rect.x0 + visible_rect.x1) / 2, delta=2)
                    self.assertAlmostEqual(page.rect.height / 2, (visible_rect.y0 + visible_rect.y1) / 2, delta=8)

    def test_edit_uses_what_the_reader_sees_and_wraps_long_text(self) -> None:
        self.write_odd_pages()
        text = "Protocolo nº 1 – “recebido” " * 6

        for page_number in (1, 2, 3, 4):
            convert_pdf_edit(
                self.input_path,
                self.output_path,
                {"edit_text": text, "edit_page": str(page_number), "x_position": "30", "y_position": "40"},
            )

            with self.subTest(page=page_number), pymupdf.open(self.output_path) as document:
                page = document[page_number - 1]
                rects = [rect * page.rotation_matrix for rect in page.search_for("Protocolo")]
                self.assertEqual(6, len(rects))
                self.assertAlmostEqual(30, rects[0].x0, delta=2)
                self.assertTrue(all(page.rect.contains(rect) for rect in rects))

    def test_refuses_text_that_would_be_lost(self) -> None:
        write_text_pdf(self.input_path, ["x"])

        with self.assertRaisesRegex(ValueError, "fora da página"):
            convert_pdf_edit(self.input_path, self.output_path, {"edit_text": "x", "x_position": "900"})

        with self.assertRaisesRegex(ValueError, "não podem ser escritos"):
            convert_pdf_edit(self.input_path, self.output_path, {"edit_text": "中文"})

        with self.assertRaisesRegex(ValueError, "até 100 caracteres"):
            convert_pdf_watermark(self.input_path, self.output_path, {"watermark_text": "a" * 101})


class ExtractImagesTests(PdfTestCase):
    def test_keeps_transparency_and_skips_repeated_images(self) -> None:
        image = Image.new("RGBA", (300, 200), (10, 120, 200, 0))
        ImageDraw.Draw(image).rectangle((50, 50, 250, 150), fill=(10, 120, 200, 255))
        buffer = io.BytesIO()
        image.save(buffer, "PNG")

        with pymupdf.open() as document:
            for _page in range(2):
                document.new_page().insert_image(pymupdf.Rect(50, 50, 350, 250), stream=buffer.getvalue())

            document.save(self.input_path)

        convert_pdf_extract_images(self.input_path, self.output_path)

        with zipfile.ZipFile(self.output_path) as archive:
            self.assertEqual(["arquivo_pagina_01_imagem_01.png"], archive.namelist())
            extracted = Image.open(io.BytesIO(archive.read("arquivo_pagina_01_imagem_01.png")))

        self.assertEqual((0, 255), extracted.getchannel("A").getextrema())


class FilesToZipTests(PdfTestCase):
    def test_repeated_accented_and_unsafe_names(self) -> None:
        upload_folder = self.folder / "envio"
        upload_folder.mkdir()
        names = {
            "001_input.txt": "Petição Inicial.txt",
            "002_input.txt": "..\\..\\petição inicial.txt",
            "003_input.jpg": "/etc/foto.jpg",
        }

        for name in names:
            (upload_folder / name).write_bytes(b"conteudo " * 500)

        convert_files_zip(upload_folder, self.output_path, {"archive_filenames": names})

        with zipfile.ZipFile(self.output_path) as archive:
            self.assertEqual(["Petição Inicial.txt", "petição inicial (2).txt", "foto.jpg"], archive.namelist())
            compression = [info.compress_type for info in archive.infolist()]

        self.assertEqual([zipfile.ZIP_DEFLATED, zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED], compression)


class PdfProcessTests(PdfTestCase):
    def test_isolated_conversion_does_not_open_a_second_process(self) -> None:
        source = self.folder / "entrada.pdf"
        write_text_pdf(source, ["Petição"])

        with (
            patch.object(pdf_process, "is_already_isolated", return_value=True),
            patch.object(pdf_process.subprocess, "run") as open_process,
        ):
            pdf_process.run_worker(
                convert_pdf_rotate.__wrapped__,
                source,
                self.folder / "saida.pdf",
                {"rotation_angle": "90"},
                30,
            )

        open_process.assert_not_called()
        self.assertTrue((self.folder / "saida.pdf").exists())

    def test_worker_converts_and_returns_the_error_message(self) -> None:
        write_text_pdf(self.input_path, ["Um", "Dois"])

        with self.assertRaisesRegex(ValueError, "Página fora do intervalo permitido: 9"):
            self.run_in_worker(convert_pdf_rotate, {"page_ranges": "9"})

        self.run_in_worker(convert_pdf_rotate, {"page_ranges": "2"})

        with pymupdf.open(self.output_path) as document:
            self.assertEqual([0, 90], [page.rotation for page in document])

    def test_library_errors_never_reach_the_user(self) -> None:
        def break_library(_input_path, _output_path, options=None) -> None:
            pymupdf.open("pdf", b"lixo")

        with self.assertRaisesRegex(ValueError, "Não foi possível processar este PDF"):
            pdf_process.convert_with_clear_errors(break_library, self.input_path, self.output_path, None)

    def run_in_worker(self, convert, options: dict) -> None:
        pdf_process.run_worker(convert, self.input_path, self.output_path, options, timeout_seconds=60)


@unittest.skipUnless(tesseract_is_available(), "Tesseract (tessdata) nao instalado")
class PdfOcrTests(PdfTestCase):
    def test_tilted_sideways_and_upside_down_scans_become_searchable(self) -> None:
        for degrees in (2.5, 90, 180, 270):
            with self.subTest(degrees=degrees):
                write_scanned_pdf(self.input_path, draw_scanned_page(degrees=degrees))

                convert_pdf_ocr(self.input_path, self.output_path)

                with pymupdf.open(self.output_path) as document:
                    self.assertGreaterEqual(len(document[0].search_for("notificação prévia")), 3)

                self.assertLess(self.output_path.stat().st_size, self.input_path.stat().st_size + 60_000)

    def test_scan_with_a_court_stamp_is_recognized_only_once(self) -> None:
        stamp = "Num. 123456789 - Assinado eletronicamente por JOSE DA SILVA"
        write_scanned_pdf(self.input_path, draw_scanned_page(), stamp=stamp)

        convert_pdf_ocr(self.input_path, self.output_path)
        second_path = self.folder / "segunda.pdf"
        convert_pdf_ocr(self.output_path, second_path)

        with pymupdf.open(self.output_path) as first, pymupdf.open(second_path) as second:
            text = first[0].get_text()
            self.assertEqual(text, second[0].get_text())

        self.assertIn("notificação prévia", text)
        self.assertEqual(1, text.count("Assinado eletronicamente"))

    def test_docx_joins_the_lines_of_a_paragraph(self) -> None:
        write_scanned_pdf(self.input_path, draw_scanned_page())

        convert_pdf_ocr_docx(self.input_path, self.output_path)

        paragraphs = [paragraph.text for paragraph in Document(self.output_path).paragraphs]
        self.assertTrue(any("pelo valor de R$ 1.234,56" in paragraph for paragraph in paragraphs))

    def test_blank_scan_has_a_clear_error(self) -> None:
        write_scanned_pdf(self.input_path, Image.new("RGB", (800, 1100), "white"))

        with self.assertRaisesRegex(ValueError, "Não encontrei texto"):
            convert_pdf_ocr_txt(self.input_path, self.output_path)


if __name__ == "__main__":
    unittest.main()
