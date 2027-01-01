import io
import sys
import tempfile
import time
import unittest
import zipfile
from datetime import datetime
from pathlib import Path

from openpyxl import load_workbook
from werkzeug.datastructures import FileStorage


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents.nfe_xml_to_xlsx_service import (
    NO_NOTES_MESSAGE,
    convert_nfe_xml_xlsx,
    count_xml_files,
)
from Blueprints.services.convertions_services.errors.conversion_errors import clean_error_message


NAMESPACE = "http://www.portalfiscal.inf.br/nfe"
SIMPLE_ITEM = """
<det nItem="2"><prod><cProd>=1+1</cProd><xProd>Servi\u00e7o de corte</xProd><NCM>00000000</NCM><CFOP>5102</CFOP>
<uCom>UN</uCom><qCom>1.0000</qCom><vUnCom>50.0000000000</vUnCom><vProd>50.00</vProd></prod>
<imposto><ICMS><ICMSSN102><orig>0</orig><CSOSN>102</CSOSN></ICMSSN102></ICMS></imposto></det>
"""


def build_key(number: int) -> str:
    return f"33261212345678000190550010{number:09d}1000000017"[:44].ljust(44, "0")


def build_note(
    number: int = 1,
    model: str = "55",
    environment: str = "1",
    extra: str = "",
) -> str:
    return f"""<NFe xmlns="{NAMESPACE}"><infNFe versao="4.00" Id="NFe{build_key(number)}">
<ide><natOp>Venda de mercadoria</natOp><mod>{model}</mod><serie>1</serie><nNF>{number}</nNF>
<dhEmi>2026-12-05T14:30:00-03:00</dhEmi><tpNF>1</tpNF><tpAmb>{environment}</tpAmb></ide>
<emit><CNPJ>01234567000189</CNPJ><xNome>Loja Exemplo Ltda</xNome><enderEmit><UF>RJ</UF></enderEmit></emit>
<dest><CPF>01234567890</CPF><xNome>Cliente Exemplo</xNome><enderDest><UF>SP</UF></enderDest></dest>
<det nItem="1"><prod><cProd>0007</cProd><xProd>Caf\u00e9 500 g</xProd><NCM>09012100</NCM><CFOP>6102</CFOP>
<uCom>PC</uCom><qCom>10.0000</qCom><vUnCom>15.0000000000</vUnCom><vProd>150.00</vProd></prod>
<imposto><ICMS><ICMS10><orig>0</orig><CST>10</CST><vICMS>18.00</vICMS><vICMSST>4.50</vICMSST></ICMS10></ICMS>
<IPI><cEnq>999</cEnq><IPITrib><CST>50</CST><vIPI>7.50</vIPI></IPITrib></IPI>
<PIS><PISAliq><CST>01</CST><vPIS>2.48</vPIS></PISAliq></PIS>
<COFINS><COFINSAliq><CST>01</CST><vCOFINS>11.40</vCOFINS></COFINSAliq></COFINS></imposto></det>{SIMPLE_ITEM}
<total><ICMSTot><vProd>200.00</vProd><vFrete>12.34</vFrete><vDesc>5.00</vDesc><vICMS>18.00</vICMS><vST>4.50</vST>
<vIPI>7.50</vIPI><vPIS>2.48</vPIS><vCOFINS>11.40</vCOFINS><vNF>1219.34</vNF></ICMSTot></total>{extra}
</infNFe></NFe>"""


def build_authorized_note(number: int = 1, status: str = "100", **details: str) -> str:
    return f"""<?xml version="1.0" encoding="UTF-8"?><nfeProc xmlns="{NAMESPACE}" versao="4.00">
{build_note(number, **details)}<protNFe versao="4.00"><infProt><chNFe>{build_key(number)}</chNFe>
<cStat>{status}</cStat></infProt></protNFe></nfeProc>"""


def build_event(number: int = 1, event_type: str = "110111", status: str = "135") -> str:
    return f"""<procEventoNFe xmlns="{NAMESPACE}" versao="1.00"><evento versao="1.00"><infEvento>
<chNFe>{build_key(number)}</chNFe><tpEvento>{event_type}</tpEvento></infEvento></evento>
<retEvento versao="1.00"><infEvento><cStat>{status}</cStat></infEvento></retEvento></procEventoNFe>"""


def build_zip(entries: dict[str, str | bytes]) -> bytes:
    buffer = io.BytesIO()

    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
        for name, content in entries.items():
            archive.writestr(name, content)

    return buffer.getvalue()


def to_bytes(content: str | bytes) -> bytes:
    return content.encode("utf-8") if isinstance(content, str) else content


