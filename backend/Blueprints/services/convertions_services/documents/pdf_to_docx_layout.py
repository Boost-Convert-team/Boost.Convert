import logging
import re
from dataclasses import dataclass
from threading import Lock
from xml.sax.saxutils import escape, quoteattr

import pymupdf
from docx.document import Document
from docx.enum.section import WD_SECTION
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import OxmlElement, parse_xml
from docx.oxml.ns import qn
from docx.section import Section as DocxSection
from docx.shared import Pt
from docx.text.paragraph import Paragraph
from docx.text.run import Run
from pdf2docx import Converter
from pdf2docx.common import docx as library_docx
from pdf2docx.common.Collection import Collection
from pdf2docx.common.docx import set_columns
from pdf2docx.common.Element import Element
from pdf2docx.common.share import TextAlignment
from pdf2docx.font.Fonts import Font, Fonts
from pdf2docx.layout.Column import Column
from pdf2docx.layout.Section import Section
from pdf2docx.page.Page import Page
from pdf2docx.page.RawPageFitz import RawPageFitz
from pdf2docx.shape.Shape import Hyperlink
from pdf2docx.text.Line import Line
from pdf2docx.text.Lines import Lines
from pdf2docx.text.TextBlock import TextBlock
from pdf2docx.text.TextSpan import TextSpan

from Blueprints.services.convertions_services.documents.pdf_to_common import (
    remove_illegal_xml_characters,
)
from Blueprints.services.convertions_services.documents.pdf_to_docx_rules import (
    attach_horizontal_rules,
    insert_horizontal_rule,
)
from Blueprints.services.convertions_services.documents.pdf_to_docx_speedups import (
    install_pdf2docx_speedups,
)


HIDDEN_TEXT_TYPE = 3
MIN_OCR_CHARACTERS = 20
FULL_PAGE_IMAGE_RATIO = 0.7
SMALL_IMAGE_RATIO = 0.2
SIDE_MARGIN_RATIO = 0.15
MIN_COLUMN_LINES = 5
MIN_COLUMN_FILL = 0.55
COLUMN_GAP_STEP = 3
MIN_PARAGRAPH_INDENT = 10
SHORT_ROW_RATIO = 0.9
RIGHT_MARGIN_SLACK = 2.5
MIN_BOTTOM_MARGIN = 18
SUPERSCRIPT_FLAG = 1
SUPERSCRIPT_SCALE = 0.65
JUSTIFIED_EDGE_TOLERANCE = 3
LEFT_EDGE_TOLERANCE = 1.5
LIST_MARKER = re.compile(
    r"^\s*(?:[•▪●◦–—-]\s|\(?(?:\d{1,3}|[a-zA-Z]|[ivxlcdmIVXLCDM]{1,7})[).]\s|"
    r"[IVXLCDM]{1,7}\s?[–—-]\s|\d{1,3}(?:\.\d{1,3})+\.?\s|§|Art\.\s)"
)
SENTENCE_ENDINGS = (".", ";", ":", "?", "!", "”", '"')
FONT_FAMILIES = {
    "ARIAL": "Arial",
    "HELVETICA": "Arial",
    "TIMES": "Times New Roman",
    "TIMESNEWROMAN": "Times New Roman",
    "COURIER": "Courier New",
    "COURIERNEW": "Courier New",
}

