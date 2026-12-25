import re

from docx.oxml.ns import qn


LEVEL_REFERENCE_PATTERN = re.compile(r"%(\d)")
ROMAN_NUMERALS = (
    (1000, "M"), (900, "CM"), (500, "D"), (400, "CD"), (100, "C"), (90, "XC"),
    (50, "L"), (40, "XL"), (10, "X"), (9, "IX"), (5, "V"), (4, "IV"), (1, "I"),
)
MAX_STYLE_DEPTH = 20


class DocxNumbering:
    """Recria os números automáticos do Word, que não fazem parte do texto do parágrafo."""

    def __init__(self, document) -> None:
        self._styles = {style.get(qn("w:styleId")): style for style in document.styles.element.iter(qn("w:style"))}
        self._default_style = next(
            (
                style_id
                for style_id, style in self._styles.items()
                if style.get(qn("w:type")) == "paragraph" and style.get(qn("w:default")) in {"1", "true"}
            ),
            None,
        )
        self._levels: dict[str, dict[int, object]] = {}
        self._abstract_ids: dict[str, str] = {}
        self._start_overrides: dict[str, dict[int, int]] = {}
        self._counters: dict[str, dict[int, int]] = {}
        self._started_numbers: set[str] = set()
        self._load_definitions(document)

    def get_label(self, paragraph) -> str:
        number_id, level_index = self._find_number(paragraph)
        abstract_id = self._abstract_ids.get(number_id)
        level = self._levels.get(number_id, {}).get(level_index)

        if abstract_id is None or level is None:
            return ""

        self._advance(number_id, abstract_id, level_index)
        level_format = get_child_value(level, "w:numFmt", "decimal")

        if level_format == "none":
            return ""

        if level_format == "bullet":
            return "- "

        text = LEVEL_REFERENCE_PATTERN.sub(
            lambda match: self._format_level(number_id, abstract_id, int(match.group(1)) - 1),
            get_child_value(level, "w:lvlText", ""),
        )

        return f"{text} " if text else ""

    def _load_definitions(self, document) -> None:
        relationships = document.part.rels.values()

        if not any(relationship.reltype.endswith("/numbering") for relationship in relationships):
            return

        numbering = document.part.numbering_part.element
        abstract_levels = {
            abstract.get(qn("w:abstractNumId")): index_levels(abstract)
            for abstract in numbering.iterfind(qn("w:abstractNum"))
        }

        for number in numbering.iterfind(qn("w:num")):
            number_id = number.get(qn("w:numId"))
            abstract_id = get_child_value(number, "w:abstractNumId", "")
            self._abstract_ids[number_id] = abstract_id
            self._levels[number_id] = dict(abstract_levels.get(abstract_id, {}))
            self._start_overrides[number_id] = {}

            for override in number.iterfind(qn("w:lvlOverride")):
                self._levels[number_id].update(index_levels(override))
                start = get_child_value(override, "w:startOverride", None)

                if start is not None:
                    self._start_overrides[number_id][int(override.get(qn("w:ilvl"), "0"))] = int(start)

    def _find_number(self, paragraph) -> tuple[str | None, int]:
        properties = paragraph.find(qn("w:pPr"))
        style_id = get_child_value(properties, "w:pStyle", self._default_style)
        number_id, level_index = read_number_properties(properties)

        for _depth in range(MAX_STYLE_DEPTH):
            style = self._styles.get(style_id)

            if style is None or (number_id is not None and level_index is not None):
                break

            style_number_id, style_level = read_number_properties(style.find(qn("w:pPr")))
            number_id = style_number_id if number_id is None else number_id
            level_index = style_level if level_index is None else level_index
            style_id = get_child_value(style, "w:basedOn", None)

        return number_id, level_index or 0

    def _advance(self, number_id: str, abstract_id: str, level_index: int) -> None:
        counters = self._counters.setdefault(abstract_id, {})

        if number_id not in self._started_numbers:
            self._started_numbers.add(number_id)

            for index, start in self._start_overrides[number_id].items():
                counters[index] = start - 1

        counters[level_index] = counters.get(level_index, self._get_start(number_id, level_index) - 1) + 1

        for deeper_index in [index for index in counters if index > level_index]:
            del counters[deeper_index]

    def _get_start(self, number_id: str, level_index: int) -> int:
        level = self._levels[number_id].get(level_index)

        return int(get_child_value(level, "w:start", "1"))

    def _format_level(self, number_id: str, abstract_id: str, level_index: int) -> str:
        level = self._levels[number_id].get(level_index)
        value = self._counters[abstract_id].get(level_index, self._get_start(number_id, level_index))

        return format_number(value, get_child_value(level, "w:numFmt", "decimal"))


def index_levels(container) -> dict[int, object]:
    return {int(level.get(qn("w:ilvl"), "0")): level for level in container.iterfind(qn("w:lvl"))}


def read_number_properties(properties) -> tuple[str | None, int | None]:
    number = properties.find(qn("w:numPr")) if properties is not None else None
    level = get_child_value(number, "w:ilvl", None)

    return get_child_value(number, "w:numId", None), int(level) if level is not None else None


def get_child_value(element, tag: str, default):
    child = element.find(qn(tag)) if element is not None else None

    return default if child is None else child.get(qn("w:val"), default)


def format_number(value: int, number_format: str) -> str:
    if number_format in {"lowerLetter", "upperLetter"}:
        letters = chr(ord("a") + (value - 1) % 26) * ((value - 1) // 26 + 1)
        return letters if number_format == "lowerLetter" else letters.upper()

    if number_format in {"lowerRoman", "upperRoman"}:
        roman = to_roman(value)
        return roman if number_format == "upperRoman" else roman.lower()

    if number_format == "decimalZero":
        return f"{value:02d}"

    if number_format == "ordinal":
        return f"{value}º"

    return str(value)


def to_roman(value: int) -> str:
    result = ""

    for amount, numeral in ROMAN_NUMERALS:
        count, value = divmod(value, amount)
        result += numeral * count

    return result
