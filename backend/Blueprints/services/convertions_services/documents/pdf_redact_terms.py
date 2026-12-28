import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from typing import Callable, Iterator
from urllib.parse import unquote

from Blueprints.services.convertions_services.documents.pdf_ocr import UNREADABLE_CHARACTER


DASHES = frozenset("\u00ad\u2010\u2011\u2012\u2013\u2014\u2015\u2212\ufe63\uff0d")
APOSTROPHES = frozenset("`\u2018\u2019\u201b\u02bc\u02b9\u2032")
SLASHES = frozenset("\u2044\u2215")
LOOSE_ACCENTS = frozenset("\u00a8\u00b4\u00b8\u02c6\u02c7\u02d8\u02da\u02dc")
PLAIN_LETTERS = {"Ł": "l", "ł": "l", "Ø": "o", "ø": "o", "Đ": "d", "đ": "d", "Æ": "ae", "æ": "ae"}
MIN_TERM_CHARACTERS = 2
MIN_SPACED_CHARACTERS = 5
MIN_IDENTIFIER_DIGITS = 6
URL_SEPARATORS = re.compile(r"[-_+./=&?]+")
TOKEN_PATTERN = re.compile(r"[^\W\d_]+|\d+|[^\w\s]|_")
LETTER = r"[^\W\d_]"
WORD_BREAK = r"(?:-(?: ?\n ?)?)?"
DIGIT_BREAK = r"[.\-/() ]{0,3}\n?"
WORD_JOINER = r"[\s'-]*"
OPTIONAL_PUNCTUATION = ".,'-"
NUMBER_PUNCTUATION = re.compile(r"(?<=\d)[\s.\-/()]+(?=\d)")
NOT_AFTER_NUMBER = r"(?<!\d)(?<!\d[.,/-])"
NOT_BEFORE_NUMBER = r"(?!\d)(?![.,/-]\d)"
NOT_AFTER_PHONE_NUMBER = r"(?<!\d)(?<!\d[.,-])"
NOT_BEFORE_PHONE_NUMBER = r"(?!\d)(?![.,-]\d)"
RANGE_WORDS = ("fl", "fls", "folha", "folhas", "pag", "pags", "pagina", "paginas", "p", "pp", "art", "arts", "$")
NOT_IN_RANGE = "".join(rf"(?<!{re.escape(word + end)})" for word in RANGE_WORDS for end in (" ", ".", ". "))
EMAIL_LABEL = r"[a-z0-9-]+"
EMAIL_ENDINGS = "com|br|org|net|gov|edu|adv|jus|leg|mp|io|me|info"
AREA_CODES = r"(?:1[1-9]|2[12478]|3[1-578]|4[1-9]|5[1345]|6[1-9]|7[134579]|8[1-9]|9[1-9])"
CARRIER_CODE = r"(?:0(?:\s?(?:xx|\*\*)\s?)?)?"
LOCAL_PHONE = r"(?:9[\s.-]?)?\d{4}[\s.-]{0,3}\d{4}"
SECOND_EXTENSION = r"(?:\s?/\s?\d{4}(?![\d.-]))?"
PHONE_WORDS = r"\b(?:tels?|telefones?|fones?|cel|celular|celulares|whats|whatsapp|zap|fax)\b"


@dataclass(frozen=True)
class DataPattern:
    expression: re.Pattern[str]
    is_valid: Callable[[str], bool] = lambda _text: True


@dataclass(frozen=True)
class NormalizedText:
    text: str
    positions: list[int]
    length: int

    def locate(self, start: int, end: int) -> tuple[int, int]:
        next_position = self.positions[end] if end < len(self.positions) else self.length

        return self.positions[start], max(self.positions[end - 1] + 1, next_position)


