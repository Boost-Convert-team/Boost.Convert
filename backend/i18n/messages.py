import re
from collections.abc import Callable, Mapping
from dataclasses import fields, is_dataclass, replace
from functools import lru_cache
from typing import Any

from i18n.catalog import MESSAGES_AREA, load_catalogs, read_area
from i18n.languages import SOURCE_LANGUAGE, Language
from i18n.request_language import current_language

PLACEHOLDER_PATTERN = re.compile(r"\{(\w+)\}")
MEGABYTES_PATTERN = re.compile(r"\d+,\d+(?: MB)?")
LITERAL_FIELDS = frozenset(
    {
        "category",
        "default",
        "icon",
        "key",
        "language",
        "language_defaults",
        "max",
        "min",
        "name",
        "pattern",
        "path",
        "primary_tool",
        "related_guides",
        "related_tools",
        "robots",
        "slug",
        "status",
        "step",
        "type",
        "updated_at",
        "value",
    }
)


def translate(source: str, /, **values: object) -> str:
    text = find_translation(source)

    return text.format(**values) if values else text


def find_translation(source: str) -> str:
    return find_translation_in(source, current_language())


def find_translation_in(source: str, language: Language) -> str:
    if language is SOURCE_LANGUAGE:
        return source

    return load_catalogs()[language.code].get(source, source)


def localize(value: Any) -> Any:
    if current_language() is SOURCE_LANGUAGE:
        return value

    return map_texts(value, find_translation)


def map_texts(value: Any, transform: Callable[[str], str]) -> Any:
    if isinstance(value, str):
        return transform(value) if value else value

    if isinstance(value, (list, tuple)):
        return type(value)(map_texts(item, transform) for item in value)

    if isinstance(value, Mapping):
        return {
            key: item if key in LITERAL_FIELDS else map_texts(item, transform)
            for key, item in value.items()
        }

    if is_dataclass(value):
        return replace(
            value,
            **{
                field.name: map_texts(getattr(value, field.name), transform)
                for field in fields(value)
                if field.name not in LITERAL_FIELDS
            },
        )

    return value


def translate_message(message: str) -> str:
    language = current_language()

    if language is SOURCE_LANGUAGE or not message:
        return message

    catalog = load_catalogs()[language.code]

    if message in catalog:
        return catalog[message]

    for source, pattern in get_message_patterns():
        match = pattern.fullmatch(message)

        if match:
            values = {name: translate_message(text) for name, text in match.groupdict().items()}

            return PLACEHOLDER_PATTERN.sub(lambda found: values[f"p_{found[1]}"], catalog[source])

    if MEGABYTES_PATTERN.fullmatch(message):
        return message.replace(SOURCE_LANGUAGE.decimal_separator, language.decimal_separator)

    return message


@lru_cache(maxsize=1)
def get_message_patterns() -> list[tuple[str, re.Pattern[str]]]:
    templates = [source for source in read_area(MESSAGES_AREA) if PLACEHOLDER_PATTERN.search(source)]
    templates.sort(key=count_fixed_characters, reverse=True)

    return [(source, build_message_pattern(source)) for source in templates]


def count_fixed_characters(source: str) -> int:
    return len(PLACEHOLDER_PATTERN.sub("", source))


def build_message_pattern(source: str) -> re.Pattern[str]:
    parts = PLACEHOLDER_PATTERN.split(source)
    seen: set[str] = set()
    expression = ""

    for index, part in enumerate(parts):
        if index % 2 == 0:
            expression += re.escape(part)
            continue

        expression += f"(?P=p_{part})" if part in seen else f"(?P<p_{part}>.+?)"
        seen.add(part)

    return re.compile(expression, re.DOTALL)
