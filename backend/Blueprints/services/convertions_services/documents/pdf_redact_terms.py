import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, Iterator
from urllib.parse import unquote


SOFT_HYPHEN = "\u00ad"
DASHES = frozenset("\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe63\uff0d")
MIN_TERM_CHARACTERS = 2
MIN_SPACED_CHARACTERS = 5
MIN_IDENTIFIER_DIGITS = 6
URL_SEPARATORS = re.compile(r"[-_+./=&?]+")
TOKEN_PATTERN = re.compile(r"[^\W\d_]+|\d+|[^\w\s]|_")
LETTER = r"[^\W\d_]"
WORD_BREAK = rf"(?:{SOFT_HYPHEN}|[-{SOFT_HYPHEN}] ?\n ?)?"
DIGIT_BREAK = r"[.\-/() ]{0,3}\n?"
NUMBER_PUNCTUATION = re.compile(r"(?<=\d)[\s.\-/()]+(?=\d)")
NOT_AFTER_NUMBER = r"(?<!\d)(?<!\d[.,/-])"
NOT_BEFORE_NUMBER = r"(?!\d)(?![.,/-]\d)"
EMAIL_ENDINGS = "com|br|org|net|gov|edu|adv|jus|leg|mp|io|me|info"
AREA_CODES = r"(?:1[1-9]|2[12478]|3[1-578]|4[1-9]|5[1345]|6[1-9]|7[134579]|8[1-9]|9[1-9])"

LOCAL_PHONE = r"(?:9[\s.]?)?\d{4}[\s.-]{0,3}\d{4}"


@dataclass(frozen=True)
class DataPattern:
    expression: re.Pattern[str]
    is_valid: Callable[[str], bool] = lambda _text: True


@dataclass(frozen=True)
class NormalizedText:
    text: str
    positions: list[int]

    def locate(self, start: int, end: int) -> tuple[int, int]:
        return self.positions[start], self.positions[end - 1] + 1


class SensitiveData:
    def __init__(self, terms: list[str], patterns: tuple[DataPattern, ...]) -> None:
        self.term_expressions = {term: build_term_expression(term) for term in terms}
        self.patterns = patterns

    def find_spans(self, text: str) -> Iterator[tuple[int, int]]:
        normalized = normalize_text(text)

        for expression in self.term_expressions.values():
            for match in expression.finditer(normalized.text):
                yield normalized.locate(*match.span())

        for pattern in self.patterns:
            for match in pattern.expression.finditer(normalized.text):
                if pattern.is_valid(match["data"]):
                    yield normalized.locate(*match.span("data"))

    def find_terms(self, text: str) -> set[str]:
        normalized = normalize_text(text)

        return {term for term, expression in self.term_expressions.items() if expression.search(normalized.text)}

    def is_in(self, text: str) -> bool:
        return next(self.find_spans(text), None) is not None

    def is_in_address(self, address: str) -> bool:
        readable_address = unquote(address)

        return any(self.is_in(text) for text in (readable_address, URL_SEPARATORS.sub(" ", readable_address)))


def normalize_text(text: str) -> NormalizedText:
    characters: list[str] = []
    positions: list[int] = []

    for position, character in enumerate(text):
        simple_character = simplify_character(character)
        characters.append(simple_character)
        positions.extend([position] * len(simple_character))

    return NormalizedText("".join(characters), positions)


@lru_cache(maxsize=4096)
def simplify_character(character: str) -> str:
    if character in DASHES:
        return "-"

    if character == SOFT_HYPHEN:
        return character

    return "".join(
        part
        for part in unicodedata.normalize("NFKD", character).casefold()
        if unicodedata.category(part) not in {"Mn", "Cf"}
    )


def build_term_expression(term: str) -> re.Pattern[str]:
    normalized_term = normalize_text(term).text
    has_identifier = sum(character.isdigit() for character in normalized_term) >= MIN_IDENTIFIER_DIGITS

    if has_identifier:
        normalized_term = NUMBER_PUNCTUATION.sub("", normalized_term)

    tokens = strip_punctuation(TOKEN_PATTERN.findall(normalized_term))
    characters = "".join(tokens)

    if len(characters) < MIN_TERM_CHARACTERS:
        raise ValueError(
            f'O termo "{term[:40]}" é curto demais. Use pelo menos {MIN_TERM_CHARACTERS} letras ou números.'
        )

    alternatives = [write_tokens(tokens, DIGIT_BREAK if has_identifier else "")]

    if len(characters) >= MIN_SPACED_CHARACTERS:
        alternatives.append(r"\s{1,3}".join(re.escape(character) for character in characters))

    before = rf"(?<!{get_character_class(characters[0])})"
    after = rf"(?!{get_character_class(characters[-1])})"

    return re.compile(f"{before}(?:{'|'.join(alternatives)}){after}")


def strip_punctuation(tokens: list[str]) -> list[str]:
    word_indexes = [index for index, token in enumerate(tokens) if token.isalnum()]

    return tokens[word_indexes[0] : word_indexes[-1] + 1] if word_indexes else []


def write_tokens(tokens: list[str], digit_break: str) -> str:
    written = []

    for index, token in enumerate(tokens):
        if token.isdigit():
            written.append(digit_break.join(token))
        elif token.isalpha():
            written.append(WORD_BREAK.join(re.escape(letter) for letter in token))
        elif token in ".-/()" and (tokens[index - 1].isdigit() or tokens[index + 1].isdigit()):
            written.append(rf"{re.escape(token)}?")
        else:
            written.append(re.escape(token))

    return r"\s*".join(written)