class SensitiveData:
    def __init__(self, terms: list[str], patterns: tuple[DataPattern, ...]) -> None:
        self.term_expressions = {term: build_term_expression(term) for term in terms}
        self.patterns = patterns

    def find_spans(self, text: str) -> Iterator[tuple[int, int]]:
        normalized = normalize_text(text)

        for expression in self.term_expressions.values():
            for match in find_readable(expression, normalized.text):
                yield normalized.locate(*match.span())

        for pattern in self.patterns:
            for match in pattern.expression.finditer(normalized.text):
                if pattern.is_valid(match["data"]):
                    yield normalized.locate(*match.span("data"))

    def find_terms(self, text: str) -> set[str]:
        normalized = normalize_text(text)

        return {
            term
            for term, expression in self.term_expressions.items()
            if any(find_readable(expression, normalized.text))
        }

    def is_in(self, text: str) -> bool:
        return next(self.find_spans(text), None) is not None

    def is_in_address(self, address: str) -> bool:
        readable_address = unquote(address)

        return any(self.is_in(text) for text in (readable_address, URL_SEPARATORS.sub(" ", readable_address)))


def find_readable(expression: re.Pattern[str], text: str) -> Iterator[re.Match[str]]:
    for match in expression.finditer(text):
        if match[0].count(UNREADABLE_CHARACTER) * 2 <= len(match[0]):
            yield match


def normalize_text(text: str) -> NormalizedText:
    characters: list[str] = []
    positions: list[int] = []

    for position, character in enumerate(text):
        simple_character = simplify_character(character)
        characters.append(simple_character)
        positions.extend([position] * len(simple_character))

    return NormalizedText("".join(characters), positions, len(text))


@lru_cache(maxsize=4096)
def simplify_character(character: str) -> str:
    if character in DASHES:
        return "-"

    if character in SLASHES:
        return "/"

    if character in APOSTROPHES:
        return "'"

    if character in LOOSE_ACCENTS:
        return ""

    if character in PLAIN_LETTERS:
        return PLAIN_LETTERS[character]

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
    written = ""

    for index, token in enumerate(tokens):
        previous_token = tokens[index - 1] if index else ""
        written += write_joiner(previous_token, token) + write_token(tokens, index, digit_break)

    return written


def write_joiner(previous_token: str, token: str) -> str:
    if not previous_token:
        return ""

    are_words = previous_token.isalnum() and token.isalnum()
    are_numbers = previous_token.isdigit() and token.isdigit()

    return WORD_JOINER if are_words and not are_numbers else r"\s*"


def write_token(tokens: list[str], index: int, digit_break: str) -> str:
    token = tokens[index]

    if token.isdigit():
        return digit_break.join(token)

    if token.isalpha():
        return WORD_BREAK.join(f"[{re.escape(letter)}{UNREADABLE_CHARACTER}]" for letter in token)

    neighbors = (tokens[index - 1], tokens[index + 1])
    has_number = any(neighbor.isdigit() for neighbor in neighbors)
    is_optional = token in ".-/()" if has_number else token in OPTIONAL_PUNCTUATION
    is_address_comma = token == "," and not all(neighbor.isdigit() for neighbor in neighbors)

    return rf"{re.escape(token)}?" if is_optional or is_address_comma else re.escape(token)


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


def is_broken_code(text: str) -> bool:
    return text.count("\n") == 1 and (is_cpf(text) or is_cnpj(text))


def compile_data(expression: str) -> re.Pattern[str]:
    return re.compile(f"(?=(?P<data>{expression}))")


def compile_number(expression: str) -> re.Pattern[str]:
    return re.compile(f"{NOT_AFTER_NUMBER}(?=(?P<data>{expression}){NOT_BEFORE_NUMBER})")


def compile_phone(expression: str) -> re.Pattern[str]:
    return re.compile(f"{NOT_AFTER_PHONE_NUMBER}(?=(?P<data>{expression}){NOT_BEFORE_PHONE_NUMBER})")


