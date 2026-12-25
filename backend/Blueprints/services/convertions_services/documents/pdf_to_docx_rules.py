from dataclasses import dataclass

from docx.enum.text import WD_LINE_SPACING
from docx.shared import Pt
from docx.text.paragraph import Paragraph
from pdf2docx.layout.Column import Column
from pdf2docx.shape.Shape import Stroke


MIN_RULE_WIDTH = 30
RULE_HEIGHT = 2
RULE_FONT_SIZE = 2
SAME_RULE_TOLERANCE = 1
BLOCK_OVERLAP_TOLERANCE = 3


@dataclass(frozen=True)
class HorizontalRule:
    space_before: float
    segments: tuple[tuple[float, float], ...]


def attach_horizontal_rules(column: Column) -> None:
    left = column.bbox[0]

    for y, strokes in group_strokes_by_height(find_loose_strokes(column)):
        blocks = list(column.blocks)
        next_block = next(
            (block for block in blocks if block.bbox.y0 >= y - BLOCK_OVERLAP_TOLERANCE),
            None,
        )
        is_inside_block = any(
            block.bbox.y0 < y - BLOCK_OVERLAP_TOLERANCE and block.bbox.y1 > y + BLOCK_OVERLAP_TOLERANCE
            for block in blocks
        )
        if is_inside_block or next_block is None or not next_block.is_text_block:
            continue

        previous_bottom = next_block.bbox.y0 - next_block.before_space
        space_before = max(0.0, y - previous_bottom)
        rule = HorizontalRule(
            space_before=space_before,
            segments=tuple((stroke.bbox.x0 - left, stroke.bbox.x1 - left) for stroke in strokes),
        )
        next_block.horizontal_rules = [*getattr(next_block, "horizontal_rules", []), rule]
        next_block.before_space = max(0.0, next_block.before_space - space_before - RULE_HEIGHT)


def find_loose_strokes(column: Column) -> list[Stroke]:
    return sorted(
        (
            shape
            for shape in column.shapes
            if isinstance(shape, Stroke)
            and shape.horizontal
            and not shape.is_determined
            and shape.bbox.width >= MIN_RULE_WIDTH
        ),
        key=lambda stroke: (stroke.bbox.y0, stroke.bbox.x0),
    )


def group_strokes_by_height(strokes: list[Stroke]) -> list[tuple[float, list[Stroke]]]:
    groups: list[tuple[float, list[Stroke]]] = []

    for stroke in strokes:
        if groups and stroke.bbox.y0 - groups[-1][0] <= SAME_RULE_TOLERANCE:
            groups[-1][1].append(stroke)
            continue

        groups.append((stroke.bbox.y0, [stroke]))

    return [
        (y, sorted(group, key=lambda stroke: stroke.bbox.x0))
        for y, group in groups
    ]


def insert_horizontal_rule(next_paragraph: Paragraph, rule: HorizontalRule) -> None:
    paragraph = next_paragraph.insert_paragraph_before()
    paragraph_format = paragraph.paragraph_format
    paragraph_format.space_before = Pt(round(rule.space_before, 1))
    paragraph_format.space_after = Pt(0)
    paragraph_format.line_spacing_rule = WD_LINE_SPACING.EXACTLY
    paragraph_format.line_spacing = Pt(RULE_HEIGHT)

    position = 0.0
    for start, end in rule.segments:
        if start > position + 1:
            add_tab(paragraph, start, is_underlined=False)

        add_tab(paragraph, end, is_underlined=True)
        position = end


def add_tab(paragraph: Paragraph, position: float, is_underlined: bool) -> None:
    paragraph.paragraph_format.tab_stops.add_tab_stop(Pt(position))
    run = paragraph.add_run()
    run.font.size = Pt(RULE_FONT_SIZE)
    run.font.underline = is_underlined
    run.add_tab()
