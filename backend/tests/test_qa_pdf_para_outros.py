import csv
import io
import re
import sys
import zipfile
from datetime import datetime
from pathlib import Path

import pymupdf
import pytest
from openpyxl import load_workbook
from PIL import Image
from pptx import Presentation

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents.pdf_to_csv_service import convert_pdf_csv
from Blueprints.services.convertions_services.documents.pdf_to_html_service import convert_pdf_html
from Blueprints.services.convertions_services.documents.pdf_to_jpg_service import convert_pdf_jpg
from Blueprints.services.convertions_services.documents.pdf_to_png_service import convert_pdf_png
from Blueprints.services.convertions_services.documents.pdf_to_pptx_service import convert_pdf_pptx
from Blueprints.services.convertions_services.documents.pdf_to_text_service import convert_pdf_txt
from Blueprints.services.convertions_services.documents.pdf_to_xlsx_service import convert_pdf_xlsx

ALL_CONVERTERS = [
    convert_pdf_csv,
    convert_pdf_html,
    convert_pdf_jpg,
    convert_pdf_png,
    convert_pdf_pptx,
    convert_pdf_txt,
    convert_pdf_xlsx,
]
TEXT_CONVERTERS = [convert_pdf_csv, convert_pdf_txt, convert_pdf_xlsx]
STATEMENT_COLUMNS = (50, 130, 330, 480)
RED = (200, 10, 10)


@pytest.fixture
def pdf():
    document = pymupdf.open()
    yield document
    document.close()


def save(document: pymupdf.Document, directory: Path) -> Path:
    source = directory / "origem.pdf"
    document.save(source)
    return source


def write_row(page: pymupdf.Page, y: float, cells: list[str]) -> None:
    for x, cell in zip(STATEMENT_COLUMNS, cells):
        page.insert_text((x, y), cell, fontsize=9)


def write_statement(document: pymupdf.Document, pages: int = 2) -> None:
    for page_index in range(pages):
        page = document.new_page()
        page.insert_text((50, 40), "BANCO EXEMPLO - Extrato", fontsize=12)
        write_row(page, 80, ["Data", "Histórico", "Documento", "Valor"])

        for row in range(10):
            write_row(
                page,
                96 + row * 14,
                [f"{row + 1:02}/03/2024", "=cmd|calc!A1", f"00012{page_index}{row}", f"-1.234,{row:02}"],
            )


def write_ruled_table(page: pymupdf.Page, rows: list[list[str]]) -> None:
    for row_index, row in enumerate(rows):
        for column_index, text in enumerate(row):
            box = pymupdf.Rect(60, 100, 200, 124) + (
                140 * column_index,
                24 * row_index,
                140 * column_index,
                24 * row_index,
            )
            page.draw_rect(box)
            page.insert_text((box.x0 + 4, box.y1 - 8), text, fontsize=9)


def create_scan() -> bytes:
    stream = io.BytesIO()
    Image.new("RGB", (850, 1100), (240, 240, 235)).save(stream, "JPEG")
    return stream.getvalue()


@pytest.mark.parametrize("convert", ALL_CONVERTERS)
def test_unreadable_pdf_has_clear_message(tmp_path: Path, convert) -> None:
    source = tmp_path / "ruim.pdf"
    source.write_bytes(b"%PDF-1.7\nlixo")

    with pytest.raises(ValueError, match="corrompido"):
        convert(source, tmp_path / "saida")


@pytest.mark.parametrize("convert", ALL_CONVERTERS)
def test_protected_pdf_points_to_the_unlock_tool(tmp_path: Path, convert, pdf) -> None:
    pdf.new_page().insert_text((72, 72), "segredo")
    source = tmp_path / "senha.pdf"
    pdf.save(source, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="a", user_pw="b")

    with pytest.raises(ValueError, match="Desbloquear PDF"):
        convert(source, tmp_path / "saida")


@pytest.mark.parametrize("convert", TEXT_CONVERTERS)
def test_scanned_pdf_points_to_ocr_instead_of_returning_empty(tmp_path: Path, convert, pdf) -> None:
    page = pdf.new_page()
    page.insert_image(page.rect, stream=create_scan())

    with pytest.raises(ValueError, match="OCR para PDF escaneado"):
        convert(save(pdf, tmp_path), tmp_path / "saida.xlsx")


@pytest.mark.parametrize("convert", TEXT_CONVERTERS)
def test_font_without_character_map_does_not_return_garbage(tmp_path: Path, convert, pdf) -> None:
    pdf.new_page().insert_htmlbox((70, 70, 500, 300), "<p>Texto sem mapa de caracteres</p>")
    for xref in range(1, pdf.xref_length()):
        if "ToUnicode" in pdf.xref_get_keys(xref):
            pdf.xref_set_key(xref, "ToUnicode", "null")

    with pytest.raises(ValueError, match="não permite copiar as letras"):
        convert(save(pdf, tmp_path), tmp_path / "saida.xlsx")


