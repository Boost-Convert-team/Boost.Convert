from collections.abc import Callable, Iterator, Sequence
from itertools import combinations

import pymupdf
from docx.table import Table
from pdf2docx.common import constants
from pdf2docx.common.algorithm import graph_bfs
from pdf2docx.common.Collection import Collection
from pdf2docx.common.Element import Element
from pdf2docx.layout.Blocks import Blocks
from pdf2docx.shape.Shapes import Shapes
from pdf2docx.table.Cell import Cell
from pdf2docx.table.TableBlock import TableBlock


Box = tuple[float, float, float, float]
ALIGNMENT_TOLERANCE = 1e-3

original_cell_make_docx = Cell.make_docx
original_table_make_docx = TableBlock.make_docx


def initialize_element(self, raw: dict | None = None, parent=None) -> None:
    self.bbox = pymupdf.Rect(0, 0, 0, 0)
    self._parent = parent
    if not raw or "bbox" not in raw:
        return

    matrix = Element.ROTATION_MATRIX
    if matrix.a == 1 and matrix.b == 0 and matrix.e == 0 and matrix.f == 0:
        self.update_bbox(raw["bbox"])
        return

    self.update_bbox(pymupdf.Rect(raw["bbox"]) * matrix)


def update_bbox(self, rect):
    left, top, right, bottom = rect
    self.bbox = pymupdf.Rect(round(left, 1), round(top, 1), round(right, 1), round(bottom, 1))
    return self


class CachedCellsTable(Table):
    cached_cells = None

    @property
    def _cells(self):
        if self.cached_cells is None:
            self.cached_cells = super()._cells

        return self.cached_cells

    def forget_cells(self) -> None:
        self.cached_cells = None


def group_by_pairs(
    collection: Collection,
    are_connected: Callable[[int, int], bool],
    boxes: list[Box] | None = None,
    margin: float = 0.0,
) -> list[Collection]:
    instances = collection._instances
    neighbors: list[set[int]] = [set() for _ in instances]

    for first, second in get_candidate_pairs(len(instances), boxes, margin):
        if are_connected(first, second):
            neighbors[first].add(second)
            neighbors[second].add(first)

    return create_groups(collection, graph_bfs(neighbors))


def create_groups(collection: Collection, groups: list) -> list[Collection]:
    instances = collection._instances
    return [collection.__class__([instances[index] for index in group]) for group in groups]


def get_candidate_pairs(
    count: int,
    boxes: list[Box] | None,
    margin: float,
) -> Iterator[tuple[int, int]]:
    if boxes is None:
        yield from combinations(range(count), 2)
        return

    from_top = sorted(range(count), key=lambda index: boxes[index][1])
    for position, first in enumerate(from_top):
        first_box = boxes[first]

        for second in from_top[position + 1 :]:
            second_box = boxes[second]
            if second_box[1] > first_box[3] + margin:
                break

            if first_box[0] <= second_box[2] + margin and second_box[0] <= first_box[2] + margin:
                yield min(first, second), max(first, second)


def boxes_of(instances: Sequence) -> list[Box]:
    return [tuple(instance.bbox) for instance in instances]


def boxes_touch(first: Box, second: Box) -> bool:
    return (
        first[0] <= second[2]
        and second[0] <= first[2]
        and first[1] <= second[3]
        and second[1] <= first[3]
    )


def group_by_alignment(
    collection: Collection,
    axis: int,
    factor: float,
    text_direction: bool,
) -> list[Collection]:
    instances = collection._instances
    boxes = boxes_of(instances)
    is_real = [bool(instance) for instance in instances]
    axes = [
        1 - axis if text_direction and instance.is_vertical_text else axis
        for instance in instances
    ]
    if factor == 0 and len(set(axes)) == 1:
        intervals = [(box[axes[0]], box[axes[0] + 2]) for box in boxes]
        return create_groups(collection, group_overlapping_intervals(intervals, is_real))

    def are_aligned(first: int, second: int) -> bool:
        if not is_real[first] or not is_real[second]:
            return False

        start = axes[first]
        end = start + 2
        first_box = boxes[first]
        second_box = boxes[second]
        first_length = first_box[end] - first_box[start]
        second_length = second_box[end] - second_box[start]
        total_length = max(first_box[end], second_box[end]) - min(first_box[start], second_box[start])
        overlap = first_length + second_length - total_length + ALIGNMENT_TOLERANCE

        return overlap >= factor * min(first_length, second_length)

    return group_by_pairs(collection, are_aligned)


