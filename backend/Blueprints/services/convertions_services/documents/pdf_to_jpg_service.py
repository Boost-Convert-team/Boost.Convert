import os

from Blueprints.services.convertions_services.documents.pdf_to_common import (
    MEDIUM_PDF_BYTES,
    in_long_process,
    save_page_images,
)
from Blueprints.services.convertions_services.naming.output_names import read_document_name, read_name_words


@in_long_process(above_bytes=MEDIUM_PDF_BYTES)
def convert_pdf_jpg(
    input_path: str | os.PathLike[str],
    output_path: str | os.PathLike[str],
    options: dict | None = None,
) -> None:
    save_page_images(
        input_path,
        output_path,
        encode=lambda pixmap: pixmap.tobytes("jpeg"),
        extension="jpg",
        document_name=read_document_name(options),
        words=read_name_words(options),
    )
