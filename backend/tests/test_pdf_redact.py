import io
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf
from PIL import Image


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents import pdf_objects, pdf_redact_service
from Blueprints.services.convertions_services.documents.pdf_process import BYTES_PER_MB
from Blueprints.services.convertions_services.documents.pdf_redact_service import convert_pdf_redact
from Blueprints.services.convertions_services.documents.pdf_redact_terms import PATTERNS_BY_OPTION, SensitiveData
from Blueprints.services.convertions_services.documents.pdf_redact_text import Letter, SensitiveRun, TextLine


NAME = "Maria da Silva"
VALID_CPF = "123.456.789-09"
VALID_CNPJ = "11.222.333/0001-81"
ONLY_NAME = {"redact_terms": NAME, "redact_patterns": "none"}


def find_data(text: str, patterns: str = "none", *terms: str) -> list[str]:
    data = SensitiveData(list(terms), PATTERNS_BY_OPTION[patterns])

    return sorted({text[start:end] for start, end in data.find_spans(text)})


def read_everything(path: Path) -> bytes:
    with pymupdf.open(path) as document:
        parts = [path.read_bytes(), document.xref_object(-1).encode()]

        for xref in range(1, document.xref_length()):
            parts.append(document.xref_object(xref).encode())
            parts.append((document.xref_stream(xref) or b"") if document.xref_is_stream(xref) else b"")

    return b"\n".join(parts).lower()


def list_encodings(secret: str) -> list[bytes]:
    return [
        encoded.lower()
        for plain in (secret.encode("latin-1"), secret.encode("utf-8"), secret.encode("utf-16-be"))
        for encoded in (plain, plain.hex().encode())
    ]


def add_layer_text(document: pymupdf.Document, page: pymupdf.Page, text: str) -> None:
    hidden_layer = document.add_ocg(f"Rascunho {NAME}", on=False)
    page.insert_text((72, 300), text, oc=hidden_layer)


class RedactTestCase(unittest.TestCase):
    def setUp(self) -> None:
        temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(temp_dir.cleanup)
        self.folder = Path(temp_dir.name)
        self.input_path = self.folder / "entrada.pdf"
        self.output_path = self.folder / "saida.pdf"

    def write_lines(self, *lines: str) -> None:
        with pymupdf.open() as document:
            page = document.new_page()

            for index, line in enumerate(lines):
                page.insert_text((72, 72 + index * 14), line, fontsize=11)

            document.save(self.input_path)

    def redact(self, **options: str) -> str:
        convert_pdf_redact(self.input_path, self.output_path, options)

        with pymupdf.open(self.output_path) as document:
            return "\n".join(page.get_text() for page in document)

    def assert_no_leak(self, *secrets: str) -> None:
        everything = read_everything(self.output_path)

        for secret in secrets:
            for encoded in list_encodings(secret):
                self.assertNotIn(encoded, everything, secret)

    def assert_refused(self, message: str, **options: str) -> None:
        with self.assertRaisesRegex(ValueError, message):
            convert_pdf_redact(self.input_path, self.output_path, options)

        self.assertFalse(self.output_path.exists())


