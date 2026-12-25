import io
import os
from collections.abc import Sequence
from dataclasses import dataclass

import pymupdf
from PIL import Image

from Blueprints.services.convertions_services.images.image_loading import (
    ImagePath,
    get_exif_orientation,
    get_upright_image,
    open_image,
)
from Blueprints.services.convertions_services.images.image_preservation import (
    image_has_alpha,
    save_jpeg_preserving_visual,
)


JPEG_QUALITY = 95
A4_SHORT_SIDE = 595
A4_LONG_SIDE = 842
EMBEDDABLE_MODES = {
    "JPEG": {"RGB", "L"},
    "PNG": {"1", "P"},
}
PAGE_ROTATION_BY_ORIENTATION = {1: 0, 3: 180, 6: 270, 8: 90}


@dataclass(frozen=True)
class PdfImage:
    width: int
    height: int
    content: bytes
    rotation: int = 0


def convert_images_pdf(input_path, output_path):
    image_paths = [
        os.path.join(input_path, filename)
        for filename in sorted(os.listdir(input_path))
        if os.path.isfile(os.path.join(input_path, filename))
    ]

    if not image_paths:
        raise ValueError("Envie pelo menos uma imagem.")

    save_images_as_pdf(image_paths, output_path)


def save_images_as_pdf(image_paths: Sequence[ImagePath], output_path: ImagePath) -> None:
    with pymupdf.open() as document:
        for position, path in enumerate(image_paths, start=1):
            image = read_numbered_image(path, position, len(image_paths))
            width, height = get_page_size(image.width, image.height)
            page = document.new_page(width=width, height=height)
            page.insert_image(page.rect, stream=image.content, rotate=image.rotation)

        document.save(output_path, garbage=3, deflate=True)


def read_numbered_image(path: ImagePath, position: int, total: int) -> PdfImage:
    try:
        return read_pdf_image(path)
    except ValueError as error:
        if total == 1:
            raise

        raise ValueError(f"Arquivo {position} da lista: {error}") from error


def get_page_size(width: int, height: int) -> tuple[float, float]:
    page_width, page_height = A4_SHORT_SIDE, A4_LONG_SIDE

    if width > height:
        page_width, page_height = page_height, page_width

    scale = min(1, page_width / width, page_height / height)

    return max(1, width * scale), max(1, height * scale)


def read_pdf_image(path: ImagePath) -> PdfImage:
    with open_image(path) as image:
        if can_embed_original(image):
            return read_original_image(image, path)

        upright_image = get_upright_image(image)
        buffer = io.BytesIO()
        save_jpeg_preserving_visual(upright_image, buffer, JPEG_QUALITY)

        return PdfImage(upright_image.width, upright_image.height, buffer.getvalue())


def read_original_image(image: Image.Image, path: ImagePath) -> PdfImage:
    rotation = PAGE_ROTATION_BY_ORIENTATION[get_exif_orientation(image)]
    width, height = image.size

    if rotation in {90, 270}:
        width, height = height, width

    with open(path, "rb") as file:
        return PdfImage(width, height, file.read(), rotation)


def can_embed_original(image: Image.Image) -> bool:
    if image_has_alpha(image) or get_exif_orientation(image) not in PAGE_ROTATION_BY_ORIENTATION:
        return False

    return image.mode in EMBEDDABLE_MODES.get(image.format, set())