def get_character_class(character: str) -> str:
    return r"\d" if character.isdigit() else LETTER


def is_cpf(text: str) -> bool:
    return has_check_digits(only_code(text), 11, 11)


def is_cnpj(text: str) -> bool:
    return has_check_digits(only_code(text), 14, 9)


def only_code(text: str) -> str:
    return "".join(character for character in text.upper() if character.isalnum())


def has_check_digits(code: str, length: int, highest_weight: int) -> bool:
    if len(code) != length or len(set(code)) == 1:
        return False

    return all(
        calculate_check_digit(code[:position], highest_weight) == code[position]
        for position in (length - 2, length - 1)
    )


# Desde 2026 o CNPJ aceita letras: cada caractere vale o código ASCII menos 48.
def calculate_check_digit(code: str, highest_weight: int) -> str:
    weight_count = highest_weight - 1
    total = sum(
        (ord(character) - 48) * (2 + index % weight_count)
        for index, character in enumerate(reversed(code))
    )
    remainder = total % 11

    return str(0 if remainder < 2 else 11 - remainder)


def is_landline(text: str) -> bool:
    return re.fullmatch(r"(?:19|20)\d\d\D+(?:19|20)\d\d", text) is None


def compile_data(expression: str) -> re.Pattern[str]:
    return re.compile(f"(?=(?P<data>{expression}))")


def compile_number(expression: str) -> re.Pattern[str]:
    return re.compile(f"{NOT_AFTER_NUMBER}(?=(?P<data>{expression}){NOT_BEFORE_NUMBER})")


CPF_CNPJ_PATTERNS = (
    DataPattern(compile_data(r"(?<!\d)\d{3}\s?\.\s?\d{3}\s?\.\s?\d{3}\s?[-/]\s?\d{2}(?!\d)")),
    DataPattern(compile_number(r"\d{3}[\s.]{0,2}\d{3}[\s.]{0,2}\d{3}[\s./-]{0,3}\d{2}"), is_cpf),
    DataPattern(compile_data(r"(?<!\d)(?<!\d\s)\d(?:[\s|.\-/]{1,3}\d){10}(?!\s?\d)"), is_cpf),
    DataPattern(
        compile_data(
            r"(?<![a-z0-9])[a-z0-9]{2}\s?\.\s?[a-z0-9]{3}\s?\.\s?[a-z0-9]{3}\s?/\s?[a-z0-9]{4}\s?-\s?\d{2}(?!\d)"
        )
    ),
    DataPattern(compile_number(r"\d{2}[\s.]{0,2}\d{3}[\s.]{0,2}\d{3}[\s/]{0,3}\d{4}[\s-]{0,3}\d{2}"), is_cnpj),
    DataPattern(compile_data(r"(?<!\d)(?<!\d\s)\d(?:[\s|.\-/]{1,3}\d){13}(?!\s?\d)"), is_cnpj),
    DataPattern(compile_data(r"(?<![a-z0-9])[a-z0-9]{12}\d{2}(?![a-z0-9])"), is_cnpj),
    DataPattern(compile_number(r"\d+\n\d+"), lambda text: is_cpf(text) or is_cnpj(text)),
)
CONTACT_PATTERNS = (
    DataPattern(
        re.compile(
            r"(?<![\w.%+-])(?P<data>[\w.%+-]+\s?@\s?(?:[a-z0-9-]+\.)+"
            rf"(?:[a-z]{{2,}}|\s(?:{EMAIL_ENDINGS})(?:\.\s?(?:{EMAIL_ENDINGS}))?)(?![a-z0-9]))"
        )
    ),
    DataPattern(compile_number(rf"(?:\+\s?)?(?:55[\s.-]*)?\(\s?0?{AREA_CODES}\s?\)[\s.-]*{LOCAL_PHONE}")),
    DataPattern(compile_number(rf"(?:\+\s?)?55[\s.-]*{AREA_CODES}[\s.-]*{LOCAL_PHONE}")),
    DataPattern(compile_number(rf"0?{AREA_CODES}[\s.-]{{0,3}}9[\s.]?\d{{4}}[\s.-]{{0,3}}\d{{4}}")),
    DataPattern(compile_number(rf"0?{AREA_CODES}[\s.-]{{1,3}}[2-5]\d{{3}}[\s.-]{{1,3}}\d{{4}}")),
    DataPattern(compile_number(r"9[\s.]?\d{4}\s?-\s?\d{4}")),
    DataPattern(compile_number(r"[2-5]\d{3}\s?-\s?\d{4}"), is_landline),
    DataPattern(compile_number(r"0[38]00[\s.-]{0,3}\d{3}[\s.-]{0,3}\d{3,4}")),
    DataPattern(re.compile(r"\b(?:tel|telefone|fone|cel|celular|whatsapp|fax)\b[\s.:]{0,4}(?P<data>\d{8,13})(?!\d)")),
    DataPattern(compile_number(r"\d{2}\.?\d{3}\s?-\s?\d{3}")),
    DataPattern(re.compile(r"\bcep\b[\s.:nº-]{0,5}(?P<data>\d{2}\.?\d{3}[\s-]{0,3}\d{3})(?!\d)")),
)
PATTERNS_BY_OPTION = {
    "none": (),
    "cpf_cnpj": CPF_CNPJ_PATTERNS,
    "all": CPF_CNPJ_PATTERNS + CONTACT_PATTERNS,
}
