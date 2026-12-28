from flask import Response, has_request_context, request

from i18n.languages import LANGUAGES, SOURCE_LANGUAGE, Language, match_accept_language

LANGUAGE_COOKIE = "boost_language"
LANGUAGE_KEY = "boost.language"
PORTUGUESE_BLUEPRINTS = frozenset({"admin"})
PORTUGUESE_ENDPOINTS = frozenset({"home.llms_txt", "home.robots_txt", "home.sitemap_xml"})
LOCALIZED_MIMETYPES = frozenset({"text/html", "application/json"})


def current_language() -> Language:
    if not has_request_context():
        return SOURCE_LANGUAGE

    language = request.environ.get(LANGUAGE_KEY)

    if language is None:
        language = detect_language()
        request.environ[LANGUAGE_KEY] = language

    return language


def detect_language() -> Language:
    if is_portuguese_only():
        return SOURCE_LANGUAGE

    chosen = LANGUAGES.get(request.cookies.get(LANGUAGE_COOKIE, ""))

    return chosen or match_accept_language(get_accepted_tags())


def is_portuguese_only() -> bool:
    return request.blueprint in PORTUGUESE_BLUEPRINTS or request.endpoint in PORTUGUESE_ENDPOINTS


def get_accepted_tags() -> list[str]:
    return [tag for tag, quality in request.accept_languages if quality > 0]


def add_language_headers(response: Response) -> Response:
    if response.mimetype not in LOCALIZED_MIMETYPES or request.endpoint == "static":
        return response

    response.headers["Content-Language"] = current_language().html_tag

    if not is_portuguese_only():
        response.vary.update(("Accept-Language", "Cookie"))

    return response
