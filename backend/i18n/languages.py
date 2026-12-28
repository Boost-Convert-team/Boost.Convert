from dataclasses import dataclass


@dataclass(frozen=True)
class Language:
    code: str
    name: str
    html_tag: str
    open_graph_locale: str
    date_format: str
    short_date_format: str
    decimal_separator: str


PORTUGUESE = Language("pt", "Português", "pt-BR", "pt_BR", "{0:%d/%m/%Y}", "{0:%d/%m}", ",")
ENGLISH = Language("en", "English", "en", "en_US", "{0:%b} {0.day}, {0.year}", "{0:%b} {0.day}", ".")
SPANISH = Language("es", "Español", "es", "es_LA", "{0:%d/%m/%Y}", "{0:%d/%m}", ",")

SOURCE_LANGUAGE = PORTUGUESE
FALLBACK_LANGUAGE = ENGLISH
LANGUAGES = {language.code: language for language in (PORTUGUESE, ENGLISH, SPANISH)}
TRANSLATED_LANGUAGES = tuple(code for code in LANGUAGES if code != SOURCE_LANGUAGE.code)


def match_accept_language(accepted_tags: list[str]) -> Language:
    primary_tags = [tag.lower().replace("_", "-").split("-")[0] for tag in accepted_tags if tag != "*"]

    if not primary_tags:
        return SOURCE_LANGUAGE

    supported = (LANGUAGES[tag] for tag in primary_tags if tag in LANGUAGES)

    return next(supported, FALLBACK_LANGUAGE)
