import csv
import json
import sys
import tempfile
import unittest
import zipfile
from datetime import date, datetime
from pathlib import Path
from unittest.mock import patch

import openpyxl
import pymupdf
from docx import Document
from docx.oxml import parse_xml
from docx.oxml.ns import nsdecls


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents import html_conversion, markdown_html, office_pdf_fallback
from Blueprints.services.convertions_services.documents.csv_to_xlsx_service import convert_csv_xlsx
from Blueprints.services.convertions_services.documents.docx_to_txt_service import convert_docx_txt
from Blueprints.services.convertions_services.documents.docx_to_xlsx_service import convert_docx_xlsx
from Blueprints.services.convertions_services.documents.html_for_office import build_office_html
from Blueprints.services.convertions_services.documents.json_to_csv_service import convert_json_csv
from Blueprints.services.convertions_services.documents.json_to_xlsx_service import convert_json_xlsx
from Blueprints.services.convertions_services.documents.md_to_pdf_service import convert_markdown_pdf
from Blueprints.services.convertions_services.documents.sheet_page_fit import fit_wide_sheets
from Blueprints.services.convertions_services.documents.spreadsheet_formats import to_data_value, to_display_text
from Blueprints.services.convertions_services.documents.txt_to_docx_service import convert_txt_docx
from Blueprints.services.convertions_services.documents.txt_to_pdf_service import convert_txt_pdf
from Blueprints.services.convertions_services.documents.xlsx_to_csv_service import convert_excel_csv
from Blueprints.services.convertions_services.documents.xlsx_to_docx_service import convert_excel_docx
from Blueprints.services.convertions_services.documents.xlsx_to_json_service import convert_excel_json


class TemporaryFilesTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp_dir.cleanup)
        self.root = Path(self.temp_dir.name)

    def write(self, name: str, content: str | bytes) -> Path:
        path = self.root / name
        path.write_bytes(content if isinstance(content, bytes) else content.encode("utf-8"))

        return path

    def convert(self, converter, source: Path, output_name: str) -> Path:
        output = self.root / output_name
        converter(source, output)

        return output


class CsvToXlsxTests(TemporaryFilesTestCase):
    def read_cells(self, content: str | bytes):
        output = self.convert(convert_csv_xlsx, self.write("a.csv", content), "a.xlsx")

        return openpyxl.load_workbook(output).active

    def read_values(self, content: str | bytes) -> list[tuple]:
        return list(self.read_cells(content).iter_rows(values_only=True))

    def test_rows_longer_than_the_header_are_kept(self) -> None:
        self.assertEqual([("a", "b", None), (1, 2, 3), (4, None, None)], self.read_values("a,b\n1,2,3\n4\n"))

    def test_code_column_stays_as_text_when_one_value_has_a_leading_zero(self) -> None:
        self.assertEqual(
            [("cpf",), ("01234567890",), ("12345678901",)],
            self.read_values("cpf\n01234567890\n12345678901\n"),
        )
        self.assertEqual([("cnpj",), ("12345678000195",)], self.read_values("cnpj\n12345678000195\n"))

    def test_brazilian_amounts_become_numbers_only_in_semicolon_files(self) -> None:
        self.assertEqual(
            [("valor", "preco"), (1234.56, 1500)],
            self.read_values("valor;preco\n1.234,56;R$ 1.500,00\n"),
        )
        self.assertEqual([("a", "b"), ("1,234", "x")], self.read_values('a,b\n"1,234",x\n'))
        self.assertEqual([("a", "b"), ("1.234", "x")], self.read_values("a;b\n1.234;x\n"))

    def test_formula_text_is_never_executed(self) -> None:
        sheet = self.read_cells('a,b\n"=HYPERLINK(""http://x"",""y"")",1\n')

        self.assertEqual("s", sheet["A2"].data_type)

    def test_empty_file_has_a_clear_message(self) -> None:
        with self.assertRaisesRegex(ValueError, "vazio"):
            self.read_values("\n\n")


