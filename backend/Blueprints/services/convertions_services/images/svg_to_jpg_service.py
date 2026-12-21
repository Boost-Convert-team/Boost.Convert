import io

import pymupdf
from PIL import Image

from Blueprints.services.convertions_services.images.image_preservation import save_jpeg_preserving_visual


def convert_svg_jpg(input_path, output_path):
    with pymupdf.open(input_path) as document:
        pixmap = document[0].get_pixmap(alpha=True)

    with Image.open(io.BytesIO(pixmap.tobytes("png"))) as image:
        save_jpeg_preserving_visual(image, output_path)