def group_overlapping_intervals(
    intervals: list[tuple[float, float]],
    is_real: list[bool],
) -> list[list[int]]:
    groups = [[index] for index in range(len(intervals)) if not is_real[index]]
    from_start = sorted(
        (index for index in range(len(intervals)) if is_real[index]),
        key=lambda index: intervals[index][0],
    )
    current_end = None

    for index in from_start:
        start, end = intervals[index]
        if current_end is None or start > current_end + ALIGNMENT_TOLERANCE:
            groups.append([index])
            current_end = end
            continue

        groups[-1].append(index)
        current_end = max(current_end, end)

    return sorted(sorted(group) for group in groups)


def group_by_columns(self, factor=0.0, sorted=True, text_direction=False):
    groups = group_by_alignment(self, 0, factor, text_direction)

    if sorted:
        index = 3 if text_direction and self.is_vertical_text else 0
        groups.sort(key=lambda group: group.bbox[index])

    return groups


def group_by_rows(self, factor=0.0, sorted=True, text_direction=False):
    groups = group_by_alignment(self, 1, factor, text_direction)

    if sorted:
        index = 0 if text_direction and self.is_vertical_text else 1
        groups.sort(key=lambda group: group.bbox[index])

    return groups


def group_by_physical_rows(self, sorted=False, text_direction=False):
    boxes = boxes_of(self._instances)
    is_real = [bool(instance) for instance in self._instances]
    is_horizontal = [instance.is_horizontal_text for instance in self._instances]

    def are_in_same_row(first: int, second: int) -> bool:
        if not is_real[second] or is_horizontal[first] != is_horizontal[second]:
            return False

        start = 1 if is_horizontal[first] else 0
        first_box = boxes[first]
        second_box = boxes[second]
        first_center = (first_box[start] + first_box[start + 2]) / 2.0
        second_center = (second_box[start] + second_box[start + 2]) / 2.0

        return first_center <= second_box[start + 2] and second_center <= first_box[start + 2]

    groups = group_by_pairs(self, are_in_same_row)

    if sorted:
        index = 0 if text_direction and self.is_vertical_text else 1
        groups.sort(key=lambda group: group.bbox[index])

    return groups


def merge_shapes(shapes: list) -> list:
    normal_shapes = Collection([shape for shape in shapes if not shape.is_determined])
    instances = normal_shapes._instances
    boxes = boxes_of(instances)

    def have_same_fill(first: int, second: int) -> bool:
        shape = instances[first]
        other = instances[second]
        return shape.color == other.color and shape.bbox.intersects(
            other.get_expand_bbox(constants.TINY_DIST)
        )

    merged = []
    for group in group_by_pairs(normal_shapes, have_same_fill, boxes, constants.TINY_DIST):
        group_area = group.bbox.get_area()
        shapes_area = sum(shape.bbox.get_area() for shape in group)
        if group_area and shapes_area / group_area >= constants.FACTOR_ALMOST:
            merged.append(group[0].update_bbox(group.bbox))
        else:
            merged.extend(group)

    merged.extend(shape for shape in shapes if shape.is_determined)
    return merged


def remove_overlapped_lines(self, line_overlap_threshold: float):
    instances = self._instances
    boxes = boxes_of(instances)

    def are_overlapped(first: int, second: int) -> bool:
        return bool(
            instances[first].get_main_bbox(
                instances[second],
                threshold=line_overlap_threshold,
            )
        )

    for group in group_by_pairs(self, are_overlapped, boxes):
        if len(group) == 1:
            continue

        lines_by_area = sorted(group, key=lambda line: line.bbox.get_area())
        for line in lines_by_area[:-1]:
            line.update_bbox((0, 0, 0, 0))

    return self


def assign_blocks_to_cells(self, blocks: list) -> None:
    boxes = boxes_of(blocks)

    for row in self._rows:
        for cell in row:
            if not cell:
                continue

            cell_box = tuple(cell.bbox)
            cell.assign_blocks(
                [
                    block
                    for block, box in zip(blocks, boxes)
                    if boxes_touch(cell_box, box)
                ]
            )


def make_table_docx(self, table: Table) -> None:
    original_table_make_docx(self, CachedCellsTable(table._tbl, table._parent))


def make_cell_docx(self, table: Table, indexes: tuple[int, int]) -> None:
    original_cell_make_docx(self, table, indexes)

    if tuple(self.merged_cells) != (1, 1) and isinstance(table, CachedCellsTable):
        table.forget_cells()


def install_pdf2docx_speedups() -> None:
    Element.__init__ = initialize_element
    Element.update_bbox = update_bbox
    Collection.group_by_columns = group_by_columns
    Collection.group_by_rows = group_by_rows
    Collection.group_by_physical_rows = group_by_physical_rows
    Shapes._merge_shapes = staticmethod(merge_shapes)
    Blocks._remove_overlapped_lines = remove_overlapped_lines
    TableBlock.assign_blocks = assign_blocks_to_cells
    TableBlock.make_docx = make_table_docx
    Cell.make_docx = make_cell_docx
