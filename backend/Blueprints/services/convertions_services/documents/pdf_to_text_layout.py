import re
from collections.abc import Iterator, Sequence
from dataclasses import dataclass, field

import pymupdf

from Blueprints.services.convertions_services.documents.pdf_to_common import (
    TEXTLESS_PAGE_NOTICE,
    has_unreadable_text,
    straighten_page,
)


TEXT_FLAGS = pymupdf.TEXTFLAGS_WORDS & ~pymupdf.TEXT_PRESERVE_LIGATURES
WIDE_GAP_RATIO = 1.5
PARAGRAPH_GAP_RATIO = 1.2
SAME_ROW_OVERLAP = 0.5
MIN_COLUMN_ROWS = 5
MIN_COLUMN_FILL = 0.6
MIN_COLUMN_WORDS = 3
COLUMN_GAP_STEP = 4
CELL_SEPARATOR = "    "


@dataclass
class Segment:
    x0: float
    y0: float
    x1: float
    y1: float
    words: list[str]

    @property
    def height(self) -> float:
        return self.y1 - self.y0

    @property
    def center(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def text(self) -> str:
        return " ".join(self.words)


@dataclass
class Row:
    segments: list[Segment] = field(default_factory=list)

    @property
    def top(self) -> float:
        return min(segment.y0 for segment in self.segments)

    @property
    def bottom(self) -> float:
        return max(segment.y1 for segment in self.segments)

    @property
    def text(self) -> str:
        return CELL_SEPARATOR.join(segment.text for segment in self.segments)


@dataclass
class PageText:
    rows: list[Row]
    rotated_texts: list[str]
    notice: str = ""

    @property
    def has_text(self) -> bool:
        return bool(self.rows or self.rotated_texts)

    def get_lines(self) -> list[str]:
        lines = [*add_paragraph_breaks(self.rows)]
        if self.rotated_texts:
            lines.extend(["", *self.rotated_texts] if lines else self.rotated_texts)
        if self.notice:
            lines.append(self.notice)

        return lines


def read_page_text(page: pymupdf.Page) -> PageText:
    notice = TEXTLESS_PAGE_NOTICE.format(number=page.number + 1)
    if has_unreadable_text(page):
        return PageText(rows=[], rotated_texts=[], notice=notice)

    straighten_page(page)
    segments, rotated_texts = read_segments(page)
    has_images = not segments and not rotated_texts and bool(page.get_image_info())

    return PageText(
        rows=order_rows(segments, page.rect.width),
        rotated_texts=rotated_texts,
        notice=notice if has_images else "",
    )


def read_segments(page: pymupdf.Page) -> tuple[list[Segment], list[str]]:
    text_page = page.get_textpage(flags=TEXT_FLAGS)
    directions = {
        (block["number"], line_index): line["dir"]
        for block in text_page.extractDICT()["blocks"]
        for line_index, line in enumerate(block.get("lines", []))
    }
    segments: list[Segment] = []
    rotated: dict[tuple[int, int], list[str]] = {}
    previous_line = None

    for x0, y0, x1, y1, word, block, line, _ in text_page.extractWORDS():
        text = clean_word(word)
        if not text:
            continue

        if directions.get((block, line), (1, 0))[0] < 0.999:
            rotated.setdefault((block, line), []).append(text)
            continue

        last = segments[-1] if segments else None
        is_same_line = previous_line == (block, line) and last is not None
        if is_same_line and -last.height < x0 - last.x1 <= WIDE_GAP_RATIO * last.height:
            last.words.append(text)
            last.x1 = max(last.x1, x1)
            last.y0 = min(last.y0, y0)
            last.y1 = max(last.y1, y1)
        else:
            segments.append(Segment(x0, y0, x1, y1, [text]))

        previous_line = (block, line)

    return segments, [" ".join(words) for words in rotated.values()]


def clean_word(word: str) -> str:
    return re.sub(r"[\x00-\x1f\x7f\xad\u200b\ufeff\ud800-\udfff\ufffe\uffff]", "", word)


def order_rows(segments: list[Segment], page_width: float) -> list[Row]:
    band = find_two_column_band(segments, page_width)
    if band is None:
        return group_rows(segments)

    gap, top, bottom = band
    above = [segment for segment in segments if segment.center < top]
    below = [segment for segment in segments if segment.center > bottom]
    middle = [segment for segment in segments if top <= segment.center <= bottom]
    left = [segment for segment in middle if segment.x0 < gap]
    right = [segment for segment in middle if segment.x0 >= gap]

    return [
        *group_rows(above),
        *group_rows(left),
        *group_rows(right),
        *order_rows(below, page_width),
    ]


def group_rows(segments: list[Segment]) -> list[Row]:
    rows: list[Row] = []

    for segment in sorted(segments, key=lambda item: (item.center, item.x0)):
        row = next(
            (candidate for candidate in rows[-3:] if is_same_row(candidate, segment)),
            None,
        )
        if row is None:
            rows.append(Row([segment]))
            continue

        row.segments.append(segment)

    for row in rows:
        row.segments = join_close_segments(row.segments)

    return rows


def is_same_row(row: Row, segment: Segment) -> bool:
    reference = max(row.segments, key=lambda item: item.height)
    overlap = min(reference.y1, segment.y1) - max(reference.y0, segment.y0)
    if overlap < SAME_ROW_OVERLAP * min(reference.height, segment.height):
        return False

    return not any(
        min(other.x1, segment.x1) - max(other.x0, segment.x0) > 0.5 * segment.height
        for other in row.segments
    )


def join_close_segments(segments: list[Segment]) -> list[Segment]:
    joined: list[Segment] = []

    for segment in sorted(segments, key=lambda item: item.x0):
        last = joined[-1] if joined else None
        if last is None or segment.x0 - last.x1 > WIDE_GAP_RATIO * min(last.height, segment.height):
            joined.append(segment)
            continue

        last.words.extend(segment.words)
        last.x1 = max(last.x1, segment.x1)
        last.y0 = min(last.y0, segment.y0)
        last.y1 = max(last.y1, segment.y1)

    return joined


def find_two_column_band(segments: list[Segment], page_width: float) -> tuple[float, float, float] | None:
    best_band = None
    best_count = 0

    for gap in range(int(page_width * 0.35), int(page_width * 0.65), COLUMN_GAP_STEP):
        crossings = sorted(
            (segment.y0, segment.y1)
            for segment in segments
            if segment.x0 < gap < segment.x1
        )

        for top, bottom in get_free_bands(crossings):
            inside = [segment for segment in segments if top <= segment.center <= bottom]
            left = [segment for segment in inside if segment.x1 <= gap]
            right = [segment for segment in inside if segment.x0 >= gap]
            if len(inside) > best_count and is_text_column(left) and is_text_column(right):
                best_count = len(inside)
                best_band = (gap, top, bottom)

    return best_band


def get_free_bands(crossings: Sequence[tuple[float, float]]) -> Iterator[tuple[float, float]]:
    position = float("-inf")

    for top, bottom in crossings:
        if top > position:
            yield position, top
        position = max(position, bottom)

    yield position, float("inf")


def is_text_column(segments: list[Segment]) -> bool:
    if len(segments) < MIN_COLUMN_ROWS:
        return False

    width = max(segment.x1 for segment in segments) - min(segment.x0 for segment in segments)
    average_width = sum(segment.x1 - segment.x0 for segment in segments) / len(segments)
    average_words = sum(len(segment.words) for segment in segments) / len(segments)

    return average_width >= MIN_COLUMN_FILL * width and average_words >= MIN_COLUMN_WORDS


def add_paragraph_breaks(rows: list[Row]) -> Iterator[str]:
    distances = sorted(
        following.top - row.top
        for row, following in zip(rows, rows[1:])
        if following.top > row.top
    )
    usual_distance = distances[len(distances) // 2] if distances else 0
    previous: Row | None = None

    for row in rows:
        if previous is not None and not 0 <= row.top - previous.top <= PARAGRAPH_GAP_RATIO * usual_distance:
            yield ""

        yield row.text
        previous = row