TEXT_TAG = qn("w:t")
PARAGRAPH_TAG = qn("w:p")
TAB_TAG = qn("w:tab")
BREAK_TAG = qn("w:br")
ROTATED_TEXT_ID_START = 100000
TEXT_BOX_TEMPLATE = """
<mc:AlternateContent
  xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006"
  xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main"
  xmlns:wp="http://schemas.openxmlformats.org/drawingml/2006/wordprocessingDrawing"
  xmlns:a="http://schemas.openxmlformats.org/drawingml/2006/main"
  xmlns:wps="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
<mc:Choice Requires="wps"><w:drawing>
<wp:anchor distT="0" distB="0" distL="0" distR="0" simplePos="0" relativeHeight="{shape_id}" behindDoc="0" locked="0" layoutInCell="1" allowOverlap="1">
<wp:simplePos x="0" y="0"/>
<wp:positionH relativeFrom="page"><wp:posOffset>{left}</wp:posOffset></wp:positionH>
<wp:positionV relativeFrom="page"><wp:posOffset>{top}</wp:posOffset></wp:positionV>
<wp:extent cx="{width}" cy="{height}"/><wp:effectExtent l="0" t="0" r="0" b="0"/><wp:wrapNone/>
<wp:docPr id="{shape_id}" name="Texto lateral {shape_id}"/><wp:cNvGraphicFramePr/>
<a:graphic><a:graphicData uri="http://schemas.microsoft.com/office/word/2010/wordprocessingShape">
<wps:wsp><wps:cNvSpPr txBox="1"/>
<wps:spPr><a:xfrm><a:off x="0" y="0"/><a:ext cx="{width}" cy="{height}"/></a:xfrm><a:prstGeom prst="rect"><a:avLst/></a:prstGeom><a:noFill/><a:ln><a:noFill/></a:ln></wps:spPr>
<wps:txbx><w:txbxContent><w:p>
<w:pPr><w:spacing w:before="0" w:after="0" w:line="240" w:lineRule="auto"/></w:pPr>
<w:r><w:rPr><w:rFonts w:ascii={font} w:hAnsi={font} w:cs={font}/><w:color w:val="{color}"/><w:sz w:val="{half_points}"/></w:rPr><w:t xml:space="preserve">{text}</w:t></w:r>
</w:p></w:txbxContent></wps:txbx>
<wps:bodyPr rot="0" vert="{direction}" wrap="square" lIns="0" tIns="0" rIns="0" bIns="0" anchor="t"><a:noAutofit/></wps:bodyPr>
</wps:wsp></a:graphicData></a:graphic>
</wp:anchor></w:drawing></mc:Choice>
</mc:AlternateContent>
""".strip()

library_lock = Lock()
original_split_by_text = Lines.split_vertically_by_text
original_text_block_make_docx = TextBlock.make_docx
original_set_text_format = TextSpan._set_text_format
original_parse_alignment = TextBlock._parse_alignment


@dataclass(frozen=True)
class RotatedText:
    text: str
    bbox: tuple[float, float, float, float]
    size: float
    font: str
    color: int
    reads_upwards: bool


class IgnoreLibraryRecords(logging.Filter):
    def filter(self, record: logging.LogRecord) -> bool:
        return "pdf2docx" not in record.pathname


def split_paragraphs(self, line_break_free_space_ratio: float, new_paragraph_free_space_ratio: float):
    groups = original_split_by_text(
        self,
        line_break_free_space_ratio,
        new_paragraph_free_space_ratio,
    )

    return [paragraph for group in groups for paragraph in split_at_paragraph_starts(group)]


def split_at_paragraph_starts(lines: Lines | Collection) -> list[Lines]:
    rows = Lines(list(lines)).group_by_physical_rows()
    if len(rows) < 2:
        return [Lines(list(lines))]

    for row in rows:
        row.sort_in_line_order()

    left = min(row[0].bbox.x0 for row in rows)
    right = max(row[-1].bbox.x1 for row in rows)
    paragraphs = [Lines(list(rows[0]))]

    for index in range(1, len(rows)):
        next_row = rows[index + 1] if index + 1 < len(rows) else None
        if starts_paragraph(rows[index - 1], rows[index], next_row, left, right):
            paragraphs.append(Lines())

        paragraphs[-1].extend(rows[index])

    return paragraphs


def starts_paragraph(previous_row, row, next_row, left: float, right: float) -> bool:
    previous_text = previous_row[-1].text.rstrip()
    previous_is_short = previous_row[-1].bbox.x1 - left < SHORT_ROW_RATIO * (right - left)
    ends_sentence = previous_text.endswith(SENTENCE_ENDINGS)

    if LIST_MARKER.match(row[0].raw_text) and (previous_is_short or ends_sentence):
        return True

    if next_row is None or not ends_sentence:
        return False

    indent = row[0].bbox.x0 - left
    return indent >= MIN_PARAGRAPH_INDENT and next_row[0].bbox.x0 - left < 1


