from Blueprints.services.convertions_services.documents.markdown_html import read_markdown_html
from Blueprints.services.convertions_services.documents.text_pdf import write_html_pdf


MARKDOWN_CSS = """
body { font-family: sans-serif; font-size: 11pt; line-height: 1.4; overflow-wrap: break-word; }
table { border-collapse: collapse; }
th, td { border: 1px solid #888888; padding: 4px; }
pre { background-color: #f2f2f2; white-space: pre-wrap; }
blockquote { margin-left: 16pt; color: #444444; }
"""


def convert_markdown_pdf(input_path, output_path):
    write_html_pdf(read_markdown_html(input_path), output_path, css=MARKDOWN_CSS)
