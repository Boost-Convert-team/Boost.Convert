from dataclasses import dataclass

import pymupdf


FULL_ROW_RATIO = 0.88
MAX_ROW_GAP_RATIO = 1.1
MAX_INDENT_RATIO = 1.5


@dataclass(frozen=True)
class TextRow:
    rect: pymupdf.Rect
    text: str


def read_paragraphs(page: pymupdf.Page) -> list[str]:
    rows = read_rows(page)

    if not rows:
        return []

    right_edge = max(row.rect.x1 for row in rows)
    paragraphs = [rows[0].text]

    for previous_row, row in zip(rows, rows[1:]):
        if continues_paragraph(previous_row, row, right_edge):
            paragraphs[-1] = f"{paragraphs[-1]} {row.text}"
        else:
            paragraphs.append(row.text)

    return paragraphs


def read_rows(page: pymupdf.Page) -> list[TextRow]:
    lines = [
        TextRow(pymupdf.Rect(line["bbox"]) * page.rotation_matrix, "".join(span["text"] for span in line["spans"]).strip())
        for block in page.get_text("dict", flags=pymupdf.TEXTFLAGS_TEXT)["blocks"]
        for line in block["lines"]
    ]
    rows: list[TextRow] = []

    for line in sorted((line for line in lines if line.text), key=lambda line: line.rect.y0):
        if rows and is_same_row(rows[-1], line):
            rows[-1] = join_side_by_side(rows[-1], line)
        else:
            rows.append(line)

    return rows


def is_same_row(row: TextRow, line: TextRow) -> bool:
    shared_height = min(row.rect.y1, line.rect.y1) - max(row.rect.y0, line.rect.y0)

    return shared_height > min(row.rect.height, line.rect.height) * 0.5


def join_side_by_side(row: TextRow, line: TextRow) -> TextRow:
    left, right = sorted((row, line), key=lambda part: part.rect.x0)

    return TextRow(row.rect | line.rect, f"{left.text} {right.text}")


def continues_paragraph(previous_row: TextRow, row: TextRow, right_edge: float) -> bool:
    row_height = max(previous_row.rect.height, row.rect.height)

    return (
        previous_row.rect.x1 >= right_edge * FULL_ROW_RATIO
        and row.rect.y0 - previous_row.rect.y1 <= row_height * MAX_ROW_GAP_RATIO
        and row.rect.x0 - previous_row.rect.x0 <= row_height * MAX_INDENT_RATIO
    )