class JsonTableTests(TemporaryFilesTestCase):
    def read_csv(self, content: object) -> list[list[str]]:
        source = self.write("a.json", json.dumps(content, ensure_ascii=False))
        output = self.convert(convert_json_csv, source, "a.csv")

        with open(output, encoding="utf-8-sig", newline="") as file:
            return list(csv.reader(file))

    def test_leading_zeros_and_nested_values_are_kept(self) -> None:
        rows = self.read_csv([{"cpf": "01234567890", "end": {"rua": "A"}, "tags": ["x"]}, {"cpf": "1"}])

        self.assertEqual([["cpf", "end.rua", "tags"], ["01234567890", "A", '["x"]'], ["1", "", ""]], rows)

    def test_single_object_and_wrapped_records(self) -> None:
        self.assertEqual([["nome"], ["José"]], self.read_csv({"nome": "José"}))
        self.assertEqual([["a", "total"], ["01", "2"]], self.read_csv({"total": 2, "data": [{"a": "01"}]}))
        self.assertEqual([["chave", "idade"], ["ana", "2"]], self.read_csv({"ana": {"idade": 2}}))

    def test_scalars_and_empty_content_have_a_clear_message(self) -> None:
        for content in (5, "texto", None, True, [], {}):
            for converter, name in ((convert_json_csv, "a.csv"), (convert_json_xlsx, "a.xlsx")):
                with self.subTest(content=content, output=name):
                    with self.assertRaisesRegex(ValueError, "JSON invalido para tabela"):
                        self.convert(converter, self.write("a.json", json.dumps(content)), name)

    def test_each_list_becomes_a_sheet(self) -> None:
        source = self.write("a.json", '{"clientes": [{"a": 1}], "processos": [{"b": 2}]}')
        workbook = openpyxl.load_workbook(self.convert(convert_json_xlsx, source, "a.xlsx"))

        self.assertEqual(["clientes", "processos"], workbook.sheetnames)


class XlsxReadingTests(TemporaryFilesTestCase):
    def write_workbook(self) -> Path:
        workbook = openpyxl.Workbook()
        sheet = workbook.active
        sheet.title = "Honorários"
        sheet.append(["CPF", "Vencimento", "Valor", "Obs"])
        sheet.append([1234567890, date(2024, 3, 1), 1234.5, "=cmd|' /C calc'!A0"])
        sheet["A2"].number_format = "00000000000"
        sheet["C2"].number_format = '"R$" #,##0.00'
        sheet["D2"].data_type = "s"
        workbook.create_sheet("Despesas").append(["Custas"])
        hidden = workbook.create_sheet("Oculta")
        hidden.append(["segredo"])
        hidden.sheet_state = "hidden"
        path = self.root / "a.xlsx"
        workbook.save(path)

        return path

    def test_csv_keeps_masks_dates_and_neutralizes_formulas(self) -> None:
        output = self.convert(convert_excel_csv, self.write_workbook(), "a.csv")

        with open(output, encoding="utf-8-sig", newline="") as file:
            rows = list(csv.reader(file))

        self.assertEqual(["01234567890", "2024-03-01", "1234.5", "'=cmd|' /C calc'!A0"], rows[1])

    def test_semicolon_csv_opens_in_columns_in_brazilian_excel(self) -> None:
        output = self.root / "a.csv"
        convert_excel_csv(self.write_workbook(), output, {"csv_separator": "semicolon"})

        lines = output.read_text(encoding="utf-8-sig").splitlines()

        self.assertEqual("CPF;Vencimento;Valor;Obs", lines[0])
        self.assertEqual("01234567890;2024-03-01;1234,5;'=cmd|' /C calc'!A0", lines[1])

    def test_semicolon_csv_keeps_the_numbers_when_it_goes_back_to_xlsx(self) -> None:
        source = self.write("a.json", '[{"nome": "Ana; Bia", "valor": 1234.5, "nota": "7.5"}]')
        csv_path = self.root / "a.csv"
        convert_json_csv(source, csv_path, {"csv_separator": "semicolon"})

        self.assertEqual('"Ana; Bia";1234,5;7.5', csv_path.read_text(encoding="utf-8-sig").splitlines()[1])

        sheet = openpyxl.load_workbook(self.convert(convert_csv_xlsx, csv_path, "a.xlsx")).active

        self.assertEqual(("Ana; Bia", 1234.5, 7.5), next(sheet.iter_rows(min_row=2, values_only=True)))

    def test_json_has_every_visible_sheet(self) -> None:
        output = self.convert(convert_excel_json, self.write_workbook(), "a.json")
        content = json.loads(output.read_text(encoding="utf-8"))

        self.assertEqual({"Honorários", "Despesas"}, set(content))
        self.assertEqual("2024-03-01", content["Honorários"][0]["Vencimento"])

    def test_docx_has_every_visible_sheet_with_displayed_values(self) -> None:
        document = Document(self.convert(convert_excel_docx, self.write_workbook(), "a.docx"))

        self.assertEqual(2, len(document.tables))
        self.assertEqual(
            ["01234567890", "01/03/2024", "R$ 1.234,50"],
            [cell.text for cell in document.tables[0].rows[1].cells][:3],
        )

    def test_wrong_dimension_tag_does_not_drop_rows(self) -> None:
        source = self.write_workbook()
        broken = self.root / "b.xlsx"

        with zipfile.ZipFile(source) as original, zipfile.ZipFile(broken, "w") as target:
            for name in original.namelist():
                target.writestr(name, original.read(name).replace(b'ref="A1:D2"', b'ref="A1"'))

        lines = self.convert(convert_excel_csv, broken, "b.csv").read_text(encoding="utf-8-sig").splitlines()

        self.assertEqual("CPF,Vencimento,Valor,Obs", lines[0])
        self.assertEqual(2, len(lines))

    def test_broken_file_has_no_english_message(self) -> None:
        with self.assertRaisesRegex(ValueError, "Arquivo Office invalido"):
            self.convert(convert_excel_csv, self.write("c.xlsx", b"PK\x03\x04truncado"), "c.csv")

    def test_number_formats(self) -> None:
        cases = (
            (1234567890, "000\\.000\\.000\\-00", "012.345.678-90"),
            (0.15, "0%", "15%"),
            (-1234.5, '_-"R$"\\ * #,##0.00_-', "-R$ 1.234,50"),
            (0.1 + 0.2, "General", "0,3"),
            (7, "00", "07"),
            (datetime(2024, 3, 1, 14, 30), "dd/mm/yyyy hh:mm", "01/03/2024 14:30"),
        )

        for value, number_format, expected in cases:
            with self.subTest(number_format=number_format):
                self.assertEqual(expected, to_display_text(value, number_format))

        self.assertEqual(0.3, to_data_value(0.1 + 0.2, "0.00"))