class TermSearchTests(unittest.TestCase):
    def test_ignores_case_accents_spaces_and_line_breaks(self) -> None:
        texts = ("MARIA DA SÍLVA", "maria   da\nsilva", "Ma-\nria da Silva", "MariadaSilva", "M A R I A D A S I L V A")

        for text in texts:
            with self.subTest(text):
                self.assertEqual(find_data(f"a ré {text}, casada", "none", NAME), [text])

    def test_finds_accented_term_in_plain_text(self) -> None:
        self.assertEqual(find_data("JOSE CONCEICAO", "none", "José Conceição"), ["JOSE CONCEICAO"])

    def test_finds_names_written_another_way(self) -> None:
        names = {
            "Joana D'Arc": ("Joana D’Arc", "JOANA D´ARC", "Joana D Arc"),
            "Joana D’Arc": ("Joana D'Arc",),
            "Ana Maria Souza": ("Ana-Maria Souza", "Ana–Maria\nSouza"),
            "Ana-Maria Souza": ("Ana Maria Souza",),
            "Dr. João": ("Dr João",),
            "José Conceição": ("Jose\u0301 Conceic¸a˜o", "Jos\ufffd Concei\ufffd\ufffdo"),
            "ABC1D23": ("ABC-1D23",),
            "Rua das Flores, 10": ("Rua das Flores 10",),
        }

        for name, texts in names.items():
            for text in texts:
                with self.subTest(f"{name}: {text}"):
                    self.assertEqual(find_data(f"a ré {text}, casada", "none", name), [text])

    def test_ignores_words_that_cannot_be_read(self) -> None:
        self.assertEqual(find_data("lista \ufffd\ufffd\ufffd item", "none", "Ana"), [])

    def test_keeps_neighbor_words(self) -> None:
        self.assertEqual(find_data("Mariana da Silva e Maria da Silvana", "none", NAME), [])
        self.assertEqual(find_data("vendeu a na rua", "none", "Ana"), [])
        self.assertEqual(find_data("Rua das Flores, 100", "none", "Rua das Flores, 10"), [])

    def test_finds_numbers_with_other_punctuation(self) -> None:
        self.assertEqual(find_data("RG 123456789.", "none", "12.345.678-9"), ["123456789"])
        self.assertEqual(find_data("RG 12.345.678-9.", "none", "123456789"), ["12.345.678-9"])
        self.assertEqual(find_data("MG 12345678 SSP", "none", "MG-12.345.678"), ["MG 12345678"])


class PatternSearchTests(unittest.TestCase):
    def test_finds_cpf_with_any_punctuation(self) -> None:
        for cpf in (VALID_CPF, "123.456.789-10", "12345678909", "123 456 789 09", "123.456.\n789-09", "123456789–09"):
            with self.subTest(cpf):
                self.assertEqual(find_data(f"CPF {cpf}, fim", "cpf_cnpj"), [cpf])

        for cpf in (
            "123,456,789-09",
            "123-456-789-09",
            "123·456·789-09",
            "123.456.789_09",
            "123.456.78\n9-09",
            "0123.456.789-09",
            "123.456.789\u00ad09",
        ):
            with self.subTest(cpf):
                self.assertEqual(find_data(f"CPF {cpf}, fim", "cpf_cnpj")[0], cpf)

        self.assertEqual(find_data("1 2 3 4 5 6 7 8 9 0 9", "cpf_cnpj"), ["1 2 3 4 5 6 7 8 9 0 9"])

    def test_finds_old_and_new_cnpj(self) -> None:
        for cnpj in (VALID_CNPJ, "11222333000181", "12.ABC.345/01DE-35", "12ABC34501DE35"):
            with self.subTest(cnpj):
                self.assertEqual(find_data(f"CNPJ {cnpj}.", "cpf_cnpj"), [cnpj])

        for cnpj in ("11.222.333.0001-81", "11.222.333-0001-81", "11.222.333/0001\u00ad81", "011.222.333/0001-81"):
            with self.subTest(cnpj):
                self.assertEqual(max(find_data(f"CNPJ {cnpj}.", "cpf_cnpj"), key=len), cnpj)

    def test_keeps_other_numbers(self) -> None:
        text = (
            "12345678901 11111111111 0001234-56.2026.8.19.0066 R$ 1.234.567,89 "
            "34191.79001 01043.510047 91020.150008 5 84410026000 12/03/2026"
        )

        self.assertEqual(find_data(text, "cpf_cnpj"), [])

    def test_finds_contacts_only_when_asked(self) -> None:
        contacts = ("maria.silva@gmail.com.br", "(24) 99999-8888", "+55 24 3333-4444", "24999998888", "27520-000")

        for contact in contacts:
            with self.subTest(contact):
                self.assertEqual(max(find_data(f"contato {contact}, fim", "all"), key=len), contact)
                self.assertEqual(find_data(f"contato {contact}, fim", "cpf_cnpj"), [])

    def test_finds_contacts_written_another_way(self) -> None:
        contacts = (
            "(24) 3333-4444/3333-5555",
            "(24) 3333-4444/5555",
            "(0xx24) 3333-4444",
            "24/99999-8888",
            "(24) 9-9999-8888",
            "(24) 999-998-888",
            "(24) 99999\u00ad8888",
            "telefone: 3333 4444",
            "cel. 99999.8888",
            "CEP: 27.520.000",
            "maria.silva@escri\ntorio.adv.br",
            "maria.silva@gmail\n.com",
            "maria @ gmail . com",
            "o'neil@gmail.com",
        )

        for contact in contacts:
            with self.subTest(contact):
                data = find_data(f"em {contact}, fim", "all")
                left = contact

                for found in sorted(data, key=len, reverse=True):
                    left = left.replace(found, "")

                self.assertRegex(left, r"\A(?:telefone: |cel\. |CEP: |/)?\Z")

    def test_keeps_sentence_after_an_address(self) -> None:
        self.assertEqual(find_data("escreva a ana@gmail.com. Com isso", "all"), ["ana@gmail.com"])

    def test_keeps_page_ranges(self) -> None:
        self.assertEqual(find_data("fls. 2345-2350, págs. 3001-3010 e R$ 45.000 - 100", "all"), [])

    def test_keeps_years_and_case_numbers_with_all_patterns(self) -> None:
        text = "biênio 2019-2020, processo 0001234-56.2026.8.19.0066, R$ 1.234.567,89, art. 5º, em 12/03/2026"

        self.assertEqual(find_data(text, "all"), [])


