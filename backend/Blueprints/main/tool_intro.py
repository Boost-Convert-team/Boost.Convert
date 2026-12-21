import re

from flask import Flask

SENTENCE_BREAK = re.compile(r"(?<=[.!?])\s+")


def split_intro(text: str | None) -> tuple[str, str]:
    parts = SENTENCE_BREAK.split((text or "").strip(), maxsplit=1)

    if len(parts) == 1:
        return parts[0], ""

    return parts[0], parts[1]


def register_tool_intro_helpers(app: Flask) -> None:
    app.add_template_global(split_intro)