def parse_alignment(self, bbox, text_direction_param: tuple, *thresholds: float) -> TextAlignment:
    alignment = original_parse_alignment(self, bbox, text_direction_param, *thresholds)
    if alignment in (TextAlignment.LEFT, TextAlignment.NONE) and self.is_horizontal_text:
        rows = self.lines.group_by_physical_rows()
        if is_justified(rows, bbox):
            self.first_line_space = rows[0][0].bbox.x0 - rows[1][0].bbox.x0
            alignment = TextAlignment.JUSTIFY

    if alignment == TextAlignment.JUSTIFY and self.right_space <= 2 * RIGHT_MARGIN_SLACK:
        self.right_space = 0

    return alignment


def is_justified(rows: list, bbox) -> bool:
    if len(rows) < 2 or any(len(row) > 1 and has_wide_gap(row) for row in rows):
        return False

    left_edges = [row[0].bbox.x0 for row in rows[1:]]
    right_edges = [row[-1].bbox.x1 for row in rows[:-1]]
    if max(left_edges) - min(left_edges) > LEFT_EDGE_TOLERANCE:
        return False

    block_right = max(row[-1].bbox.x1 for row in rows)
    return (
        max(right_edges) - min(right_edges) <= JUSTIFIED_EDGE_TOLERANCE
        and block_right - min(right_edges) <= JUSTIFIED_EDGE_TOLERANCE
        and bbox[2] - min(right_edges) <= 2 * JUSTIFIED_EDGE_TOLERANCE
    )


def has_wide_gap(row) -> bool:
    return any(
        line.bbox.x0 - previous.bbox.x1 >= 5
        for previous, line in zip(row, list(row)[1:])
    )


def make_text_block_docx(self, paragraph: Paragraph) -> Paragraph:
    for rule in getattr(self, "horizontal_rules", []):
        insert_horizontal_rule(paragraph, rule)

    return original_text_block_make_docx(self, paragraph)


def set_text_format(self, run: Run) -> None:
    original_set_text_format(self, run)

    if self.flags & SUPERSCRIPT_FLAG:
        run.font.superscript = True


def add_hyperlink(paragraph: Paragraph, url: str, text: str) -> Run:
    run = paragraph.add_run(text)
    relationship_id = paragraph.part.relate_to(url, RELATIONSHIP_TYPE.HYPERLINK, is_external=True)
    hyperlink = OxmlElement("w:hyperlink")
    hyperlink.set(qn("r:id"), relationship_id)
    hyperlink.set(qn("w:history"), "1")
    run._r.addprevious(hyperlink)
    hyperlink.append(run._r)

    return run


def join_words_between_lines(self, delete_end_line_hyphen: bool) -> None:
    lines = self._instances

    for line, next_line in zip(lines, lines[1:]):
        last_span = line.spans[-1]
        first_span = next_line.spans[0]
        if not isinstance(last_span, TextSpan) or not isinstance(first_span, TextSpan):
            continue

        if not last_span.chars or not first_span.chars:
            continue

        last_character = last_span.chars[-1].c
        first_character = first_span.chars[0].c
        if needs_space_between(last_character, first_character):
            last_span.chars[-1].c = f"{last_character} "


def needs_space_between(last_character: str, first_character: str) -> bool:
    if not last_character or not first_character:
        return False

    if last_character.isspace() or first_character.isspace() or last_character in "-‐\xad":
        return False

    return not is_ideograph(last_character) and not is_ideograph(first_character)


def is_ideograph(character: str) -> bool:
    return "\u2e80" <= character[0] <= "\u9fff" or "\uac00" <= character[0] <= "\ud7af"


class ColumnSection(Section):
    def make_docx(self, doc: "PageDocument") -> None:
        widths = [column.bbox[2] - column.bbox[0] for column in self]
        set_columns(doc.sections[-1], widths, self.space)
        self[0].make_docx(doc)

        for column in list(self)[1:]:
            elements_before = len(doc.body)
            column.make_docx(doc)
            doc.insert_column_break(elements_before - 1)


