import os
from html import escape

from Blueprints.services.convertions_services.documents.pdf_process import in_own_process
from Blueprints.services.convertions_services.documents.pdf_to_common import (
    MEDIUM_PDF_BYTES,
    open_pdf_with_visible_content,
    remove_illegal_xml_characters,
)
from Blueprints.services.convertions_services.documents.pdf_to_html_page import HtmlPageWriter
from Blueprints.services.convertions_services.naming.output_names import read_document_name


DOCUMENT_START = """<!doctype html>
<html lang="pt-BR">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  body {{ margin: 0; padding: 24px 0; background: #ececef; }}
  body > div {{ position: relative; margin: 0 auto 24px; overflow: hidden; background: #fff; box-shadow: 0 1px 4px rgba(0, 0, 0, .18); }}
  body > div p {{ position: absolute; margin: 0; white-space: nowrap; text-align: justify; text-align-last: justify; }}
  body > div > svg, body > div > img, body > div > a {{ position: absolute; left: 0; top: 0; }}
  body > div > i {{ position: absolute; left: 0; top: 0; width: 1px; height: 1px; transform-origin: 0 0; background-size: 100% 100%; }}
  @media print {{ body {{ padding: 0; background: none; }} body > div {{ margin: 0; box-shadow: none; break-after: page; }} }}
</style>
</head>
<body>
"""
DOCUMENT_END = "</body>\n</html>\n"


@in_own_process(above_bytes=MEDIUM_PDF_BYTES)
def convert_pdf_html(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    options: dict | None = None,
) -> None:
    with open_pdf_with_visible_content(input_path) as document:
        title = remove_illegal_xml_characters((document.metadata or {}).get("title") or "")
        writer = HtmlPageWriter(document)

        with open(output_path, "w", encoding="utf-8") as file:
            file.write(DOCUMENT_START.format(title=escape(title or read_document_name(options))))

            for page in document:
                file.writelines(f"{line}\n" for line in writer.write_page(page) if line)

            file.write(DOCUMENT_END)