class RedactOptionTests(RedactTestCase):
    def test_asks_for_something_to_redact(self) -> None:
        self.write_lines(NAME)
        self.assert_refused("Digite o que deve ser tarjado", redact_terms="  ; ", redact_patterns="none")

    def test_refuses_bad_terms(self) -> None:
        self.write_lines(NAME)
        self.assert_refused("curto demais", redact_terms="Maria; a")
        self.assert_refused("curto demais", redact_terms="--")
        self.assert_refused("até 500 caracteres", redact_terms="a" * 501)

    def test_refuses_when_nothing_is_found(self) -> None:
        self.write_lines("Contrato de aluguel")
        self.assert_refused("Nenhum CPF")

    def test_refuses_when_one_term_is_missing(self) -> None:
        self.write_lines(f"{NAME}, CPF {VALID_CPF}")
        self.assert_refused("João Souza", redact_terms=f"{NAME}; João Souza")

    def test_refuses_when_the_check_finds_a_leftover(self) -> None:
        self.write_lines(NAME)

        with patch.object(pdf_redact_service, "redact_page", return_value=[]):
            self.assert_refused("não foi entregue", redact_terms=NAME)


class RedactContentTests(RedactTestCase):
    def test_erases_text_and_keeps_neighbors(self) -> None:
        self.write_lines(
            "A autora, MARIA  DA SÍLVA, mora na (Rua das Flores, 10).",
            f"CPF {VALID_CPF}; CNPJ {VALID_CNPJ}. Assinou Maria",
            "da Silva. Já Mariana da Silva não assinou jpqg.",
        )

        text = self.redact(redact_terms="maria da silva; Rua das Flores, 10")

        self.assertEqual(
            re.sub(r"\s+", " ", text).strip(),
            "A autora, , mora na ( ). CPF ; CNPJ . Assinou . Já Mariana da Silva não assinou jpqg.",
        )
        self.assert_no_leak(VALID_CPF, VALID_CNPJ, "Rua das Flores")

    def test_keeps_an_image_named_like_the_expansion_key(self) -> None:
        picture = io.BytesIO()
        Image.new("RGB", (40, 40), "red").save(picture, "PNG")

        with pymupdf.open() as document:
            document.new_page().insert_text((72, 72), NAME)
            page = document.new_page()
            page.insert_text((72, 72), "Outra folha")
            page.insert_image((72, 300, 172, 400), stream=picture.getvalue())
            image_name = page.get_images()[0][7]
            resources_xref = int(document.xref_get_key(page.xref, "Resources")[1].split()[0])
            document.update_object(resources_xref, document.xref_object(resources_xref).replace(image_name, "E"))

            for xref in page.get_contents():
                document.update_stream(xref, document.xref_stream(xref).replace(image_name.encode(), b"E"))

            document.save(self.input_path)

        self.redact(**ONLY_NAME)

        with pymupdf.open(self.output_path) as document:
            self.assertEqual((255, 0, 0), document[1].get_pixmap().pixel(120, 350))

    def test_draws_a_black_bar_over_the_data(self) -> None:
        self.write_lines(NAME)
        self.redact(**ONLY_NAME)

        with pymupdf.open(self.output_path) as document:
            self.assertEqual(document[0].get_pixmap().pixel(100, 69), (0, 0, 0))
            self.assertEqual(document[0].get_pixmap().pixel(200, 69), (255, 255, 255))

    def test_finds_name_broken_inside_a_table_cell(self) -> None:
        with pymupdf.open() as document:
            page = document.new_page()
            page.insert_text((72, 72), "Maria da")
            page.insert_text((300, 72), "Autora")
            page.insert_text((72, 86), "Silva")
            page.insert_text((300, 86), "Casada")
            document.save(self.input_path)

        self.assertEqual(self.redact(**ONLY_NAME).split(), ["Autora", "Casada"])

    def test_finds_name_split_between_pages(self) -> None:
        with pymupdf.open() as document:
            first_page = document.new_page()
            first_page.insert_text((72, 60), f"Autora {NAME}")
            first_page.insert_text((72, 770), "casada com Maria da")
            first_page.insert_text((300, 820), "Folha 1")
            second_page = document.new_page()
            second_page.insert_text((72, 30), "Escritório")
            second_page.insert_text((72, 72), "Silva, residente")
            document.save(self.input_path)

        words = self.redact(**ONLY_NAME).replace("\xa0", " ").split()
        self.assertEqual(words, ["Autora", "casada", "com", "Folha", "1", "Escritório", ",", "residente"])

    def test_finds_name_whose_words_were_saved_out_of_order(self) -> None:
        with pymupdf.open() as document:
            page = document.new_page()
            page.insert_text((72, 60), f"Autora {NAME}")

            for left, word in ((160, "assinou"), (125, "Silva"), (109, "da"), (72, "Maria")):
                page.insert_text((left, 100), word)

            document.save(self.input_path)

        self.assertEqual(self.redact(**ONLY_NAME).split(), ["Autora", "assinou"])

    def test_tries_the_baseline_when_letters_stay_after_the_first_attempt(self) -> None:
        self.write_lines(f"Nome {NAME}")

        with patch.object(SensitiveRun, "get_marks", return_value=[pymupdf.Rect(0, 0, 1, 1)]):
            self.assertEqual(self.redact(**ONLY_NAME).split(), ["Nome"])

    def test_keeps_the_line_below_in_tight_text(self) -> None:
        with pymupdf.open() as document:
            page = document.new_page()

            for index, line in enumerate(("Autora", NAME, "casada")):
                page.insert_text((72, 72 + index * 12), line, fontsize=16)

            document.save(self.input_path)

        self.assertEqual(self.redact(**ONLY_NAME).split(), ["Autora", "casada"])

    def test_rotated_and_cropped_pages_keep_their_shape(self) -> None:
        with pymupdf.open() as document:
            for rotation in (0, 90, 180, 270):
                page = document.new_page(width=500, height=700)
                page.insert_text((150, 200), f"Ré {NAME} fim")
                page.insert_text((20, 20), f"fora {NAME} margem")
                page.insert_text((-150, 300), f"longe {NAME}")
                page.set_cropbox(pymupdf.Rect(100, 100, 450, 600))
                page.set_rotation(rotation)

            document.save(self.input_path)

        self.assertEqual(self.redact(**ONLY_NAME).split(), ["Ré", "fim"] * 4)
        self.assert_no_leak(NAME)

        with pymupdf.open(self.output_path) as document:
            self.assertEqual([page.rotation for page in document], [0, 90, 180, 270])

            for page in document:
                self.assertEqual(page.cropbox, pymupdf.Rect(100, 100, 450, 600))
                bar = pymupdf.Rect(page.get_drawings()[0]["rect"])
                self.assertTrue(pymupdf.Rect(60, 85, 170, 110).contains(bar), bar)

    def test_erases_text_drawn_in_shared_objects(self) -> None:
        with pymupdf.open() as stamp, pymupdf.open() as document:
            stamp.new_page().insert_text((72, 72), f"Carimbo {NAME}")
            document.new_page()
            document.new_page().insert_text((72, 200), "folha dois")
            first_page, second_page = document[0], document[1]
            first_page.show_pdf_page(first_page.rect, stamp, 0)
            form_xref, form_name = first_page.get_xobjects()[0][:2]
            document.xref_set_key(second_page.xref, "Resources", f"<</XObject<</{form_name} {form_xref} 0 R>>>>")
            document.save(self.input_path)

        self.assertIn("Carimbo", self.redact(**ONLY_NAME))
        self.assert_no_leak(NAME)

    def test_erases_hidden_layer_and_invisible_text(self) -> None:
        with pymupdf.open() as document:
            page = document.new_page()
            page.insert_text((72, 72), "Contrato")
            page.insert_text((72, 100), f"invisivel {NAME}", render_mode=3)
            page.insert_text((72, 130), f"branco {NAME}", color=(1, 1, 1))
            add_layer_text(document, page, f"camada {NAME}")
            document.save(self.input_path)

        self.assertNotIn("camada", self.redact(**ONLY_NAME))
        self.assert_no_leak(NAME)

        with pymupdf.open(self.output_path) as document:
            self.assertEqual([layer["on"] for layer in document.get_ocgs().values()], [False])

    def test_does_not_deliver_when_data_is_out_of_reach(self) -> None:
        with pymupdf.open() as document:
            page = document.new_page()
            page.insert_text((72, 72), f"Nome {NAME}")
            pattern_xref = document.get_new_xref()
            document.update_object(
                pattern_xref,
                "<</Type/Pattern/PatternType 1/PaintType 1/TilingType 1/BBox[0 0 200 50]/XStep 200/YStep 50"
                "/Resources<</Font<</F1<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>>>>>>>",
            )
            document.update_stream(pattern_xref, f"BT /F1 12 Tf 5 10 Td ({NAME}) Tj ET".encode())
            resources_xref = int(document.xref_get_key(page.xref, "Resources")[1].split()[0])
            document.xref_set_key(resources_xref, "Pattern", f"<</P1 {pattern_xref} 0 R>>")
            contents_xref = page.get_contents()[-1]
            drawing = b"\nq /Pattern cs /P1 scn 72 300 200 50 re f Q\n"
            document.update_stream(contents_xref, document.xref_stream(contents_xref) + drawing)
            document.save(self.input_path)

        self.assert_refused("não foi entregue", **ONLY_NAME)

    def test_accepts_pdf_with_owner_password(self) -> None:
        with pymupdf.open() as document:
            document.new_page().insert_text((72, 72), f"Nome {NAME}")
            document.save(self.input_path, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="dono", user_pw="")

        self.assertEqual(self.redact(**ONLY_NAME).split(), ["Nome"])
        self.assert_no_leak(NAME)

    def test_erases_replacement_text_of_accessibility_tags(self) -> None:
        with pymupdf.open() as document:
            page = document.new_page()
            page.insert_text((72, 72), f"Nome {NAME}")
            xref = page.get_contents()[0]
            tag = f"/Span <</ActualText ({NAME}) /MCID 0>> BDC\nBT".encode()
            document.update_stream(xref, document.xref_stream(xref).replace(b"BT", tag).replace(b"ET", b"ET\nEMC"))
            document.save(self.input_path)

        self.assertEqual(self.redact(**ONLY_NAME).split(), ["Nome"])
        self.assert_no_leak(NAME)


    def test_ignores_replacement_text_and_reads_what_is_shown(self) -> None:
        with pymupdf.open() as document:
            page = document.new_page()
            page.insert_text((72, 72), f"Nome {NAME}")
            page.insert_text((72, 100), NAME)
            resources_xref = int(document.xref_get_key(page.xref, "Resources")[1].split()[0])
            document.xref_set_key(resources_xref, "Properties", "<</MC0<</ActualText(outra coisa)/E(Maria)>>>>")
            xref = page.get_contents()[0]
            document.update_stream(xref, b"/Span /MC0 BDC\n" + document.xref_stream(xref) + b"\nEMC")
            document.save(self.input_path)

        self.assertEqual(self.redact(**ONLY_NAME).split(), ["Nome"])
        self.assert_no_leak(NAME, "outra coisa", "(Maria)")

    # Com "/CropBox null" o Ghostscript não desenha a página, e o PDF/A recusava todo arquivo tarjado.
    def test_leaves_no_empty_keys_that_break_other_programs(self) -> None:
        self.write_lines(f"Nome {NAME}")
        self.redact(**ONLY_NAME)

        with pymupdf.open(self.output_path) as document:
            objects = [document.xref_object(xref) for xref in pdf_objects.list_objects(document)]

        self.assertFalse([source for source in objects if re.search(r"\bnull\b", source)])

    def test_accepts_pdf_with_missing_objects(self) -> None:
        self.write_lines(f"Nome {NAME}")

        with patch.object(pdf_objects, "has_object", side_effect=lambda _document, xref: xref != 1):
            self.assertEqual(self.redact(**ONLY_NAME).split(), ["Nome"])

        with pymupdf.open(self.input_path) as document:
            self.assertFalse(pdf_objects.has_object(document, 999))