class DocumentPage(RawPageFitz):
    def __init__(self, page_engine: pymupdf.Page) -> None:
        super().__init__(page_engine)
        self.is_searchable_scan = False
        self.rotated_texts: list[RotatedText] = []

    def _preprocess_text(self, **settings) -> list[dict]:
        hidden_characters, visible_characters = self.count_characters()
        self.is_searchable_scan = (
            hidden_characters >= MIN_OCR_CHARACTERS
            and hidden_characters > visible_characters
            and self.get_image_coverage() >= FULL_PAGE_IMAGE_RATIO
        )

        if hidden_characters and not self.is_searchable_scan:
            blocks = super()._preprocess_text(**settings)
        else:
            blocks = self.page_engine.get_text(
                "rawdict",
                flags=pymupdf.TEXT_MEDIABOX_CLIP | pymupdf.TEXT_CID_FOR_UNKNOWN_UNICODE,
            )["blocks"]

        for block in blocks:
            for line in block["lines"]:
                normalize_line_spaces(line)

        return blocks

    def count_characters(self) -> tuple[int, int]:
        hidden = 0
        visible = 0

        for span in self.page_engine.get_texttrace():
            if span["type"] == HIDDEN_TEXT_TYPE:
                hidden += len(span["chars"])
            else:
                visible += len(span["chars"])

        return hidden, visible

    def get_image_coverage(self) -> float:
        page_area = self.page_engine.rect.get_area()
        image_area = sum(self.get_visible_area(image["bbox"]) for image in self.page_engine.get_image_info())
        return image_area / page_area if page_area else 0

    def get_visible_area(self, bbox) -> float:
        rect = pymupdf.Rect(bbox) & self.page_engine.rect
        return 0 if rect.is_empty else rect.get_area()

    def _preprocess_images(self, **settings) -> list[dict]:
        images = super()._preprocess_images(**settings)
        if not self.is_searchable_scan:
            return images

        page_area = self.page_engine.rect.get_area()
        areas = [pymupdf.Rect(image["bbox"]).get_area() / page_area for image in images]
        if max(areas, default=0) < FULL_PAGE_IMAGE_RATIO:
            return []

        return [image for image, area in zip(images, areas) if area < SMALL_IMAGE_RATIO]

    def clean_up(self, **settings):
        self.extract_rotated_texts()
        return super().clean_up(**settings)

    def extract_rotated_texts(self) -> None:
        lines = [line for block in self.blocks for line in block.lines if not line.white_space_only]
        horizontal_lines = [line for line in lines if line.dir[0] > 0.999]
        candidates = [line for line in lines if abs(line.dir[1]) > 0.999]

        for line in candidates:
            if line.dir[1] < 0 and not self.is_side_stamp(line, horizontal_lines):
                continue

            self.rotated_texts.append(read_rotated_text(line))
            line.update_bbox((0, 0, 0, 0))

    def is_side_stamp(self, line: Line, horizontal_lines: list[Line]) -> bool:
        box = line.bbox
        margin = self.width * SIDE_MARGIN_RATIO
        on_left = box.x1 <= margin
        on_right = box.x0 >= self.width - margin
        if not on_left and not on_right:
            return False

        if any(self.is_beyond(shape.bbox, box, on_left) for shape in self.shapes):
            return False

        return not any(
            other.bbox.y0 < box.y1
            and other.bbox.y1 > box.y0
            and (other.bbox.x0 < box.x1 if on_left else other.bbox.x1 > box.x0)
            for other in horizontal_lines
        )

    @staticmethod
    def is_beyond(shape_box, box, on_left: bool) -> bool:
        overlaps_height = shape_box.y0 < box.y1 and shape_box.y1 > box.y0
        return overlaps_height and (shape_box.x0 < box.x0 if on_left else shape_box.x1 > box.x1)

    def process_font(self, fonts: Fonts) -> None:
        super().process_font(fonts)

        for line in self.blocks:
            for span in line.spans:
                if not isinstance(span, TextSpan):
                    continue

                if not fonts.get(span.font):
                    span.font = get_font_family(span.font)
                if span.flags & SUPERSCRIPT_FLAG:
                    span.size /= SUPERSCRIPT_SCALE

    def calculate_margin(self, **settings) -> tuple[float, float, float, float]:
        left, right, top, bottom = super().calculate_margin(**settings)

        return (
            left,
            max(right - RIGHT_MARGIN_SLACK, 0),
            top,
            min(bottom, MIN_BOTTOM_MARGIN),
        )

    def parse_section(self, **settings) -> list[Section]:
        band = self.find_two_column_band()
        if band is None:
            sections = super().parse_section(**settings) or []
            return [as_column_section(section) for section in sections]

        return self.create_sections_around(*band)

    def find_two_column_band(self) -> tuple[float, float, float] | None:
        elements = [*self.blocks, *(shape for shape in self.shapes if not isinstance(shape, Hyperlink))]
        lines = [line for line in self.blocks if isinstance(line, Line) and line.raw_text.strip()]
        if len(lines) < 2 * MIN_COLUMN_LINES:
            return None

        best_band = None
        best_count = 0
        start = int(self.width * 0.35)
        end = int(self.width * 0.65)

        for gap in range(start, end, COLUMN_GAP_STEP):
            crossings = sorted(
                (element.bbox.y0, element.bbox.y1)
                for element in elements
                if element.bbox.x0 < gap < element.bbox.x1
            )

            for top, bottom in get_free_bands(crossings, self.height):
                inside = [line for line in lines if line.bbox.y0 >= top and line.bbox.y1 <= bottom]
                if len(inside) > best_count and has_two_text_columns(inside, gap):
                    best_count = len(inside)
                    best_band = (get_center_of_gap(inside, gap), top, bottom)

        return best_band

    def create_sections_around(self, gap: float, top: float, bottom: float) -> list[Section]:
        left, position, right, _ = self.working_bbox
        elements = [*self.blocks, *self.shapes]
        above = [element for element in elements if element.bbox.y1 <= top + 1]
        below = [element for element in elements if element.bbox.y0 >= bottom - 1]
        placed = {id(element) for element in (*above, *below)}
        middle = [element for element in elements if id(element) not in placed]
        sections = []

        for group, limits in (
            (above, [(left, right)]),
            (middle, [(left, gap), (gap, right)]),
            (below, [(left, right)]),
        ):
            if not group:
                continue

            section = create_section(group, limits, position)
            position = section[-1].bbox[3]
            sections.append(section)

        return sections