def test_txt_warns_about_the_scanned_page_among_text_pages(tmp_path: Path, pdf) -> None:
    pdf.new_page().insert_text((72, 72), "Petição inicial")
    page = pdf.new_page()
    page.insert_image(page.rect, stream=create_scan())
    target = tmp_path / "saida.txt"

    convert_pdf_txt(save(pdf, tmp_path), target)

    text = target.read_text(encoding="utf-8")
    assert "Petição inicial" in text
    assert "[Página 2: sem texto que possa ser extraído. Use a ferramenta de OCR" in text


def test_txt_reads_columns_in_order_and_keeps_the_stamp_apart(tmp_path: Path, pdf) -> None:
    page = pdf.new_page()
    left = " ".join(f"esquerda{index} da coluna primeira" for index in range(50))
    right = " ".join(f"direita{index} da coluna segunda" for index in range(50))
    page.insert_htmlbox((60, 80, 285, 700), f"<p>{left}</p>")
    page.insert_htmlbox((310, 80, 535, 700), f"<p>{right}</p>")
    page.insert_text((580, 780), "Assinado por MARIA - Num. 123", fontsize=7, rotate=90)
    target = tmp_path / "saida.txt"

    convert_pdf_txt(save(pdf, tmp_path), target)

    text = target.read_text(encoding="utf-8")
    assert text.split() == f"{left} {right} Assinado por MARIA - Num. 123".split()
    assert "Assinado por MARIA - Num. 123" in text


def test_xlsx_joins_the_statement_and_keeps_types(tmp_path: Path, pdf) -> None:
    write_statement(pdf)
    target = tmp_path / "saida.xlsx"

    convert_pdf_xlsx(save(pdf, tmp_path), target)

    workbook = load_workbook(target)
    rows = list(workbook.worksheets[0].iter_rows())
    assert workbook.sheetnames == ["Tabela 1 (pág. 1-2)", "Texto"]
    assert [cell.value for cell in rows[0]] == ["Data", "Histórico", "Documento", "Valor"]
    assert len(rows) == 21
    assert [cell.value for cell in rows[1]] == [datetime(2024, 3, 1), "=cmd|calc!A1", "0001200", -1234.0]
    assert rows[1][1].data_type == "s"
    assert rows[1][3].number_format == "#,##0.00"


def test_xlsx_keeps_codes_as_text_in_ruled_table(tmp_path: Path, pdf) -> None:
    page = pdf.new_page()
    write_ruled_table(
        page,
        [
            ["CPF", "Processo", "Valor"],
            ["01234567890", "00012345620248260100", "R$ 1.234,56"],
            ["98765432100", "12345678901234567890", "R$ 7,00"],
        ],
    )
    target = tmp_path / "saida.xlsx"

    convert_pdf_xlsx(save(pdf, tmp_path), target)

    rows = list(load_workbook(target).worksheets[0].iter_rows(values_only=True))
    assert rows == [
        ("CPF", "Processo", "Valor"),
        ("01234567890", "00012345620248260100", 1234.56),
        ("98765432100", "12345678901234567890", 7),
    ]


def test_csv_extracts_the_table_and_neutralizes_formulas(tmp_path: Path, pdf) -> None:
    write_statement(pdf, pages=1)
    target = tmp_path / "saida.csv"

    convert_pdf_csv(save(pdf, tmp_path), target)

    with open(target, newline="", encoding="utf-8-sig") as file:
        rows = list(csv.reader(file))
    assert rows[0] == ["Data", "Histórico", "Documento", "Valor"]
    assert rows[1] == ["01/03/2024", "'=cmd|calc!A1", "0001200", "-1.234,00"]
    assert len(rows) == 11


def test_semicolon_csv_keeps_the_amounts_in_one_column(tmp_path: Path, pdf) -> None:
    write_statement(pdf, pages=1)
    target = tmp_path / "saida.csv"

    convert_pdf_csv(save(pdf, tmp_path), target, options={"csv_separator": "semicolon"})

    lines = target.read_text(encoding="utf-8-sig").splitlines()
    assert lines[0] == "Data;Histórico;Documento;Valor"
    assert lines[1] == "01/03/2024;'=cmd|calc!A1;0001200;-1.234,00"


