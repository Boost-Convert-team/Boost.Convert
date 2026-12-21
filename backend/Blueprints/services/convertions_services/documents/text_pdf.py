import html
import os

import pymupdf

from Blueprints.services.convertions_services.documents.text_encoding_preservation import (
    TextPath,
    read_utf8_lines_preserving_text,
)


PAGE_MARGIN_POINTS = 54
TEXT_STYLE = "white-space: pre-wrap; font-family: sans-serif; font-size: 11pt; line-height: 1.35"


def convert_text_file_to_pdf(input_path: TextPath, output_path: TextPath) -> None:
    text = "".join(read_utf8_lines_preserving_text(input_path))
    write_text_pdf(text, output_path)


def write_text_pdf(text: str, output_path: TextPath) -> None:
    story = pymupdf.Story(f'<pre style="{TEXT_STYLE}">{html.escape(text)}</pre>')
    page_rect = pymupdf.paper_rect("a4")
    content_rect = page_rect + (
        PAGE_MARGIN_POINTS,
        PAGE_MARGIN_POINTS,
        -PAGE_MARGIN_POINTS,
        -PAGE_MARGIN_POINTS,
    )
    writer = pymupdf.DocumentWriter(os.fspath(output_path))

    try:
        has_more_text = True
        while has_more_text:
            device = writer.begin_page(page_rect)
            has_more_text, _filled = story.place(content_rect)
            story.draw(device)
            writer.end_page()
    finally:
        writer.close()