class RedactHiddenPlacesTests(RedactTestCase):
    def write_full_document(self) -> None:
        with pymupdf.open() as document:
            page = document.new_page()
            page.insert_text((72, 72), f"Contrato de {NAME}")
            document.new_page().insert_text((72, 72), "Folha dois")
            page = document[0]
            page.add_text_annot((400, 400), f"nota {NAME}")
            page.add_freetext_annot((72, 300, 300, 330), f"texto {NAME}")
            page.add_file_annot((450, 450), NAME.encode(), "anexo.txt", desc=NAME)
            highlight = page.add_highlight_annot(pymupdf.Rect(72, 60, 120, 75))
            highlight.set_info(title=NAME, content=NAME)
            highlight.update()

            for name, value, top in ((f"campo {NAME}", f"valor {NAME}", 500), ("cidade", "Volta Redonda", 530)):
                widget = pymupdf.Widget()
                widget.field_name = name
                widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
                widget.field_value = value
                widget.rect = pymupdf.Rect(72, top, 300, top + 20)
                page.add_widget(widget)

            addresses = ("https://x.com/maria-da-silva", "https://x.com/Maria%20da%20Silva", "https://gov.br")

            for index, address in enumerate(addresses):
                area = pymupdf.Rect(400, 100 + index * 30, 500, 120 + index * 30)
                page.insert_link({"kind": pymupdf.LINK_URI, "from": area, "uri": address})

            page.insert_link({"kind": pymupdf.LINK_GOTO, "from": pymupdf.Rect(400, 200, 500, 220), "page": 1})
            document.set_toc([[1, f"Qualificação de {NAME}", 1], [1, "Cláusulas", 2]])
            document.set_metadata({"title": f"Contrato {NAME}", "author": NAME})
            document.set_xml_metadata(f"<x:xmpmeta xmlns:x='adobe:ns:meta/'>{NAME}</x:xmpmeta>")
            document.embfile_add(NAME, NAME.encode(), filename=f"{NAME}.txt")
            self.add_catalog_secrets(document)
            document.save(self.input_path)

        with pymupdf.open(self.input_path) as document:
            document[1].insert_text((72, 100), f"revisão {NAME}")
            document.saveIncr()

    def add_catalog_secrets(self, document: pymupdf.Document) -> None:
        catalog = document.pdf_catalog()
        script = f"<</S/JavaScript/JS(app.alert\\('{NAME}'\\))>>"
        thumbnail = document.get_new_xref()
        document.update_object(thumbnail, "<</Width 1/Height 1/BitsPerComponent 8/ColorSpace/DeviceGray>>")
        document.update_stream(thumbnail, NAME.encode())
        document.xref_set_key(catalog, "OpenAction", script)
        document.xref_set_key(catalog, "PieceInfo", f"<</App<</Private({NAME})>>>>")
        document.xref_set_key(document.page_xref(0), "Thumb", f"{thumbnail} 0 R")
        document.xref_set_key(document.page_xref(0), "AA", f"<</O {script}>>")

    def test_erases_every_hidden_place(self) -> None:
        self.write_full_document()
        text = self.redact(**ONLY_NAME)
        self.assert_no_leak(NAME, "maria-da-silva", "Maria%20da%20Silva", "app.alert", "anexo.txt")

        self.assertIn("Volta Redonda", text)
        self.assertIn("Folha dois", text)

        with pymupdf.open(self.output_path) as document:
            self.assertEqual([entry[1:] for entry in document.get_toc()], [["tarjado", 1], ["Cláusulas", 2]])
            self.assertEqual(document.embfile_count(), 0)
            self.assertFalse(document.is_form_pdf)
            self.assertFalse(any(document.metadata[key] for key in ("title", "author", "creator", "producer")))
            links = document[0].get_links()
            self.assertEqual([link.get("uri") or link["page"] for link in links], ["https://gov.br", 1])


