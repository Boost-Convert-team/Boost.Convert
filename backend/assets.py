import re
from functools import lru_cache
from pathlib import Path

from flask import Flask, Response

STYLESHEET_ENTRY = "css/app.css"
IMPORT_PATTERN = re.compile(r"""^@import\s+(?:url\()?["']([^"']+)["']\)?\s*;\s*$""", re.MULTILINE)
ONE_YEAR_SECONDS = 365 * 24 * 60 * 60


def bundle_stylesheet(entry: Path, seen: set[Path] | None = None) -> str:
    seen = set() if seen is None else seen
    entry = entry.resolve()

    if entry in seen:
        return ""

    seen.add(entry)
    source = entry.read_text(encoding="utf-8-sig")

    def inline_import(match: re.Match) -> str:
        return bundle_stylesheet(entry.parent / match.group(1), seen)

    return IMPORT_PATTERN.sub(inline_import, source)


def init_assets(app: Flask) -> None:
    static_root = Path(app.static_folder)

    @lru_cache(maxsize=1)
    def stylesheet_bundle() -> str:
        return bundle_stylesheet(static_root / STYLESHEET_ENTRY)

    @app.get("/assets/app.css")
    def stylesheet() -> Response:
        response = Response(stylesheet_bundle(), mimetype="text/css")
        response.cache_control.public = True
        response.cache_control.max_age = ONE_YEAR_SECONDS

        return response
