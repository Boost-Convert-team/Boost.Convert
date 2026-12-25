import io
import re
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pymupdf
import pytest
from docx import Document
from docx.enum.text import WD_ALIGN_PARAGRAPH
from PIL import Image

BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.documents import pdf_to_docx_service
from Blueprints.services.convertions_services.documents.pdf_to_docx_layout import DocumentPage
from Blueprints.services.convertions_services.documents.pdf_to_docx_service import convert_pdf_docx

SENTENCE = (
    "Vem, respeitosamente, à presença de Vossa Excelência, com fundamento no art. 319 do Código "
    "de Processo Civil, § 2º, propor a presente ação pelos fatos que passa a expor é à vista de tudo. "
)
WORD = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def convert(document: pymupdf.Document, directory: Path, name: str = "peticao"):
    source = directory / f"{name}.pdf"
    target = directory / f"{name}.docx"
    document.ez_save(source)
    document.close()
    convert_pdf_docx(source, target)
    return Document(target)


def read_text(docx) -> str:
    return "\n".join(
        "".join(node.text or "" for node in paragraph.iter(f"{WORD}t"))
        for paragraph in docx.element.body.iter(f"{WORD}p")
    )


def write_justified_page(document: pymupdf.Document, repetitions: int = 6) -> pymupdf.Page:
    page = document.new_page()
    page.insert_htmlbox((80, 80, 500, 760), f'<p style="text-align:justify">{SENTENCE * repetitions}</p>')
    return page


def create_jpeg(width: int = 850, height: int = 1100) -> bytes:
    stream = io.BytesIO()
    Image.new("RGB", (width, height), (240, 240, 235)).save(stream, "JPEG")
    return stream.getvalue()


def test_side_stamp_does_not_break_the_body(tmp_path: Path) -> None:
    pdf = pymupdf.open()
    page = write_justified_page(pdf)
    stamp = "Assinado eletronicamente por: MARIA - Num. 98765432 - Pág. 1"
    page.insert_text((585, 780), stamp, fontsize=7, rotate=90)

    docx = convert(pdf, tmp_path)

    body = [paragraph for paragraph in docx.paragraphs if "respeitosamente" in paragraph.text]
    assert len(docx.sections) == 1
    assert len(body) == 1
    assert body[0].text.split() == (SENTENCE * 6).split()
    assert body[0].alignment == WD_ALIGN_PARAGRAPH.JUSTIFY
    assert stamp in read_text(docx)


def test_words_keep_spaces_between_styles_and_lines(tmp_path: Path) -> None:
    pdf = pymupdf.open()
    html = f'<p style="text-align:justify">Parágrafo 4. <b>Negrito relevante</b> e <i>data venia</i>. {SENTENCE * 4}</p>'
    pdf.new_page().insert_htmlbox((80, 80, 480, 700), html)

    text = read_text(convert(pdf, tmp_path))

    assert "Parágrafo 4. Negrito relevante e data venia. Vem," in text
    assert "  " not in text.strip()
    assert text.split() == f"Parágrafo 4. Negrito relevante e data venia. {SENTENCE * 4}".split()


def test_two_columns_are_read_one_after_the_other(tmp_path: Path) -> None:
    pdf = pymupdf.open()
    page = pdf.new_page()
    left = " ".join(f"esquerda{index} da coluna primeira" for index in range(60))
    right = " ".join(f"direita{index} da coluna segunda" for index in range(60))
    page.insert_htmlbox((60, 80, 285, 700), f'<p style="text-align:justify">{left}</p>')
    page.insert_htmlbox((310, 80, 535, 700), f'<p style="text-align:justify">{right}</p>')

    text = read_text(convert(pdf, tmp_path))

    assert re.findall(r"(?:esquerda|direita)\d+", text) == re.findall(
        r"(?:esquerda|direita)\d+",
        f"{left} {right}",
    )


def test_list_items_become_separate_paragraphs(tmp_path: Path) -> None:
    pdf = pymupdf.open()
    page = pdf.new_page()
    items = [
        "a) a citação da ré para, querendo, contestar a presente ação;",
        "b) a procedência integral dos pedidos;",
        "c) a condenação ao pagamento de custas.",
    ]
    for index, item in enumerate(items):
        page.insert_text((90, 100 + index * 14), item, fontname="tiro", fontsize=11)

    docx = convert(pdf, tmp_path)

    assert [paragraph.text.strip() for paragraph in docx.paragraphs if paragraph.text.strip()] == items


def test_base_fonts_use_names_known_by_word(tmp_path: Path) -> None:
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 100), "Texto em Times", fontname="tiro")
    page.insert_text((72, 200), "Texto em Helvetica", fontname="hebo")

    docx = convert(pdf, tmp_path)

    fonts = {run.text.strip(): run.font.name for paragraph in docx.paragraphs for run in paragraph.runs}
    assert fonts["Texto em Times"] == "Times New Roman"
    assert fonts["Texto em Helvetica"] == "Arial"


def test_link_text_stays_inside_a_valid_hyperlink(tmp_path: Path) -> None:
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 100), "Consulte o Tribunal agora")
    page.insert_link(
        {
            "kind": pymupdf.LINK_URI,
            "from": pymupdf.Rect(72, 88, 260, 104),
            "uri": "https://www.tjrj.jus.br",
        }
    )

    docx = convert(pdf, tmp_path)

    assert docx.element.body.findall(f".//{WORD}r/{WORD}hyperlink") == []
    links = docx.element.body.findall(f".//{WORD}p/{WORD}hyperlink")
    assert "Tribunal" in "".join("".join(link.itertext()) for link in links)


