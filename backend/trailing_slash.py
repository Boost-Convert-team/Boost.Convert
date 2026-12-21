from flask import Flask, current_app, redirect, request
from flask.typing import ResponseReturnValue
from werkzeug.exceptions import HTTPException, NotFound


READ_METHODS = frozenset({"GET", "HEAD"})


def init_trailing_slash_redirect(app: Flask) -> None:
    app.before_request(redirect_trailing_slash)


def redirect_trailing_slash() -> ResponseReturnValue | None:
    path = request.path

    if path == "/" or not path.endswith("/"):
        return None

    if request.method not in READ_METHODS:
        return None

    if not isinstance(request.routing_exception, NotFound):
        return None

    target = path.rstrip("/")

    if not has_get_route(target):
        return None

    query = request.query_string.decode()
    location = f"{target}?{query}" if query else target

    return redirect(location, code=301)


def has_get_route(path: str) -> bool:
    adapter = current_app.url_map.bind("")

    try:
        adapter.match(path, method="GET")
    except HTTPException:
        return False

    return True
