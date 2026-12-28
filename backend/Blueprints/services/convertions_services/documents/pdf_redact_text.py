import itertools
from dataclasses import dataclass, field
from typing import NamedTuple

import pymupdf

from Blueprints.services.convertions_services.documents.pdf_ocr import UNREADABLE_CHARACTER
from Blueprints.services.convertions_services.documents.pdf_redact_terms import SensitiveData


TEXT_FLAGS = pymupdf.TEXT_PRESERVE_WHITESPACE
FONT_CODE_FLAGS = TEXT_FLAGS | pymupdf.TEXT_CID_FOR_UNKNOWN_UNICODE
CHAIN_SEPARATOR = "\x00"
MAX_CHAINED_LINES = 4
MAX_LINE_GAP_RATIO = 1.5
MARK_RADIUS = 0.1
ASCENT_RATIO = 0.8
DESCENT_RATIO = 0.24
PICTURE_MARGIN = 1.5
PICTURE_MARGIN_RATIO = 0.1
PICTURE_ASCENT_RATIO = 1.0
PICTURE_DESCENT_RATIO = 0.3
SAME_ROW_RATIO = 0.3
SAME_WORD_GAP_RATIO = 0.15
MAX_WORD_GAP_RATIO = 1.5
PAGE_END_LINES = 4
PAGE_START_LINES = 6
MAX_SPLIT_LETTERS = 60
STRAIGHT_TOLERANCE = 0.001

Box = tuple[float, float, float, float]
LetterKey = tuple[int, int]
LetterPlace = tuple[str, int, int]


class Letter(NamedTuple):
    character: str
    box: Box
    origin: tuple[float, float]
    size: float

    @property
    def baseline(self) -> float:
        return self.origin[1]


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


class RowPosition(NamedTuple):
    direction: tuple[int, int]
    depth: float
    start: float
    end: float


@dataclass(frozen=True)
class SplitData:
    first_keys: set[LetterKey] = field(default_factory=set)
    next_keys: set[LetterKey] = field(default_factory=set)
    terms: set[str] = field(default_factory=set)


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

    # Em algumas fontes o PyMuPDF só enxerga a letra na linha de base, e não no meio dela.
    def get_baseline_marks(self) -> list[pymupdf.Rect]:
        return [get_baseline_box(letters, self.line.direction) for letters in self.split_letters(self.letters)]

    def is_in(self, places: set[LetterPlace]) -> bool:
        return any(get_letter_place(letter) in places for letter in self.letters)

    def get_bars(self, picture_boxes: list[pymupdf.Rect]) -> list[pymupdf.Rect]:
        box = join_boxes([letter.box for letter in self.letters])

        if any(box.intersects(picture_box) for picture_box in picture_boxes):
            return [self.get_picture_bar(letters) for letters in self.split_letters(self.whole_words)]

        return [self.get_bar(letters) for letters in self.split_letters(self.letters)]

    def split_letters(self, letters: list[Letter]) -> list[list[Letter]]:
        return [letters] if self.line.is_straight else [[letter] for letter in letters]

    # A camada de OCR não guarda onde terminam as pernas das letras (g, p, ç): sem folga, elas sobram na imagem.
    def get_picture_bar(self, letters: list[Letter]) -> pymupdf.Rect:
        across, down = self.line.direction
        size = max(letter.size for letter in letters)
        edges = [
            (x - down * size * ratio, y + across * size * ratio)
            for x, y in (letter.origin for letter in letters)
            for ratio in (-PICTURE_ASCENT_RATIO, PICTURE_DESCENT_RATIO)
        ]
        boxes = [letter.box for letter in letters] + [(x, y, x, y) for x, y in edges]

        return join_boxes(boxes) + get_margin(max(PICTURE_MARGIN, size * PICTURE_MARGIN_RATIO))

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


def get_baseline_box(letters: list[Letter], direction: tuple[float, float]) -> pymupdf.Rect:
    across, down = direction
    points = []

    for letter in letters:
        center = get_center_box([letter])
        x, y = letter.origin
        half_width = (center.x0 + MARK_RADIUS - x) * across + (center.y0 + MARK_RADIUS - y) * down
        points.append((x + half_width * across, y + half_width * down))

    return join_boxes([(x, y, x, y) for x, y in points]) + get_margin(MARK_RADIUS)


def get_letter_place(letter: Letter) -> LetterPlace:
    return letter.character, round(letter.origin[0]), round(letter.origin[1])


def list_letter_places(lines: list[TextLine]) -> set[LetterPlace]:
    return {get_letter_place(letter) for line in lines for letter in line.letters}


def join_boxes(boxes: list[Box]) -> pymupdf.Rect:
    lefts, tops, rights, bottoms = zip(*boxes)

    return pymupdf.Rect(min(lefts), min(tops), max(rights), max(bottoms))


def get_margin(size: float) -> Box:
    return -size, -size, size, size


# Letra sem tradução na fonte ainda pode ser lida pelo código dela, como fazem outros leitores de PDF.
def read_text_lines(page: pymupdf.Page) -> list[TextLine]:
    lines = read_lines(page, TEXT_FLAGS)

    if not any(letter.character == UNREADABLE_CHARACTER for line in lines for letter in line.letters):
        return lines

    return lines + read_lines(page, FONT_CODE_FLAGS)


def read_lines(page: pymupdf.Page, flags: int) -> list[TextLine]:
    return [
        read_line(line)
        for block in page.get_text("rawdict", flags=flags)["blocks"]
        for line in block.get("lines", [])
    ]