class EditablePage(Page):
    rotated_texts: list[RotatedText] = []

    def make_docx(self, doc: "PageDocument") -> None:
        section = doc.start_page_section()
        section.page_width = Pt(self.width)
        section.page_height = Pt(self.height)

        left, right, top, bottom = self.margin
        section.left_margin = Pt(left)
        section.right_margin = Pt(right)
        section.top_margin = Pt(top)
        section.bottom_margin = Pt(bottom)

        if self.sections:
            self.sections.make_docx(doc)
        else:
            self.add_loose_images(doc)

        for index, rotated_text in enumerate(self.rotated_texts):
            shape_id = ROTATED_TEXT_ID_START + self.id * 100 + index
            get_anchor_paragraph(doc).add_run()._r.append(create_text_box(rotated_text, shape_id))

    def add_loose_images(self, doc: "PageDocument") -> None:
        for image in self.float_images:
            image.make_docx(get_anchor_paragraph(doc))


class PageDocument:
    def __init__(self, document: Document, is_first_page: bool) -> None:
        self.document = document
        self.is_first_page = is_first_page
        self.start = 0

    def __getattr__(self, name: str):
        return getattr(self.document, name)

    @property
    def body(self):
        return self.document._body._element

    @property
    def sections(self) -> list:
        return [DocxSection(self.body.sectPr, self.document.part)]

    @property
    def paragraphs(self) -> list[Paragraph]:
        return [
            Paragraph(element, self.document._body)
            for element in self.body[self.start :]
            if element.tag == PARAGRAPH_TAG
        ]

    def insert_column_break(self, position: int) -> None:
        paragraph = self.body[position]
        if paragraph.tag != PARAGRAPH_TAG:
            paragraph = OxmlElement("w:p")
            self.body.insert(position, paragraph)

        run = OxmlElement("w:r")
        column_break = OxmlElement("w:br")
        column_break.set(qn("w:type"), "column")
        run.append(column_break)
        paragraph.insert(1 if paragraph.pPr is not None else 0, run)

    def read_text(self) -> str:
        return "".join(
            node.text or "" if node.tag == TEXT_TAG else " "
            for element in self.body[self.start :]
            for node in element.iter(TEXT_TAG, PARAGRAPH_TAG, TAB_TAG, BREAK_TAG)
        )

    def start_page_section(self):
        section = self.sections[0] if self.is_first_page else self.document.add_section(WD_SECTION.NEW_PAGE)
        self.start = len(self.body) - 1
        return section