class NfeXmlToXlsxTests(unittest.TestCase):
    def convert(self, files: dict[str, str | bytes], options: dict | None = None) -> dict[str, list[dict]]:
        with tempfile.TemporaryDirectory() as temp_dir:
            output_path = Path(temp_dir) / "output_saida.xlsx"

            for name, content in files.items():
                (Path(temp_dir) / name).write_bytes(to_bytes(content))

            convert_nfe_xml_xlsx(temp_dir, str(output_path), options)
            workbook = load_workbook(output_path)
            self.sheets = {sheet.title: sheet for sheet in workbook}

            return {sheet.title: self.read_rows(sheet) for sheet in workbook}

    def read_rows(self, sheet) -> list[dict]:
        header, *rows = sheet.iter_rows(values_only=True)

        return [dict(zip(header, row)) for row in rows]

    def read_reasons(self, files: dict[str, str | bytes]) -> dict[str, str]:
        sheets = self.convert({"000_input_ok.xml": build_authorized_note(999), **files})

        return {row["Arquivo"]: row["Motivo"] for row in sheets["N\u00e3o lidos"]}

    def test_note_row_has_every_field(self) -> None:
        sheets = self.convert(
            {"001_input_a.xml": build_authorized_note()},
            {"archive_filenames": {"001_input_a.xml": "venda.xml"}},
        )
        note = sheets["Notas"][0]

        self.assertEqual(["Notas", "Itens"], list(sheets))
        self.assertEqual(build_key(1), note["Chave de acesso"])
        self.assertEqual((1, 1, "NF-e (55)"), (note["N\u00famero"], note["S\u00e9rie"], note["Modelo"]))
        self.assertEqual(datetime(2026, 12, 5, 14, 30), note["Emiss\u00e3o"])
        self.assertEqual("Sa\u00edda", note["Tipo"])
        self.assertEqual("01234567000189", note["CNPJ ou CPF do emitente"])
        self.assertEqual("01234567890", note["CNPJ ou CPF do destinat\u00e1rio"])
        self.assertEqual(("RJ", "SP"), (note["UF do emitente"], note["UF do destinat\u00e1rio"]))
        self.assertEqual((200, 12.34, 5), (note["Produtos"], note["Frete"], note["Desconto"]))
        self.assertEqual((18, 4.5, 7.5), (note["ICMS"], note["ICMS ST"], note["IPI"]))
        self.assertEqual((2.48, 11.4, 1219.34), (note["PIS"], note["COFINS"], note["Total da nota"]))
        self.assertEqual(("Autorizada", "venda.xml"), (note["Situa\u00e7\u00e3o"], note["Arquivo"]))
        self.assertEqual("dd/mm/yyyy hh:mm", self.sheets["Notas"]["E2"].number_format)

    def test_each_product_gets_its_row_and_codes_stay_as_text(self) -> None:
        coffee, service = self.convert({"001_input_a.xml": build_authorized_note()})["Itens"]

        self.assertEqual(("0007", "09012100", "6102"), (coffee["C\u00f3digo"], coffee["NCM"], coffee["CFOP"]))
        self.assertEqual((10, 15, 150), (coffee["Quantidade"], coffee["Valor unit\u00e1rio"], coffee["Valor total"]))
        self.assertEqual(("10", 18, 4.5), (coffee["CST ou CSOSN"], coffee["ICMS"], coffee["ICMS ST"]))
        self.assertEqual((7.5, 2.48, 11.4), (coffee["IPI"], coffee["PIS"], coffee["COFINS"]))
        self.assertEqual(("102", None), (service["CST ou CSOSN"], service["ICMS"]))
        self.assertEqual("s", self.sheets["Itens"]["E3"].data_type)

    def test_status_follows_protocol_and_environment(self) -> None:
        cases = {
            "Autorizada": build_authorized_note(),
            "Denegada": build_authorized_note(status="302"),
            "Cancelada": build_authorized_note(status="101"),
            "Conferir (c\u00f3digo 999)": build_authorized_note(status="999"),
            "Sem protocolo de autoriza\u00e7\u00e3o": build_note(),
            "Teste (sem valor fiscal)": build_authorized_note(environment="2"),
        }

        for status, content in cases.items():
            with self.subTest(status=status):
                self.assertEqual(status, self.convert({"001_input_a.xml": content})["Notas"][0]["Situa\u00e7\u00e3o"])

    def test_cancellation_marks_the_note_in_any_order(self) -> None:
        for files in (
            {"001_input_a.xml": build_event(), "002_input_b.xml": build_authorized_note()},
            {"001_input_a.xml": build_authorized_note(), "002_input_b.xml": build_event()},
        ):
            with self.subTest(files=list(files)):
                sheets = self.convert(files)

                self.assertEqual("Cancelada", sheets["Notas"][0]["Situa\u00e7\u00e3o"])
                self.assertEqual("Cancelada", sheets["Itens"][0]["Situa\u00e7\u00e3o"])
                self.assertNotIn("N\u00e3o lidos", sheets)

    def test_refused_cancellation_does_not_change_the_note(self) -> None:
        sheets = self.convert(
            {
                "001_input_a.xml": build_authorized_note(),
                "002_input_b.xml": build_event(status="573"),
            }
        )

        self.assertEqual("Autorizada", sheets["Notas"][0]["Situa\u00e7\u00e3o"])
        self.assertEqual(1, len(sheets["N\u00e3o lidos"]))

    def test_same_note_is_counted_once_and_the_protocol_wins(self) -> None:
        sheets = self.convert(
            {
                "001_input_a.xml": build_note(),
                "002_input_b.xml": build_authorized_note(),
                "003_input_c.xml": build_authorized_note(),
            }
        )

        self.assertEqual(1, len(sheets["Notas"]))
        self.assertEqual(2, len(sheets["Itens"]))
        self.assertEqual("Autorizada", sheets["Notas"][0]["Situa\u00e7\u00e3o"])

    def test_reads_consumer_notes_and_zip_packages(self) -> None:
        package = build_zip(
            {
                "dezembro/nota.XML": build_authorized_note(2, model="65"),
                "dezembro/danfe.pdf": b"%PDF-1.4",
                "__MACOSX/._nota.xml": b"\x00",
                "interno.zip": build_zip({"nota.xml": build_authorized_note(3)}),
            }
        )
        sheets = self.convert(
            {"001_input_a.zip": package},
            {"archive_filenames": {"001_input_a.zip": "notas.zip"}},
        )

        self.assertEqual("NFC-e (65)", sheets["Notas"][0]["Modelo"])
        self.assertEqual("notas.zip > dezembro/nota.XML", sheets["Notas"][0]["Arquivo"])
        self.assertEqual(["notas.zip > interno.zip"], [row["Arquivo"] for row in sheets["N\u00e3o lidos"]])

    def test_unread_files_are_listed_with_the_reason(self) -> None:
        reasons = self.read_reasons(
            {
                "001_input_broken.xml": "<nfeProc>",
                "002_input_cte.xml": "<cteProc/>",
                "003_input_other.xml": "<pedido/>",
                "004_input_letter.xml": build_event(event_type="110110"),
                "005_input_lonely.xml": build_event(77),
                "006_input_broken.zip": b"PK nada",
                "007_input_nokey.xml": build_note().replace(f"NFe{build_key(1)}", "NFe1"),
            }
        )

        self.assertEqual(7, len(reasons))
        self.assertIn("corrompido", reasons["001_input_broken.xml"])
        self.assertIn("CT-e", reasons["002_input_cte.xml"])
        self.assertIn("carta de corre\u00e7\u00e3o", reasons["004_input_letter.xml"])
        self.assertIn(build_key(77), reasons["005_input_lonely.xml"])
        self.assertIn("ZIP", reasons["006_input_broken.zip"])
        self.assertIn("chave", reasons["007_input_nokey.xml"])

    def test_external_entities_are_refused(self) -> None:
        with tempfile.NamedTemporaryFile("w", delete=False, suffix=".txt") as secret:
            secret.write("segredo")

        attack = f'<!DOCTYPE NFe [<!ENTITY x SYSTEM "{Path(secret.name).as_uri()}">]>{build_note()}'
        attack = attack.replace("Loja Exemplo Ltda", "&x;")
        reasons = self.read_reasons({"001_input_a.xml": attack})
        Path(secret.name).unlink()

        self.assertIn("estrutura", reasons["001_input_a.xml"])

    def test_tax_reform_values_are_read(self) -> None:
        content = build_authorized_note().replace(
            "</ICMSTot>",
            "</ICMSTot><IBSCBSTot><gIBS><vIBS>0.20</vIBS></gIBS><gCBS><vCBS>1.80</vCBS></gCBS></IBSCBSTot>",
        )
        note = self.convert({"001_input_a.xml": content})["Notas"][0]

        self.assertEqual((0.2, 1.8), (note["IBS"], note["CBS"]))

    def test_without_any_note_the_message_is_friendly(self) -> None:
        for files in ({"001_input_a.xml": "<pedido/>"}, {"001_input_a.xml": build_event()}):
            with self.subTest(files=files), self.assertRaises(ValueError) as caught:
                self.convert(files)

            self.assertEqual(NO_NOTES_MESSAGE, str(caught.exception))

        self.assertEqual(NO_NOTES_MESSAGE, clean_error_message(NO_NOTES_MESSAGE))

    def test_counts_loose_and_zipped_files_without_consuming_them(self) -> None:
        package = build_zip({"a.xml": "<a/>", "b.xml": "<b/>", "danfe.pdf": b"%PDF"})
        files = [
            FileStorage(io.BytesIO(b"<a/>"), "solta.xml"),
            FileStorage(io.BytesIO(package), "notas.ZIP"),
            FileStorage(io.BytesIO(b"PK nada"), "ruim.zip"),
        ]

        self.assertEqual(4, count_xml_files(files))
        self.assertEqual(package, files[1].read())

    def test_five_hundred_notes_are_fast(self) -> None:
        files = {f"{number:03d}_input_a.xml": build_authorized_note(number) for number in range(1, 501)}
        started_at = time.perf_counter()
        sheets = self.convert(files)

        self.assertEqual(500, len(sheets["Notas"]))
        self.assertEqual(1000, len(sheets["Itens"]))
        self.assertLess(time.perf_counter() - started_at, 20)


if __name__ == "__main__":
    unittest.main()
