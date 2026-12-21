import os
import shutil

from PIL import Image, ImageOps

from Blueprints.services.convertions_services.images.image_preservation import (
    flatten_transparency_on_white,
    image_has_alpha,
)


COMPRESSION_LEVELS = {"light", "balanced", "strong"}
DEFAULT_COMPRESSION_LEVEL = "balanced"
JPEG_QUALITY_BY_LEVEL = {"light": 85, "balanced": 75, "strong": 60}
WEBP_QUALITY_BY_LEVEL = {"light": 85, "balanced": 75, "strong": 60}
PNG_COLORS_BY_LEVEL = {"light": None, "balanced": 256, "strong": 128}


def convert_image_compress(input_path, output_path, options=None):
    level = get_compression_level(options)

    with Image.open(input_path) as image:
        upright_image = ImageOps.exif_transpose(image)
        save_compressed_image(upright_image, image.format, output_path, level)

    keep_smaller_file(input_path, output_path)


def get_compression_level(options: dict | None) -> str:
    level = (options or {}).get("compression_level", DEFAULT_COMPRESSION_LEVEL)

    if level not in COMPRESSION_LEVELS:
        return DEFAULT_COMPRESSION_LEVEL

    return level


def save_compressed_image(image: Image.Image, image_format: str | None, output_path, level: str) -> None:
    if image_format == "JPEG":
        save_compressed_jpeg(image, output_path, level)
        return

    if image_format == "PNG":
        save_compressed_png(image, output_path, level)
        return

    if image_format == "WEBP":
        save_compressed_webp(image, output_path, level)
        return

    raise ValueError("Formato invalido. Permitidos: jpg, jpeg, png, webp")


def save_compressed_jpeg(image: Image.Image, output_path, level: str) -> None:
    rgb_image = flatten_transparency_on_white(image) if image_has_alpha(image) else image.convert("RGB")
    rgb_image.save(
        output_path,
        "JPEG",
        quality=JPEG_QUALITY_BY_LEVEL[level],
        optimize=True,
        progressive=True,
        icc_profile=image.info.get("icc_profile"),
    )


def save_compressed_png(image: Image.Image, output_path, level: str) -> None:
    colors = PNG_COLORS_BY_LEVEL[level]
    png_image = image if colors is None else reduce_png_colors(image, colors)
    png_image.save(output_path, "PNG", optimize=True)


def reduce_png_colors(image: Image.Image, colors: int) -> Image.Image:
    if image.mode == "P":
        return image

    source_image = image.convert("RGBA") if image_has_alpha(image) else image.convert("RGB")

    return source_image.quantize(colors=colors, method=Image.Quantize.FASTOCTREE)


def save_compressed_webp(image: Image.Image, output_path, level: str) -> None:
    webp_image = image.convert("RGBA") if image_has_alpha(image) else image.convert("RGB")
    webp_image.save(
        output_path,
        "WEBP",
        quality=WEBP_QUALITY_BY_LEVEL[level],
        method=6,
        icc_profile=image.info.get("icc_profile"),
    )


def keep_smaller_file(input_path, output_path) -> None:
    if os.path.getsize(output_path) < os.path.getsize(input_path):
        return

    shutil.copyfile(input_path, output_path)
