from collections.abc import Iterator, Sequence
from dataclasses import dataclass
from os import PathLike

from docx import Document
from docx.opc.constants import RELATIONSHIP_TYPE
from docx.oxml import parse_xml
from docx.oxml.ns import qn

from Blueprints.services.convertions_services.documents.docx_numbering import DocxNumbering


IGNORED_TAGS = {
    qn("w:del"),
    qn("w:moveFrom"),
    qn("w:pPr"),
    qn("w:rPr"),
    qn("w:instrText"),
    "{http://schemas.openxmlformats.org/markup-compatibility/2006}Fallback",
}
LINE_BREAK_TAGS = {qn("w:br"), qn("w:cr")}
CONTAINER_TAGS = {qn("w:sdt"), qn("w:sdtContent"), qn("w:ins"), qn("w:moveTo"), qn("w:customXml")}
NOTE_MARKS = {qn("w:footnoteReference"): "", qn("w:endnoteReference"): "f"}
NOTE_PARTS = (
    (RELATIONSHIP_TYPE.FOOTNOTES, "w:footnote", ""),
    (RELATIONSHIP_TYPE.ENDNOTES, "w:endnote", "f"),
)
SEPARATOR_NOTE_TYPES = {"separator", "continuationSeparator", "continuationNotice"}


@dataclass(frozen=True)
class DocxTable:
    rows: Sequence[Sequence[str]]


class DocxContent:
    def __init__(self, input_path: str | PathLike[str]) -> None:
        try:
            self._document = Document(input_path)
            self._body = self._document.element.body
            self._numbering = DocxNumbering(self._document)
        except Exception as exc:
            raise ValueError("Arquivo Office invalido.") from exc

    def iter_blocks(self) -> Iterator[str | DocxTable]:
        yield from self._iter_container_blocks(self._body)

        for relationship_type, note_tag, mark_prefix in NOTE_PARTS:
            yield from self._iter_notes(relationship_type, note_tag, mark_prefix)

    def _iter_container_blocks(self, container) -> Iterator[str | DocxTable]:
        for element in container:
            if element.tag == qn("w:p"):
                yield self._get_paragraph_text(element)
            elif element.tag == qn("w:tbl"):
                yield DocxTable([self._get_row_values(row) for row in iter_nested(element, qn("w:tr"))])
            elif element.tag in CONTAINER_TAGS:
                yield from self._iter_container_blocks(element)

    def _get_paragraph_text(self, paragraph) -> str:
        return self._numbering.get_label(paragraph) + "".join(iter_text(paragraph))

    def _get_row_values(self, row) -> list[str]:
        values = []

        for cell in iter_nested(row, qn("w:tc")):
            is_continuation = is_vertical_continuation(cell)
            values.append("" if is_continuation else self._get_cell_text(cell))
            values.extend([""] * (get_column_span(cell) - 1))

        return values

    def _get_cell_text(self, cell) -> str:
        lines = []

        for block in self._iter_container_blocks(cell):
            if isinstance(block, DocxTable):
                lines.extend("\t".join(row) for row in block.rows)
            else:
                lines.append(block)

        return "\n".join(lines).strip()

    def _iter_notes(self, relationship_type: str, note_tag: str, mark_prefix: str) -> Iterator[str]:
        for relationship in self._document.part.rels.values():
            if relationship.reltype != relationship_type or relationship.is_external:
                continue

            for note in parse_xml(relationship.target_part.blob).iterfind(qn(note_tag)):
                if note.get(qn("w:type")) in SEPARATOR_NOTE_TYPES:
                    continue

                text = self._get_cell_text(note)
                yield f"[{mark_prefix}{note.get(qn('w:id'))}] {text}"


def iter_nested(container, tag: str) -> Iterator:
    for element in container:
        if element.tag == tag:
            yield element
        elif element.tag in CONTAINER_TAGS:
            yield from iter_nested(element, tag)


def iter_text(element) -> Iterator[str]:
    for child in element:
        if child.tag in IGNORED_TAGS or not isinstance(child.tag, str):
            continue

        if child.tag == qn("w:t"):
            yield child.text or ""
        elif child.tag == qn("w:tab"):
            yield "\t"
        elif child.tag in LINE_BREAK_TAGS:
            yield "\n"
        elif child.tag == qn("w:noBreakHyphen"):
            yield "-"
        elif child.tag in NOTE_MARKS:
            yield f"[{NOTE_MARKS[child.tag]}{child.get(qn('w:id'))}]"
        else:
            yield from iter_text(child)

            if child.tag == qn("w:p"):
                yield "\n"


def is_vertical_continuation(cell) -> bool:
    merge = cell.find(f"{qn('w:tcPr')}/{qn('w:vMerge')}")

    return merge is not None and merge.get(qn("w:val"), "continue") == "continue"


def get_column_span(cell) -> int:
    span = cell.find(f"{qn('w:tcPr')}/{qn('w:gridSpan')}")

    return int(span.get(qn("w:val"), "1")) if span is not None else 1