class RedactScannedPageTests(RedactTestCase):
    def write_scan(self, *texts: str, color: str = "gray", render_mode: int = 3) -> None:
        with pymupdf.open() as document:
            document.new_page().insert_text((72, 72), f"Autora {NAME}")

            for text in texts:
                page = document.new_page()
                page.insert_image(page.rect, stream=self.create_photo(color))
                page.insert_textbox((72, 72, 523, 800), text, fontsize=16, render_mode=render_mode)

            document.save(self.input_path)

    def create_photo(self, color: str) -> bytes:
        size = (1190, 1684)
        noise = Image.effect_noise(size, 60 if color == "gray" else 0).convert("RGB")
        buffer = io.BytesIO()
        Image.blend(noise, Image.new("RGB", size, color), 0.5).save(buffer, "JPEG", quality=80)

        return buffer.getvalue()

    def test_erases_pixels_under_recognized_text(self) -> None:
        self.write_scan(f"{NAME} e outras palavras reconhecidas")
        text = self.redact(**ONLY_NAME)

        self.assertIn("outras palavras reconhecidas", text)
        self.assert_no_leak(NAME)

        with pymupdf.open(self.output_path) as document:
            image = document.extract_image(document[1].get_images()[0][0])
            picture = Image.open(io.BytesIO(image["image"])).convert("L")
            self.assertGreater(picture.crop((150, 160, 340, 180)).getextrema()[0], 235)
            self.assertLess(picture.crop((150, 400, 340, 420)).getextrema()[0], 90)

        self.assertLess(self.output_path.stat().st_size, self.input_path.stat().st_size * 1.8)

    def test_bar_over_a_scan_covers_the_whole_word(self) -> None:
        self.write_scan("CPF 529.982.247-25, autor")

        with pymupdf.open(self.input_path) as document:
            word_box = next(pymupdf.Rect(word[:4]) for word in document[1].get_text("words") if "247-25" in word[4])

        self.redact(redact_patterns="cpf_cnpj")

        with pymupdf.open(self.output_path) as document:
            pixmap = document[1].get_pixmap(clip=word_box, colorspace=pymupdf.csGRAY)

        self.assertLess(max(pixmap.samples), 30)

    def test_bar_over_a_scan_covers_the_tails_of_big_letters(self) -> None:
        letters = [Letter("g", (100, 170, 115, 200), (100, 200), 30)]
        upright_line = TextLine((1, 0), (100, 170, 115, 200), letters)
        sideways_line = TextLine((0, 1), (100, 200, 130, 215), [Letter("g", (100, 200, 130, 215), (100, 200), 30)])
        page_box = pymupdf.Rect(0, 0, 500, 800)

        upright_bar = SensitiveRun(upright_line, 0, 0).get_bars([page_box])[0]
        sideways_bar = SensitiveRun(sideways_line, 0, 0).get_bars([page_box])[0]

        self.assertGreater(upright_bar.y1, 208)
        self.assertLess(sideways_bar.x0, 92)

    def test_refuses_name_converted_into_curves_bigger_than_the_bar(self) -> None:
        with pymupdf.open() as document:
            page = document.new_page()
            page.insert_text((72, 200), f"Autora {NAME}", fontsize=12, render_mode=3)
            page.draw_bezier((120, 199), (125, 180), (130, 199), (133, 230))
            page.draw_bezier((120, 199), (125, 192), (130, 199), (133, 195))
            shape = page.new_shape()
            shape.draw_bezier((120, 199), (125, 192), (130, 199), (133, 195))
            shape.draw_line((133, 195), (133, 260))
            shape.finish()
            shape.commit()
            document.save(self.input_path)

        self.assert_refused("não foi entregue", **ONLY_NAME)

    def test_erases_author_and_place_saved_inside_a_photo(self) -> None:
        details = Image.Exif()
        details[0x013B] = NAME
        buffer = io.BytesIO()
        Image.effect_noise((300, 300), 60).save(buffer, "JPEG", exif=details, comment=NAME)

        with pymupdf.open() as document:
            page = document.new_page()
            page.insert_text((72, 72), f"Foto de {NAME}")
            page.insert_image(pymupdf.Rect(100, 200, 300, 400), stream=buffer.getvalue())
            document.save(self.input_path)

        self.redact(**ONLY_NAME)
        self.assert_no_leak(NAME)

        with pymupdf.open(self.input_path) as original, pymupdf.open(self.output_path) as document:
            area = pymupdf.Rect(100, 200, 300, 400)
            self.assertEqual(document[0].get_pixmap(clip=area).samples, original[0].get_pixmap(clip=area).samples)

    def test_refuses_scanned_pages_and_lists_them(self) -> None:
        self.write_scan("", "")
        self.assert_refused("as páginas 2, 3: .*OCR", redact_terms=NAME)

    def test_refuses_scan_that_only_has_a_stamp(self) -> None:
        self.write_scan("Assinado eletronicamente", render_mode=0)
        self.assert_refused("a página 2: .*OCR", redact_terms=NAME)

    def test_erases_blank_scanned_page(self) -> None:
        self.write_scan("", color="white")
        self.redact(**ONLY_NAME)

        with pymupdf.open(self.output_path) as document:
            self.assertEqual(document.page_count, 2)
            self.assertEqual(document[1].get_images(), [])

    def test_refuses_letters_without_character_table(self) -> None:
        with pymupdf.open() as document:
            page = document.new_page()
            page.insert_font(fontname="F1", fontbuffer=pymupdf.Font("helv").buffer)
            page.insert_text((72, 72), f"Autora {NAME}", fontname="F1")
            page.insert_text((72, 100), NAME)

            for xref in range(1, document.xref_length()):
                if document.xref_get_key(xref, "ToUnicode")[0] != "null":
                    document.xref_set_key(xref, "ToUnicode", "null")

            document.save(self.input_path)

        self.assert_refused("Não dá para ler a página 1", redact_terms=NAME)

    def test_works_in_a_separate_process(self) -> None:
        self.write_scan(*[f"{NAME} e outras palavras"] * 3)
        self.assertGreater(self.input_path.stat().st_size, BYTES_PER_MB)
        self.assertEqual(self.redact(**ONLY_NAME).count("outras palavras"), 3)


if __name__ == "__main__":
    unittest.main()
