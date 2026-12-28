import json
from hashlib import sha256
from functools import lru_cache
from urllib.parse import urlsplit

from flask import Blueprint, Response, abort, current_app, redirect, request, url_for
from flask.typing import ResponseReturnValue

from i18n.catalog import BROWSER_AREA, read_area
from i18n.languages import LANGUAGES, TRANSLATED_LANGUAGES
from i18n.request_language import LANGUAGE_COOKIE, current_language
from trailing_slash import READ_METHODS, has_get_route

languages_bp = Blueprint("languages", __name__)

HOME_PATH = "/"
CONVERSION_PATH = "/convert/"
TOOL_PATH = "/tools/"
ONE_YEAR_SECONDS = 365 * 24 * 60 * 60


@languages_bp.get("/idioma")
def choose() -> ResponseReturnValue:
    language = LANGUAGES.get(request.args.get("idioma", ""))
    response = redirect(get_safe_path(request.args.get("voltar", "")), code=303)
    response.headers["X-Robots-Tag"] = "noindex"
    response.headers["Cache-Control"] = "private, no-store"

    if language is not None:
        response.set_cookie(
            LANGUAGE_COOKIE,
            language.code,
            max_age=ONE_YEAR_SECONDS,
            secure=current_app.config["SESSION_COOKIE_SECURE"],
            httponly=True,
            samesite="Lax",
        )

    return response


@languages_bp.get("/assets/mensagens-<code>.js")
def browser_messages(code: str) -> Response:
    if code not in TRANSLATED_LANGUAGES:
        abort(404)

    response = Response(build_browser_messages(code), mimetype="text/javascript")
    response.cache_control.public = True
    response.cache_control.max_age = ONE_YEAR_SECONDS

    return response


@lru_cache(maxsize=len(TRANSLATED_LANGUAGES))
def build_browser_messages(code: str) -> str:
    messages = {source: entry[code] for source, entry in read_area(BROWSER_AREA).items()}

    return f"window.BoostMessages = {json.dumps(messages, ensure_ascii=False)};\n"


@lru_cache(maxsize=len(TRANSLATED_LANGUAGES))
def get_browser_messages_version(code: str) -> str:
    return sha256(build_browser_messages(code).encode("utf-8")).hexdigest()[:12]


def get_browser_messages_url() -> str | None:
    code = current_language().code

    if code not in TRANSLATED_LANGUAGES:
        return None

    return url_for("languages.browser_messages", code=code, v=get_browser_messages_version(code))


def get_language_return_path() -> str:
    if request.method in READ_METHODS:
        return request.full_path.rstrip("?")

    if has_get_route(request.path):
        return request.path

    if request.path.startswith(CONVERSION_PATH):
        return request.path.replace(CONVERSION_PATH, TOOL_PATH, 1)

    return HOME_PATH


def get_safe_path(path: str) -> str:
    has_unsafe_character = "\\" in path or any(ord(character) < 33 for character in path)

    if has_unsafe_character or not path.startswith("/") or path.startswith("//"):
        return HOME_PATH

    parts = urlsplit(path)

    return HOME_PATH if parts.scheme or parts.netloc else path