class DocumentConverter(Converter):
    def __init__(self, pdf_document: pymupdf.Document) -> None:
        self.filename_pdf = ""
        self.password = ""
        self._fitz_doc = pdf_document
        self.fonts = extract_fonts(pdf_document)
        self.settings = self.default_settings

    def parse_page(self, page_index: int) -> EditablePage:
        page = EditablePage(id=page_index, skip_parsing=False)
        raw_page = DocumentPage(self._fitz_doc[page_index])

        try:
            raw_page.restore(**self.settings)
        finally:
            Element.set_rotation_matrix(pymupdf.Matrix(1, 1))

        raw_page.clean_up(**self.settings)
        raw_page.process_font(self.fonts)

        page.width = raw_page.width
        page.height = raw_page.height
        page.rotated_texts = raw_page.rotated_texts
        page.float_images.extend(raw_page.blocks.floating_image_blocks)
        page.margin = raw_page.margin = raw_page.calculate_margin(**self.settings)
        page.sections.extend(raw_page.parse_section(**self.settings))
        page.parse(**self.settings)

        for section in page.sections:
            for column in section:
                attach_horizontal_rules(column)

        return page


def get_anchor_paragraph(doc: PageDocument) -> Paragraph:
    paragraphs = doc.paragraphs
    return paragraphs[0] if paragraphs else doc.add_paragraph()


def create_text_box(rotated_text: RotatedText, shape_id: int):
    left, top, right, bottom = rotated_text.bbox
    slack = rotated_text.size
    offset = -slack if rotated_text.reads_upwards else 0
    text = escape(remove_illegal_xml_characters(rotated_text.text))
    font = quoteattr(rotated_text.font)

    return parse_xml(
        TEXT_BOX_TEMPLATE.format(
            shape_id=shape_id,
            left=Pt(max(left, 0)),
            top=Pt(max(top + offset, 0)),
            width=Pt(right - left + 2),
            height=Pt(bottom - top + slack),
            direction="vert270" if rotated_text.reads_upwards else "vert",
            font=font,
            color=f"{rotated_text.color:06X}",
            half_points=max(2, round(rotated_text.size * 2)),
            text=text,
        )
    )


def normalize_line_spaces(line: dict) -> None:
    characters = [
        (index, character)
        for index, span in enumerate(line["spans"])
        for character in span["chars"]
    ]
    kept = drop_redundant_spaces(characters)

    while kept and kept[-1][1]["c"].isspace():
        kept.pop()

    spans: list[dict] = []
    for index, span in enumerate(line["spans"]):
        span_characters = [character for position, character in kept if position == index]
        if not span_characters:
            continue

        is_blank = not "".join(character["c"] for character in span_characters).strip()
        if is_blank and spans:
            spans[-1]["chars"].extend(span_characters)
        else:
            spans.append({**span, "chars": span_characters})

    for span in spans:
        fit_span_width(span)

    line["spans"] = spans


def drop_redundant_spaces(characters: list[tuple[int, dict]]) -> list[tuple[int, dict]]:
    kept: list[tuple[int, dict]] = []

    for position, (index, character) in enumerate(characters):
        if character["c"] == " " and character.get("synthetic"):
            next_character = characters[position + 1][1]["c"] if position + 1 < len(characters) else " "
            previous_character = kept[-1][1]["c"] if kept else " "
            if next_character == " " or previous_character == " ":
                continue

        kept.append((index, character))

    return kept