CPF_CNPJ_PATTERNS = (
    DataPattern(compile_data(r"(?<!\d)0?\d{3}\s?[.,]\s?\d{3}\s?[.,]\s?\d{3}\s?[-/]\s?\d{2}(?!\d)")),
    DataPattern(compile_number(r"\d{3}[\s.,·_-]{0,3}\d{3}[\s.,·_-]{0,3}\d{3}[\s.·_/-]{0,3}\d{2}"), is_cpf),
    DataPattern(compile_data(r"(?<!\d)(?<!\d\s)\d(?:[\s|.\-/]{1,3}\d){10}(?!\s?\d)"), is_cpf),
    DataPattern(
        compile_data(
            r"(?<![a-z0-9])0?[a-z0-9]{2}\s?\.\s?[a-z0-9]{3}\s?\.\s?[a-z0-9]{3}\s?/\s?[a-z0-9]{4}\s?-\s?\d{2}(?!\d)"
        )
    ),
    DataPattern(
        compile_number(r"\d{2}[\s.,·_-]{0,3}\d{3}[\s.,·_-]{0,3}\d{3}[\s.·_/-]{0,3}\d{4}[\s.·_/-]{0,3}\d{2}"),
        is_cnpj,
    ),
    DataPattern(compile_data(r"(?<!\d)(?<!\d\s)\d(?:[\s|.\-/]{1,3}\d){13}(?!\s?\d)"), is_cnpj),
    DataPattern(compile_data(r"(?<![a-z0-9])[a-z0-9]{12}\d{2}(?![a-z0-9])"), is_cnpj),
    DataPattern(compile_number(r"\d(?:[.\-/]?\n?\d){10}"), is_broken_code),
    DataPattern(compile_number(r"\d(?:[.\-/]?\n?\d){13}"), is_broken_code),
)
CONTACT_PATTERNS = (
    DataPattern(
        re.compile(
            rf"(?<![\w.%+'-])(?P<data>(?:[\w.%+'-]*[_-]\n)?[\w.%+'-]+\s?@\s?{EMAIL_LABEL}(?:\n{EMAIL_LABEL})?"
            rf"(?:(?:\s?\.{EMAIL_LABEL})+(?:\.\sbr)?|\s?\.\s(?:{EMAIL_ENDINGS})(?:\s?\.\s?br)?)(?![a-z0-9]))"
        )
    ),
    DataPattern(
        compile_phone(
            rf"(?:\+\s?)?(?:55[\s.-]*)?\(\s?{CARRIER_CODE}{AREA_CODES}\s?\)[\s.-]*{LOCAL_PHONE}{SECOND_EXTENSION}"
        )
    ),
    DataPattern(compile_phone(rf"\(\s?0?{AREA_CODES}\s?\)[\s.-]*9\d\d[\s.-]\d{{3}}[\s.-]\d{{3}}")),
    DataPattern(compile_number(rf"(?:\+\s?)?55[\s.-]*{AREA_CODES}[\s.-]*{LOCAL_PHONE}")),
    DataPattern(compile_number(rf"0?{AREA_CODES}[\s./-]{{0,3}}9[\s.-]?\d{{4}}[\s.-]{{0,3}}\d{{4}}")),
    DataPattern(compile_number(rf"0?{AREA_CODES}[\s.-]{{1,3}}[2-5]\d{{3}}[\s.-]{{1,3}}\d{{4}}{SECOND_EXTENSION}")),
    DataPattern(compile_phone(r"9[\s.-]?\d{4}\s?-\s?\d{4}")),
    DataPattern(compile_phone(rf"(?=[2-5]\d{{3}}\s?-){NOT_IN_RANGE}[2-5]\d{{3}}\s?-\s?\d{{4}}{SECOND_EXTENSION}"), is_landline),
    DataPattern(compile_number(r"0[38]00[\s.-]{0,3}\d{3}[\s.-]{0,3}\d{3,4}")),
    DataPattern(re.compile(rf"{PHONE_WORDS}[^\d\n]{{0,12}}(?P<data>\d{{8,13}})(?!\d)")),
    DataPattern(
        re.compile(
            rf"{PHONE_WORDS}[^\d\n]{{0,12}}"
            rf"(?P<data>(?:0?{AREA_CODES}[\s./)-]{{1,3}})?{LOCAL_PHONE}){NOT_BEFORE_NUMBER}"
        )
    ),
    DataPattern(compile_number(rf"(?=[\d.]{{5,6}}\s?-){NOT_IN_RANGE}\d{{2}}\.?\d{{3}}\s?-\s?\d{{3}}")),
    DataPattern(re.compile(r"\bc\.?e\.?p(?![a-z])[\s.:nº°o-]{0,6}(?P<data>\d{2}\.?\d{3}[\s.-]{0,3}\d{3})(?!\d)")),
)
PATTERNS_BY_OPTION = {
    "none": (),
    "cpf_cnpj": CPF_CNPJ_PATTERNS,
    "all": CPF_CNPJ_PATTERNS + CONTACT_PATTERNS,
}