class WideSheetTests(TemporaryFilesTestCase):
    def fit(self, column_count: int) -> tuple[bool, Path]:
        workbook = openpyxl.Workbook()
        workbook.active.append([f"Coluna {index}" for index in range(column_count)])
        source = self.root / "larga.xlsx"
        workbook.save(source)
        output = self.root / "ajustada.xlsx"

        return fit_wide_sheets(source, output), output

    def test_wide_sheet_is_fitted_to_landscape(self) -> None:
        was_fitted, output = self.fit(15)
        sheet = openpyxl.load_workbook(output).active

        self.assertTrue(was_fitted)
        self.assertEqual("landscape", sheet.page_setup.orientation)
        self.assertTrue(sheet.sheet_properties.pageSetUpPr.fitToPage)
        self.assertEqual(1, int(sheet.page_setup.fitToWidth))
        self.assertEqual("Coluna 14", sheet["O1"].value)

    def test_narrow_sheet_is_not_changed(self) -> None:
        self.assertFalse(self.fit(4)[0])


class DocxTextTests(TemporaryFilesTestCase):
    def write_document(self) -> Path:
        document = Document()
        document.add_paragraph("Primeiro pedido", style="List Number")
        document.add_paragraph("Segundo pedido", style="List Number")
        table = document.add_table(rows=2, cols=2)
        for cell, text in zip((c for row in table.rows for c in row.cells), ("CPF", "Valor", "01234567890", "R$ 1.234,56")):
            cell.text = text
        paragraph = document.add_paragraph("Final ")
        paragraph._p.append(parse_xml(f'<w:ins {nsdecls("w")} w:id="1" w:author="A"><w:r><w:t>inserido</w:t></w:r></w:ins>'))
        paragraph._p.append(
            parse_xml(f'<w:del {nsdecls("w")} w:id="2" w:author="A"><w:r><w:delText>removido</w:delText></w:r></w:del>')
        )
        path = self.root / "a.docx"
        document.save(path)

        return path

    def test_txt_keeps_tables_numbers_and_tracked_insertions(self) -> None:
        text = self.convert(convert_docx_txt, self.write_document(), "a.txt").read_text(encoding="utf-8")

        self.assertEqual(
            "1. Primeiro pedido\n2. Segundo pedido\nCPF\tValor\n01234567890\tR$ 1.234,56\nFinal inserido\n",
            text,
        )

    def test_xlsx_has_the_tables(self) -> None:
        workbook = openpyxl.load_workbook(self.convert(convert_docx_xlsx, self.write_document(), "a.xlsx"))

        self.assertEqual(["Tabela 1", "Texto"], workbook.sheetnames)
        self.assertEqual(("01234567890", 1234.56), list(workbook["Tabela 1"].iter_rows(values_only=True))[1])


