from Blueprints.services.convertions_services.naming.output_names import read_document_name

from .html_conversion import PathLike, convert_html_to_pdf


def convert_html_pdf(
    input_path: PathLike,
    output_path: PathLike,
    options: dict | None = None,
) -> None:
    convert_html_to_pdf(input_path, output_path, read_document_name(options))
