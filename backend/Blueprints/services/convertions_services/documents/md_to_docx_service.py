from Blueprints.services.convertions_services.documents.html_conversion import write_docx_from_html
from Blueprints.services.convertions_services.documents.markdown_html import read_markdown_html


def convert_markdown_docx(input_path, output_path):
    write_docx_from_html(read_markdown_html(input_path), output_path)