class TextAndHtmlTests(TemporaryFilesTestCase):
    def test_long_word_is_not_cut_in_the_pdf(self) -> None:
        output = self.convert(convert_txt_pdf, self.write("a.txt", "A" * 400), "a.pdf")

        with pymupdf.open(output) as document:
            self.assertEqual(400, document[0].get_text().count("A"))

    def test_control_characters_do_not_break_docx(self) -> None:
        output = self.convert(convert_txt_docx, self.write("a.txt", "sino\x07\tação\n"), "a.docx")

        self.assertEqual("sino\tação", Document(output).paragraphs[0].text)

    @unittest.skipIf(markdown_html.MarkdownIt is None, "markdown-it-py ausente")
    def test_markdown_marks_become_formatting(self) -> None:
        source = self.write("a.md", "# Título\n\n**negrito** ![x](http://127.0.0.1/a.png)\n\n| A | B |\n|---|---|\n| 1 | 2 |\n")
        output = self.convert(convert_markdown_pdf, source, "a.pdf")

        with pymupdf.open(output) as document:
            text = document[0].get_text()

        for mark in ("#", "**", "|", "http"):
            self.assertNotIn(mark, text)

    def test_page_css_is_not_written_as_text_without_office(self) -> None:
        output = self.root / "a.docx"
        html_conversion.write_docx_without_office(
            "<html><head><title>T</title><style>p{color:red}</style></head><body><p>Olá</p></body></html>",
            output,
        )

        self.assertEqual("Olá", "".join(paragraph.text for paragraph in Document(output).paragraphs))

    def test_office_html_has_no_external_reference(self) -> None:
        content = build_office_html(
            "<base href='http://x/'><link href='http://x/a.css'><script src='http://x'></script>"
            "<iframe src='file:///etc/passwd'></iframe><p>Olá<img src='file:///etc/a.png' alt='foto'></p>"
        )

        self.assertNotIn("http://x", content)
        self.assertNotIn("file:", content)
        self.assertIn("foto", content)

    def test_page_refresh_is_removed_before_printing(self) -> None:
        printable = html_conversion.build_printable_html(
            '<meta http-equiv="refresh" content="0;url=http://127.0.0.1/"><p>Oi</p>'
        )

        self.assertNotIn("127.0.0.1", printable)
        self.assertIn("<p>Oi</p>", printable)

    def test_endless_page_is_refused_instead_of_freezing(self) -> None:
        class EndlessPage:
            def evaluate(self, _expression: str) -> int:
                return 999_999_999

        with self.assertRaisesRegex(ValueError, "longa demais"):
            html_conversion.ensure_printable_height(EndlessPage())

        with (
            patch.object(html_conversion, "render_html_pdf_with_playwright", side_effect=html_conversion.HtmlTooLongError),
            self.assertRaises(html_conversion.HtmlTooLongError),
        ):
            html_conversion.convert_html_to_pdf(self.write("a.html", "<p>x</p>"), self.root / "a.pdf", "a")


class SpreadsheetPdfFallbackTests(TemporaryFilesTestCase):
    def test_text_that_would_be_lost_raises(self) -> None:
        workbook = openpyxl.Workbook()
        workbook.active.append(["“Conceição” — total"])
        source = self.root / "a.xlsx"
        workbook.save(source)

        with self.assertRaisesRegex(RuntimeError, "indisponível"):
            office_pdf_fallback.convert_xlsx_to_pdf_fallback(source, self.root / "a.pdf")


if __name__ == "__main__":
    unittest.main()
