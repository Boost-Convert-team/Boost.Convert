import io
import os

import pymupdf
from PIL import Image, ImageOps

from Blueprints.services.convertions_services.images.image_preservation import (
    copy_pdf_compatible_image,
    register_heif_support,
)

EXIF_ORIENTATION = 0x0112
JPEG_QUALITY = 95
MAX_PAGE_POINTS = 14400


def convert_images_pdf(input_path, output_path):
    register_heif_support()
    image_paths = [
        os.path.join(input_path, filename)
        for filename in sorted(os.listdir(input_path))
        if os.path.isfile(os.path.join(input_path, filename))
    ]
    if not image_paths: raise ValueError("Envie pelo menos uma imagem.")

    with pymupdf.open() as document:
        for path in image_paths:
            width, height, stream = read_pdf_image(path)
            scale = min(1, MAX_PAGE_POINTS / max(width, height))
            page = document.new_page(width=width * scale, height=height * scale)
            page.insert_image(page.rect, stream=stream)

        document.save(output_path, garbage=3, deflate=True)


def read_pdf_image(path):
    with Image.open(path) as image:
        orientation = image.getexif().get(EXIF_ORIENTATION, 1)

        if image.format == "JPEG" and image.mode in {"RGB", "L"} and orientation == 1:
            with open(path, "rb") as file:
                return image.width, image.height, file.read()

        pdf_image = copy_pdf_compatible_image(ImageOps.exif_transpose(image))
        buffer = io.BytesIO()
        pdf_image.save(buffer, "JPEG", quality=JPEG_QUALITY)
        return pdf_image.width, pdf_image.height, buffer.getvalue()
