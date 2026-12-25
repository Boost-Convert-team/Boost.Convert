import os
import shutil

import pymupdf

from Blueprints.services.convertions_services.documents.pdf_document import choose_garbage_level, open_pdf
from Blueprints.services.convertions_services.documents.pdf_image_compression import (
    COMPRESSION_LEVELS,
    DEFAULT_COMPRESSION_LEVEL,
    compress_images,
)
from Blueprints.services.convertions_services.documents.pdf_process import BYTES_PER_MB, in_own_process


@in_own_process(above_bytes=1 * BYTES_PER_MB)
def convert_pdf_compress(input_path, output_path, options=None):
    level_name = (options or {}).get("compression_level", DEFAULT_COMPRESSION_LEVEL)
    level = COMPRESSION_LEVELS.get(level_name, COMPRESSION_LEVELS[DEFAULT_COMPRESSION_LEVEL])

    with open_pdf(input_path) as document:
        compress_images(document, level)
        document.save(
            output_path,
            garbage=choose_garbage_level(document),
            deflate=True,
            use_objstms=1,
            encryption=pymupdf.PDF_ENCRYPT_KEEP,
        )

    if os.path.getsize(output_path) >= os.path.getsize(input_path):
        shutil.copyfile(input_path, output_path)
