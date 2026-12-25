import re
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field

import pymupdf

from Blueprints.services.convertions_services.documents.pdf_to_common import (
    ensure_extractable_text,
    straighten_page,
)
from Blueprints.services.convertions_services.documents.pdf_to_text_layout import (
    CELL_SEPARATOR,
    PageText,
    Row,
    clean_word,
    find_two_column_band,
    group_rows,
    read_page_text,
    read_segments,
)


MIN_TABLE_ROWS = 2
MIN_BORDERLESS_ROWS = 3
MIN_TABLE_COLUMNS = 2
MAX_BORDERLESS_ROW_GAP = 2.5
SAME_EDGE_TOLERANCE = 8
MAX_CONTINUATION_TOP_RATIO = 0.25
MIN_RULING_LINES = 3

TableRow = list[str]


@dataclass
class PdfTable:
    page_number: int
    last_page_number: int
    rows: list[TableRow]
    left: float
    right: float
    top: float
    page_height: float

    @property
    def column_count(self) -> int:
        return len(self.rows[0])


@dataclass
class PdfContent:
    tables: list[PdfTable] = field(default_factory=list)
    text_lines: list[tuple[int, str]] = field(default_factory=list)


def read_pdf_content(document: pymupdf.Document) -> PdfContent:
    content = PdfContent()
    has_text = False

    for page in document:
        page_text = read_page_text(page)
        has_text = has_text or page_text.has_text
        content.text_lines.extend(
            (page.number + 1, line)
            for line in page_text.get_lines()
            if line
        )

        for table in find_page_tables(page, page_text):
            append_table(content.tables, table)

    ensure_extractable_text(document, has_text)
    return content


def find_page_tables(page: pymupdf.Page, page_text: PageText) -> list[PdfTable]:
    if not page_text.has_text:
        return []

    if page.rotation:
        page.remove_rotation()

    ruled_tables = find_ruled_tables(page)
    boxes = [box for box, _ in ruled_tables]
    segments, _ = read_segments(page)
    loose_segments = [
        segment
        for segment in segments
        if not any(box.contains(pymupdf.Point(segment.x0, segment.center)) for box in boxes)
    ]

    borderless_tables = []
    if find_two_column_band(loose_segments, page.rect.width) is None:
        borderless_tables = find_borderless_tables(group_rows(loose_segments))

    tables = [
        PdfTable(
            page_number=page.number + 1,
            last_page_number=page.number + 1,
            rows=rows,
            left=box.x0,
            right=box.x1,
            top=box.y0,
            page_height=page.rect.height,
        )
        for box, rows in (*ruled_tables, *borderless_tables)
    ]

    return sorted(tables, key=lambda table: table.top)


def find_ruled_tables(page: pymupdf.Page) -> list[tuple[pymupdf.Rect, list[TableRow]]]:
    drawings = page.get_cdrawings()
    if sum(len(drawing.get("items", ())) for drawing in drawings) < MIN_RULING_LINES:
        return []

    tables = []
    for table in page.find_tables().tables:
        rows = clean_rows(table.extract())
        if is_table(rows, MIN_TABLE_ROWS):
            tables.append((pymupdf.Rect(table.bbox), rows))

    return tables


def clean_rows(rows: Iterable[Iterable[str | None]]) -> list[TableRow]:
    cleaned = [[clean_cell(cell) for cell in row] for row in rows]
    cleaned = [row for row in cleaned if any(row)]
    used_columns = [index for index, column in enumerate(zip(*cleaned)) if any(column)]

    return [[row[index] for index in used_columns] for row in cleaned]


def clean_cell(text: str | None) -> str:
    return " ".join(
        word
        for word in (clean_word(part) for part in re.split(r"\s+", text or ""))
        if word
    )


def is_table(rows: list[TableRow], min_rows: int) -> bool:
    return len(rows) >= min_rows and len(rows[0]) >= MIN_TABLE_COLUMNS


def find_borderless_tables(rows: list[Row]) -> list[tuple[pymupdf.Rect, list[TableRow]]]:
    tables = []

    for group in split_table_candidates(rows):
        columns = find_columns(group)
        cells = clean_rows([place_in_columns(row, columns) for row in group])
        if is_table(cells, MIN_BORDERLESS_ROWS):
            box = pymupdf.Rect(columns[0][0], group[0].top, columns[-1][1], group[-1].bottom)
            tables.append((box, cells))

    return tables


def split_table_candidates(rows: list[Row]) -> Iterator[list[Row]]:
    group: list[Row] = []

    for row in rows:
        is_far = bool(group) and row.top - group[-1].bottom > MAX_BORDERLESS_ROW_GAP * (row.bottom - row.top)
        candidate = [*group, row]
        if len(row.segments) >= MIN_TABLE_COLUMNS and not is_far and has_stable_columns(candidate):
            group = candidate
            continue

        if len(group) >= MIN_BORDERLESS_ROWS:
            yield group
        group = [row] if len(row.segments) >= MIN_TABLE_COLUMNS else []

    if len(group) >= MIN_BORDERLESS_ROWS:
        yield group


def has_stable_columns(rows: list[Row]) -> bool:
    return len(find_columns(rows)) >= max(len(row.segments) for row in rows)


def find_columns(rows: list[Row]) -> list[tuple[float, float]]:
    columns: list[tuple[float, float]] = []

    for left, right in sorted((segment.x0, segment.x1) for row in rows for segment in row.segments):
        if columns and left <= columns[-1][1]:
            columns[-1] = (columns[-1][0], max(columns[-1][1], right))
            continue

        columns.append((left, right))

    return columns


def place_in_columns(row: Row, columns: list[tuple[float, float]]) -> TableRow:
    return [
        CELL_SEPARATOR.join(
            segment.text
            for segment in row.segments
            if left <= segment.x0 <= right
        )
        for left, right in columns
    ]


def append_table(tables: list[PdfTable], table: PdfTable) -> None:
    previous = tables[-1] if tables else None
    if previous is None or not is_continuation(previous, table):
        tables.append(table)
        return

    repeats_header = table.rows[0] == previous.rows[0]
    previous.rows.extend(table.rows[1:] if repeats_header else table.rows)
    previous.last_page_number = table.page_number


def is_continuation(previous: PdfTable, table: PdfTable) -> bool:
    return (
        table.page_number == previous.last_page_number + 1
        and table.column_count == previous.column_count
        and table.top <= MAX_CONTINUATION_TOP_RATIO * table.page_height
        and abs(table.left - previous.left) <= SAME_EDGE_TOLERANCE
        and abs(table.right - previous.right) <= SAME_EDGE_TOLERANCE
    )