def test_signature_line_is_preserved(tmp_path: Path) -> None:
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 100), "Nestes termos, pede deferimento.")
    page.draw_line((200, 300), (400, 300))
    page.insert_text((240, 315), "João da Silva")

    docx = convert(pdf, tmp_path)

    underlined_tabs = [
        run
        for paragraph in docx.paragraphs
        for run in paragraph.runs
        if run.font.underline and "\t" in run.text
    ]
    assert len(underlined_tabs) == 1


def test_filled_form_and_highlight_are_preserved(tmp_path: Path) -> None:
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_text((72, 72), "Procuração")
    widget = pymupdf.Widget()
    widget.field_name = "cpf"
    widget.field_type = pymupdf.PDF_WIDGET_TYPE_TEXT
    widget.rect = pymupdf.Rect(72, 100, 400, 122)
    widget.field_value = "012.345.678-09"
    page.add_widget(widget)
    page.insert_text((72, 300), "Trecho destacado")
    page.add_highlight_annot(pymupdf.Rect(72, 288, 160, 304))

    docx = convert(pdf, tmp_path)

    assert "012.345.678-09" in read_text(docx)
    assert any(run.font.highlight_color for paragraph in docx.paragraphs for run in paragraph.runs)


def test_scanned_page_keeps_the_original_image(tmp_path: Path) -> None:
    pdf = pymupdf.open()
    scan = create_jpeg()
    page = pdf.new_page()
    page.insert_image(page.rect, stream=scan, keep_proportion=False)

    docx = convert(pdf, tmp_path)

    images = [part.blob for part in docx.part.package.iter_parts() if part.partname.startswith("/word/media/")]
    assert images == [scan]


def test_searchable_scan_becomes_editable_text(tmp_path: Path) -> None:
    pdf = pymupdf.open()
    page = pdf.new_page()
    page.insert_image(page.rect, stream=create_jpeg(), keep_proportion=False)
    page.insert_text((72, 100), "Texto reconhecido por OCR na digitalização", render_mode=3)

    docx = convert(pdf, tmp_path)

    assert "Texto reconhecido por OCR na digitalização" in read_text(docx)


@pytest.mark.parametrize("rotation", [90, 180, 270])
def test_page_with_rotation_flag_keeps_the_text(tmp_path: Path, rotation: int) -> None:
    pdf = pymupdf.open()
    write_justified_page(pdf).set_rotation(rotation)

    docx = convert(pdf, tmp_path)

    assert read_text(docx).split() == (SENTENCE * 6).split()
    assert docx.sections[0].page_height > docx.sections[0].page_width


def test_failed_page_is_kept_as_image_instead_of_disappearing(tmp_path: Path, monkeypatch) -> None:
    pdf = pymupdf.open()
    for number in range(3):
        pdf.new_page().insert_text((72, 100), f"Conteúdo da folha {number}")

    original = DocumentPage.parse_section

    def fail_on_second_page(self, **settings):
        if self.page_engine.number == 1:
            raise IndexError("list index out of range")

        return original(self, **settings)

    monkeypatch.setattr(DocumentPage, "parse_section", fail_on_second_page)
    docx = convert(pdf, tmp_path)

    assert len(docx.inline_shapes) == 1
    assert "folha 0" in read_text(docx)
    assert "folha 2" in read_text(docx)
    assert len(docx.sections) == 3


def test_page_that_loses_words_is_kept_as_image(tmp_path: Path, monkeypatch) -> None:
    pdf = pymupdf.open()
    write_justified_page(pdf)
    monkeypatch.setattr(pdf_to_docx_service.PageDocument, "read_text", lambda self: "")

    assert len(convert(pdf, tmp_path).inline_shapes) == 1


def test_control_characters_do_not_break_the_document(tmp_path: Path) -> None:
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 100), "antes\x01\x0b\x1fdepois", fontname="helv")

    text = read_text(convert(pdf, tmp_path))

    assert "antes" in text
    assert "depois" in text


def test_simultaneous_conversions_do_not_mix_page_rotation(tmp_path: Path) -> None:
    sources = []
    for index in range(4):
        pdf = pymupdf.open()
        for _ in range(3):
            write_justified_page(pdf, repetitions=3).set_rotation(90 * index)
        source = tmp_path / f"arquivo{index}.pdf"
        pdf.ez_save(source)
        pdf.close()
        sources.append(source)

    def convert_source(source: Path) -> str:
        target = source.with_suffix(".docx")
        convert_pdf_docx(source, target)
        return read_text(Document(target))

    with ThreadPoolExecutor(max_workers=4) as executor:
        texts = list(executor.map(convert_source, sources))

    assert all(text.split() == (SENTENCE * 9).split() for text in texts)


@pytest.mark.parametrize("content", [b"", b"%PDF-1.7\nlixo", b"PK\x03\x04 isto nao e PDF"])
def test_unreadable_pdf_has_clear_message(tmp_path: Path, content: bytes) -> None:
    source = tmp_path / "ruim.pdf"
    source.write_bytes(content)

    with pytest.raises(ValueError, match="corrompido"):
        convert_pdf_docx(source, tmp_path / "saida.docx")


def test_protected_pdf_points_to_the_unlock_tool(tmp_path: Path) -> None:
    pdf = pymupdf.open()
    pdf.new_page().insert_text((72, 72), "segredo")
    source = tmp_path / "senha.pdf"
    pdf.save(source, encryption=pymupdf.PDF_ENCRYPT_AES_256, owner_pw="a", user_pw="b")

    with pytest.raises(ValueError, match="Desbloquear PDF"):
        convert_pdf_docx(source, tmp_path / "saida.docx")
