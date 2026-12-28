from functools import lru_cache

from flask import Flask
from markupsafe import Markup

from i18n.languages import LANGUAGES, Language
from i18n.messages import find_translation_in, translate_message
from i18n.request_language import add_language_headers, current_language
from i18n.routes import get_browser_messages_url, get_language_return_path, languages_bp


TEMPLATE_TEXT_CACHE_SIZE = 4096


def init_i18n(app: Flask) -> None:
    app.jinja_env.globals["_"] = translate_markup
    app.jinja_env.filters["translated"] = translate_message
    app.context_processor(inject_language)
    app.after_request(add_language_headers)
    app.register_blueprint(languages_bp)


def translate_markup(source: str, /, **values: object) -> Markup:
    text = get_template_text(source, current_language())

    return text.format(**values) if values else text


@lru_cache(maxsize=TEMPLATE_TEXT_CACHE_SIZE)
def get_template_text(source: str, language: Language) -> Markup:
    return Markup(find_translation_in(source, language))


def inject_language() -> dict[str, object]:
    return {
        "browser_messages_url": get_browser_messages_url(),
        "language": current_language(),
        "language_return_path": get_language_return_path,
        "languages": LANGUAGES.values(),
    }