def read_line(line: dict) -> TextLine:
    letters = [
        Letter(
            character["c"],
            character["bbox"],
            character["origin"],
            span["size"],
        )
        for span in line["spans"]
        for character in span["chars"]
    ]

    return TextLine(line["dir"], line["bbox"], letters)


def build_page_text(lines: list[TextLine]) -> PageText:
    sequences = [
        [(line_index, "\n") for line_index in range(len(lines))],
        *([(line_index, "\n") for line_index in chain] for chain in find_column_chains(lines)),
        *(separate_words(lines, row) for row in find_disordered_rows(lines)),
    ]
    characters: list[str] = []
    letter_keys: list[LetterKey | None] = []

    for sequence in sequences:
        for line_index, separator in [*sequence, (None, CHAIN_SEPARATOR)]:
            letters = [] if line_index is None else lines[line_index].letters
            characters.extend(letter.character for letter in letters)
            letter_keys.extend((line_index, letter_index) for letter_index in range(len(letters)))
            characters.extend(separator)
            letter_keys.extend([None] * len(separator))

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


# Alguns programas gravam as palavras fora de ordem: aqui elas são relidas pela posição na página.
def find_disordered_rows(lines: list[TextLine]) -> list[list[int]]:
    positions = {index: get_row_position(line) for index, line in enumerate(lines) if line.letters and line.is_straight}
    rows: list[list[int]] = []

    for line_index in sorted(positions, key=positions.get):
        if rows and are_in_same_row(positions[rows[-1][-1]], positions[line_index], lines[line_index]):
            rows[-1].append(line_index)
        else:
            rows.append([line_index])

    sorted_rows = [sorted(row, key=lambda line_index: positions[line_index].start) for row in rows]

    return [row for row in sorted_rows if any(right != left + 1 for left, right in zip(row, row[1:]))]


def get_row_position(line: TextLine) -> RowPosition:
    across, down = (round(part) for part in line.direction)
    first_letter, last_letter = line.letters[0], line.letters[-1]
    x, y = first_letter.origin
    last_x, last_y = last_letter.origin
    last_width = last_letter.box[2] - last_letter.box[0] if across else last_letter.box[3] - last_letter.box[1]

    return RowPosition(
        direction=(across, down),
        depth=y * across - x * down,
        start=x * across + y * down,
        end=last_x * across + last_y * down + last_width,
    )


def are_in_same_row(position: RowPosition, next_position: RowPosition, next_line: TextLine) -> bool:
    is_near = next_position.depth - position.depth < next_line.letters[0].size * SAME_ROW_RATIO

    return position.direction == next_position.direction and is_near


def separate_words(lines: list[TextLine], row: list[int]) -> list[tuple[int, str]]:
    return [
        *((left, get_separator(lines[left], lines[right])) for left, right in zip(row, row[1:])),
        (row[-1], ""),
    ]


def get_separator(line: TextLine, next_line: TextLine) -> str:
    gap = (get_row_position(next_line).start - get_row_position(line).end) / max(line.letters[-1].size, 1)

    if gap > MAX_WORD_GAP_RATIO:
        return CHAIN_SEPARATOR

    return "" if gap < SAME_WORD_GAP_RATIO else " "


# Um nome pode começar no fim de uma página e terminar no início da outra, com rodapé e cabeçalho no meio.
def find_split_data(
    lines: list[TextLine],
    next_lines: list[TextLine],
    data: SensitiveData,
) -> SplitData:
    last_letters = [
        list_line_letters(lines, index)[-MAX_SPLIT_LETTERS:]
        for index in list_filled_lines(lines)[-PAGE_END_LINES:]
    ]
    first_letters = [
        list_line_letters(next_lines, index)[:MAX_SPLIT_LETTERS]
        for index in list_filled_lines(next_lines)[:PAGE_START_LINES]
    ]
    split_data = SplitData()
    characters: list[str] = []
    letter_keys: list[tuple[set[LetterKey], LetterKey] | None] = []

    for letters, next_letters in itertools.product(last_letters, first_letters):
        characters.extend([*(character for _key, character in letters), "\n"])
        characters.extend([*(character for _key, character in next_letters), CHAIN_SEPARATOR])
        letter_keys.extend([*((split_data.first_keys, key) for key, _character in letters), None])
        letter_keys.extend([*((split_data.next_keys, key) for key, _character in next_letters), None])

    text = "".join(characters)

    for start, end in data.find_spans(text):
        if letter_keys[start][0] is letter_keys[end - 1][0]:
            continue

        split_data.terms.update(data.find_terms(text[start:end]))

        for page_keys, key in filter(None, letter_keys[start:end]):
            page_keys.add(key)

    return split_data


def list_filled_lines(lines: list[TextLine]) -> list[int]:
    return [
        index
        for index, line in enumerate(lines)
        if any(not letter.character.isspace() for letter in line.letters)
    ]


def list_line_letters(lines: list[TextLine], line_index: int) -> list[tuple[LetterKey, str]]:
    return [
        ((line_index, letter_index), letter.character)
        for letter_index, letter in enumerate(lines[line_index].letters)
    ]


def find_letter_keys(page_text: PageText, data: SensitiveData) -> set[LetterKey]:
    return {
        letter_key
        for start, end in data.find_spans(page_text.text)
        for letter_key in page_text.letter_keys[start:end]
        if letter_key is not None
    }


def build_runs(lines: list[TextLine], letter_keys: set[LetterKey]) -> list[SensitiveRun]:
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
