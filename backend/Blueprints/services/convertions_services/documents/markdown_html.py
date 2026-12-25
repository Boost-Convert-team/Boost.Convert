import html

try:
    from markdown_it import MarkdownIt
except ImportError:
    MarkdownIt = None

from Blueprints.services.convertions_services.documents.text_encoding_preservation import (
    TextPath,
    read_utf8_lines_preserving_text,
)


TABLE_ATTRIBUTES = 'border="1" cellspacing="0" cellpadding="4"'


def read_markdown_html(input_path: TextPath) -> str:
    text = "".join(read_utf8_lines_preserving_text(input_path))

    if MarkdownIt is None:
        return f"<pre>{html.escape(text)}</pre>"

    parser = MarkdownIt("commonmark", {"html": False, "breaks": True}).enable(["table", "strikethrough"])
    parser.add_render_rule("image", render_image_as_text)

    return parser.render(text).replace("<table>", f"<table {TABLE_ATTRIBUTES}>")


def render_image_as_text(_renderer, tokens, index, _options, _env) -> str:
    return html.escape(tokens[index].content)
