from dataclasses import dataclass
from typing import NamedTuple

import pymupdf

from Blueprints.services.convertions_services.documents.pdf_redact_terms import SensitiveData


TEXT_FLAGS = pymupdf.TEXT_PRESERVE_WHITESPACE
CHAIN_SEPARATOR = "\x00"
MAX_CHAINED_LINES = 4
MAX_LINE_GAP_RATIO = 1.5
MARK_RADIUS = 0.1
ASCENT_RATIO = 0.8
DESCENT_RATIO = 0.24
IMAGE_MARGIN = 1.5
STRAIGHT_TOLERANCE = 0.001

Box = tuple[float, float, float, float]
LetterKey = tuple[int, int]


class Letter(NamedTuple):
    character: str
    box: Box
    baseline: float
    size: float


class TextLine(NamedTuple):
    direction: tuple[float, float]
    box: Box
    letters: list[Letter]

    @property
    def is_horizontal(self) -> bool:
        return abs(self.direction[1]) < STRAIGHT_TOLERANCE

    @property
    def is_straight(self) -> bool:
        return self.is_horizontal or abs(self.direction[0]) < STRAIGHT_TOLERANCE


@dataclass(frozen=True)
class SensitiveRun:
    line: TextLine
    first: int
    last: int

    @property
    def letters(self) -> list[Letter]:
        return self.line.letters[self.first : self.last + 1]

    # O OCR acerta a posição da palavra, mas só estima a de cada letra dentro dela.
    @property
    def whole_words(self) -> list[Letter]:
        letters = self.line.letters
        first, last = self.first, self.last

        while first > 0 and not letters[first - 1].character.isspace():
            first -= 1

        while last < len(letters) - 1 and not letters[last + 1].character.isspace():
            last += 1

        return letters[first : last + 1]

    def get_marks(self) -> list[pymupdf.Rect]:
        return [get_center_box(letters) for letters in self.split_letters(self.letters)]

    def get_bars(self, image_boxes: list[pymupdf.Rect]) -> list[pymupdf.Rect]:
        box = join_boxes([letter.box for letter in self.letters])

        if any(box.intersects(image_box) for image_box in image_boxes):
            return [
                join_boxes([letter.box for letter in letters]) + get_margin(IMAGE_MARGIN)
                for letters in self.split_letters(self.whole_words)
            ]

        return [self.get_bar(letters) for letters in self.split_letters(self.letters)]

    def split_letters(self, letters: list[Letter]) -> list[list[Letter]]:
        return [letters] if self.line.is_straight else [[letter] for letter in letters]

    def get_bar(self, letters: list[Letter]) -> pymupdf.Rect:
        box = join_boxes([letter.box for letter in letters])

        if not self.line.is_horizontal:
            return box

        return pymupdf.Rect(
            box.x0,
            min(letter.baseline - letter.size * ASCENT_RATIO for letter in letters),
            box.x1,
            max(letter.baseline + letter.size * DESCENT_RATIO for letter in letters),
        )


@dataclass(frozen=True)
class PageText:
    text: str
    letter_keys: list[LetterKey | None]


def get_center_box(letters: list[Letter]) -> pymupdf.Rect:
    centers = [((x0 + x1) / 2, (y0 + y1) / 2) for x0, y0, x1, y1 in (letter.box for letter in letters)]

    return join_boxes([(x, y, x, y) for x, y in centers]) + get_margin(MARK_RADIUS)


def join_boxes(boxes: list[Box]) -> pymupdf.Rect:
    lefts, tops, rights, bottoms = zip(*boxes)

    return pymupdf.Rect(min(lefts), min(tops), max(rights), max(bottoms))


def get_margin(size: float) -> Box:
    return -size, -size, size, size


def read_text_lines(page: pymupdf.Page) -> list[TextLine]:
    return [
        read_line(line)
        for block in page.get_text("rawdict", flags=TEXT_FLAGS)["blocks"]
        for line in block.get("lines", [])
    ]


def read_line(line: dict) -> TextLine:
    letters = [
        Letter(
            character["c"],
            character["bbox"],
            character["origin"][1],
            span["size"],
        )
        for span in line["spans"]
        for character in span["chars"]
    ]

    return TextLine(line["dir"], line["bbox"], letters)


def build_page_text(lines: list[TextLine]) -> PageText:
    reading_order = list(range(len(lines)))
    sequences = [reading_order, *find_column_chains(lines)]
    characters: list[str] = []
    letter_keys: list[LetterKey | None] = []

    for sequence in sequences:
        for line_index in sequence:
            characters.extend(letter.character for letter in lines[line_index].letters)
            letter_keys.extend((line_index, letter_index) for letter_index in range(len(lines[line_index].letters)))
            characters.append("\n")
            letter_keys.append(None)

        characters.append(CHAIN_SEPARATOR)
        letter_keys.append(None)

    return PageText("".join(characters), letter_keys)


# Em tabelas, a linha seguinte da leitura é a célula ao lado, e não a continuação da mesma célula.
def find_column_chains(lines: list[TextLine]) -> list[list[int]]:
    next_lines = [find_line_below(lines, line_index) for line_index in range(len(lines))]
    chains = []

    for line_index in range(len(lines)):
        chain = [line_index]

        while len(chain) < MAX_CHAINED_LINES and next_lines[chain[-1]] is not None:
            chain.append(next_lines[chain[-1]])

        if any(following != current + 1 for current, following in zip(chain, chain[1:])):
            chains.append(chain)

    return chains


def find_line_below(lines: list[TextLine], line_index: int) -> int | None:
    left, top, right, bottom = lines[line_index].box
    middle = (top + bottom) / 2
    limit = bottom + (bottom - top) * MAX_LINE_GAP_RATIO
    candidates = [
        (other.box[1], other_index)
        for other_index, other in enumerate(lines)
        if middle < other.box[1] < limit and other.box[0] < right and other.box[2] > left
    ]

    return min(candidates)[1] if candidates else None


def find_sensitive_runs(lines: list[TextLine], page_text: PageText, data: SensitiveData) -> list[SensitiveRun]:
    letter_keys = {
        letter_key
        for start, end in data.find_spans(page_text.text)
        for letter_key in page_text.letter_keys[start:end]
        if letter_key is not None
    }

    return [
        SensitiveRun(lines[line_index], first, last)
        for line_index, first, last in group_neighbors(sorted(letter_keys))
    ]


def group_neighbors(letter_keys: list[LetterKey]) -> list[tuple[int, int, int]]:
    groups: list[tuple[int, int, int]] = []

    for line_index, letter_index in letter_keys:
        if groups and groups[-1][0] == line_index and groups[-1][2] == letter_index - 1:
            groups[-1] = (line_index, groups[-1][1], letter_index)
        else:
            groups.append((line_index, letter_index, letter_index))

    return groups