def test_csv_without_table_lists_the_text(tmp_path: Path, pdf) -> None:
    pdf.new_page().insert_text((72, 72), "Somente texto\x01 corrido")
    target = tmp_path / "saida.csv"

    convert_pdf_csv(save(pdf, tmp_path), target)

    assert target.read_text(encoding="utf-8-sig").splitlines()[0] == "pagina,texto"
    assert "Somente texto" in target.read_text(encoding="utf-8-sig")


def test_html_escapes_text_title_font_and_links(tmp_path: Path, pdf) -> None:
    page = pdf.new_page()
    page.insert_text((72, 72), "<script>alert(1)</script>")
    for address in ("javascript:alert(1)", "https://www.tjrj.jus.br/?a=1&b=2"):
        page.insert_link({"kind": pymupdf.LINK_URI, "from": pymupdf.Rect(72, 60, 300, 80), "uri": address})
    pdf.set_metadata({"title": "</title><script>alert(3)</script>"})

    for xref in range(1, pdf.xref_length()):
        definition = pdf.xref_object(xref)
        if "/BaseFont" in definition:
            malicious = re.sub(r"/BaseFont\s*/\S+", "/BaseFont/A#22#3E#3Cscript#3Ealert#3C#2Fscript#3E", definition)
            pdf.update_object(xref, malicious)
    target = tmp_path / "saida.html"

    convert_pdf_html(save(pdf, tmp_path), target)

    html = target.read_text(encoding="utf-8")
    assert "<script" not in html
    assert "javascript:" not in html
    assert 'href="https://www.tjrj.jus.br/?a=1&amp;b=2"' in html


def test_html_keeps_lines_and_transparent_images_once(tmp_path: Path, pdf) -> None:
    stream = io.BytesIO()
    Image.new("RGBA", (60, 30), (*RED, 80)).save(stream, "PNG")
    xref = 0
    for _ in range(3):
        page = pdf.new_page()
        page.draw_line((100, 300), (300, 300))
        xref = page.insert_image((100, 100, 160, 130), stream=stream.getvalue(), xref=xref)
    target = tmp_path / "saida.html"

    convert_pdf_html(save(pdf, tmp_path), target)

    html = target.read_text(encoding="utf-8")
    assert html.count("<path") == 3
    assert html.count("data:image/png") == 1
    assert html.count('<i class="image') == 3


def test_pptx_has_editable_text(tmp_path: Path, pdf) -> None:
    page = pdf.new_page(width=960, height=540)
    page.draw_rect((0, 0, 960, 80), fill=(0, 0, 1))
    page.insert_text((60, 200), "Título & <proposta>\x01", fontsize=40, fontname="hebo")
    target = tmp_path / "saida.pptx"

    convert_pdf_pptx(save(pdf, tmp_path), target)

    shapes = list(Presentation(target).slides[0].shapes)
    runs = [run for shape in shapes if shape.has_text_frame for run in shape.text_frame.paragraphs[0].runs]
    assert runs[0].text == "Título & <proposta>"
    assert runs[0].font.bold
    assert runs[0].font.size.pt == 40


def test_pptx_scan_uses_compact_image(tmp_path: Path, pdf) -> None:
    page = pdf.new_page()
    page.insert_image(page.rect, stream=create_scan())
    target = tmp_path / "saida.pptx"

    convert_pdf_pptx(save(pdf, tmp_path), target)

    with zipfile.ZipFile(target) as package:
        assert "ppt/media/page1.jpeg" in package.namelist()


def test_pptx_giant_page_respects_powerpoint_limits(tmp_path: Path, pdf) -> None:
    pdf.new_page(width=14400, height=200).insert_text((72, 72), "Faixa")
    target = tmp_path / "saida.pptx"

    convert_pdf_pptx(save(pdf, tmp_path), target)

    presentation = Presentation(target)
    assert presentation.slide_width <= 51_206_400
    assert presentation.slide_height >= 914_400


@pytest.mark.parametrize(
    ("convert", "extension"),
    [(convert_pdf_jpg, "jpg"), (convert_pdf_png, "png")],
)
def test_page_images_have_sortable_names_and_limited_size(
    tmp_path: Path,
    convert,
    extension: str,
    pdf,
) -> None:
    pdf.new_page(width=14400, height=14400)
    for _ in range(11):
        pdf.new_page(width=100, height=100)
    target = tmp_path / "saida.zip"

    convert(save(pdf, tmp_path), target)

    with zipfile.ZipFile(target) as archive:
        names = archive.namelist()
        with Image.open(archive.open(names[0])) as image:
            width, height = image.size
        with Image.open(archive.open(names[1])) as image:
            assert image.mode == "RGB"

    assert names == sorted(names)
    assert names[0] == f"arquivo_pagina_01.{extension}"
    assert width * height <= 24_100_000