def fit_span_width(span: dict) -> None:
    lefts, tops, rights, bottoms = zip(*(character["bbox"] for character in span["chars"]))
    span["bbox"] = (min(lefts), min(tops), max(rights), max(bottoms))


def extract_fonts(document: pymupdf.Document) -> Fonts:
    fonts = [font for font in Fonts.extract(document) if font.name]

    return Fonts(
        [
            Font(
                descriptor=font.descriptor,
                name=font.name if font.line_height else get_font_family(font.name),
                line_height=font.line_height,
            )
            for font in fonts
        ]
    )


def get_font_family(name: str) -> str:
    base_name = re.split(r"[-,]", name.split("+")[-1])[0]
    base_name = re.sub(r"(?:\s?(?:Bold|Italic|Regular|Oblique))+$", "", base_name)
    base_name = re.sub(r"(?:PSMT|PS|MT)$", "", base_name)
    known_family = FONT_FAMILIES.get(base_name.replace(" ", "").upper())
    if known_family:
        return known_family

    return re.sub(r"(?<=[a-z])(?=[A-Z])", " ", base_name) or name


def read_rotated_text(line: Line) -> RotatedText:
    span = max(line.spans, key=lambda item: len(item.text))

    return RotatedText(
        text=line.raw_text.strip(),
        bbox=tuple(line.bbox),
        size=span.size,
        font=get_font_family(span.font),
        color=span.color,
        reads_upwards=line.dir[1] < 0,
    )


def as_column_section(section: Section) -> ColumnSection:
    column_section = ColumnSection(space=section.space, columns=list(section))
    column_section.before_space = section.before_space
    return column_section


def get_free_bands(crossings: list[tuple[float, float]], height: float) -> list[tuple[float, float]]:
    bands = []
    position = 0.0

    for top, bottom in crossings:
        if top > position:
            bands.append((position, top))
        position = max(position, bottom)

    if position < height:
        bands.append((position, height))

    return bands


def has_two_text_columns(lines: list[Line], gap: float) -> bool:
    left_lines = [line for line in lines if line.bbox.x1 <= gap]
    right_lines = [line for line in lines if line.bbox.x0 >= gap]

    return is_text_column(left_lines) and is_text_column(right_lines)


def is_text_column(lines: list[Line]) -> bool:
    if len(lines) < MIN_COLUMN_LINES:
        return False

    width = max(line.bbox.x1 for line in lines) - min(line.bbox.x0 for line in lines)
    filled = sum(line.bbox.width for line in lines) / len(lines)
    return bool(width) and filled / width >= MIN_COLUMN_FILL and average_words(lines) >= 3


def average_words(lines: list[Line]) -> float:
    return sum(len(line.raw_text.split()) for line in lines) / len(lines)


def get_center_of_gap(lines: list[Line], gap: float) -> float:
    left_edge = max(line.bbox.x1 for line in lines if line.bbox.x1 <= gap)
    right_edge = min(line.bbox.x0 for line in lines if line.bbox.x0 >= gap)
    return (left_edge + right_edge) / 2


def create_section(elements: list, limits: list[tuple[float, float]], position: float) -> ColumnSection:
    columns = []
    for left, right in limits:
        members = [element for element in elements if left - 1 <= (element.bbox.x0 + element.bbox.x1) / 2 <= right + 1]
        group = Collection(members)
        top = group.bbox.y0 if members else position
        bottom = group.bbox.y1 if members else position
        column = Column().update_bbox((left, top, right, bottom))
        column.add_elements(group)
        columns.append(column)

    section = ColumnSection(space=0, columns=columns)
    section.before_space = round(max(columns[0].bbox[1] - position, 0), 1)
    return section


def install_layout_rules() -> None:
    install_pdf2docx_speedups()
    logging.getLogger().addFilter(IgnoreLibraryRecords())
    Lines.split_vertically_by_text = split_paragraphs
    TextBlock._parse_alignment = parse_alignment
    TextBlock.make_docx = make_text_block_docx
    TextSpan._set_text_format = set_text_format
    library_docx.add_hyperlink = add_hyperlink
    Lines.adjust_last_word = join_words_between_lines


install_layout_rules()
