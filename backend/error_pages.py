from flask import Flask, jsonify, make_response, request
from flask.typing import ResponseReturnValue
from werkzeug.exceptions import HTTPException

from Blueprints.handlers.conversion_error_pages import render_conversion_error_response
from i18n.messages import translate_message


HTTP_ERROR_MESSAGES: dict[int, str] = {
    400: "Requisicao invalida.",
    403: "Acesso nao permitido.",
    404: "Pagina nao encontrada.",
    429: "Muitas requisicoes. Tente novamente em instantes.",
    405: "Requisicao invalida.",
    413: "Arquivo maior que o limite geral.",
    500: "Erro interno do Boost.",
}


def register_error_handlers(app: Flask) -> None:
    for status_code in HTTP_ERROR_MESSAGES:
        app.register_error_handler(status_code, _handle_http_error)


def _handle_http_error(error: HTTPException) -> ResponseReturnValue:
    status_code = error.code or 500
    message = HTTP_ERROR_MESSAGES.get(status_code, HTTP_ERROR_MESSAGES[500])

    if _wants_json_error():
        response = make_response(jsonify({"ok": False, "error": translate_message(message)}), status_code)
    else:
        response = make_response(
            render_conversion_error_response(ValueError(message), status_code)
        )

    retry_after = getattr(error, "retry_after", None)

    if status_code == 429 and retry_after is not None:
        response.headers["Retry-After"] = str(retry_after)

    return response


def _wants_json_error() -> bool:
    best_match = request.accept_mimetypes.best_match(["text/html", "application/json"])
    is_api_request = request.path.startswith("/api/")
    accepts_json_first = best_match == "application/json"

    return is_api_request or accepts_json_first
