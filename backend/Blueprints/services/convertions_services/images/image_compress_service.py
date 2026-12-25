import os
import shutil

from PIL import Image

from Blueprints.services.convertions_services.images.image_animation import is_animated, save_animation
from Blueprints.services.convertions_services.images.image_loading import (
    MAX_IMAGE_PIXELS,
    get_upright_image,
    open_image,
)
from Blueprints.services.convertions_services.images.image_preservation import (
    HIGH_DEPTH_MODES,
    convert_to_opaque_image,
    convert_to_webp_mode,
    get_matching_icc_profile,
    reduce_to_8_bits,
    save_png_preserving_visual,
)


COMPRESSION_LEVELS = {"light", "balanced", "strong"}
DEFAULT_COMPRESSION_LEVEL = "balanced"
JPEG_QUALITY_BY_LEVEL = {"light": 85, "balanced": 75, "strong": 60}
WEBP_QUALITY_BY_LEVEL = {"light": 85, "balanced": 75, "strong": 60}
PNG_COLORS_BY_LEVEL = {"light": None, "balanced": 256, "strong": 128}
WEBP_METHOD = 4
COMPACT_PNG_MODES = {"1", "L", "P"}


def convert_image_compress(input_path, output_path, options=None):
    level = get_compression_level(options)

    with open_image(input_path) as image:
        if is_animated(image):
            save_compressed_animation(image, input_path, output_path, level)
        else:
            save_compressed_image(get_upright_image(image), image.format, output_path, level)

    keep_smaller_file(input_path, output_path)


def get_compression_level(options: dict | None) -> str:
    level = (options or {}).get("compression_level", DEFAULT_COMPRESSION_LEVEL)

    if level not in COMPRESSION_LEVELS:
        return DEFAULT_COMPRESSION_LEVEL

    return level


def save_compressed_animation(image: Image.Image, input_path, output_path, level: str) -> None:
    pixels = image.width * image.height * image.n_frames

    if image.format != "WEBP" or pixels > MAX_IMAGE_PIXELS:
        shutil.copyfile(input_path, output_path)
        return

    save_animation(
        image,
        output_path,
        lambda frame: frame.convert("RGBA"),
        quality=WEBP_QUALITY_BY_LEVEL[level],
        method=WEBP_METHOD,
    )


def save_compressed_image(image: Image.Image, image_format: str | None, output_path, level: str) -> None:
    if image_format in {"JPEG", "MPO"}:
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
    opaque_image = convert_to_opaque_image(image)
    opaque_image.save(
        output_path,
        "JPEG",
        quality=JPEG_QUALITY_BY_LEVEL[level],
        optimize=True,
        progressive=True,
        icc_profile=get_matching_icc_profile(image, opaque_image.mode),
    )


def save_compressed_png(image: Image.Image, output_path, level: str) -> None:
    colors = PNG_COLORS_BY_LEVEL[level]
    png_image = image if colors is None else reduce_png_colors(image, colors)
    save_png_preserving_visual(png_image, output_path, optimize=True)


def reduce_png_colors(image: Image.Image, colors: int) -> Image.Image:
    if image.mode in COMPACT_PNG_MODES:
        return image

    if image.mode in HIGH_DEPTH_MODES:
        return reduce_to_8_bits(image)

    palette_image = convert_to_webp_mode(image).quantize(colors=colors, method=Image.Quantize.FASTOCTREE)
    icc_profile = get_matching_icc_profile(image, "RGB")

    if icc_profile:
        palette_image.info["icc_profile"] = icc_profile

    return palette_image


def save_compressed_webp(image: Image.Image, output_path, level: str) -> None:
    webp_image = convert_to_webp_mode(image)
    webp_image.save(
        output_path,
        "WEBP",
        quality=WEBP_QUALITY_BY_LEVEL[level],
        method=WEBP_METHOD,
        icc_profile=get_matching_icc_profile(image, webp_image.mode),
    )


def keep_smaller_file(input_path, output_path) -> None:
    if os.path.getsize(output_path) < os.path.getsize(input_path):
        return

    shutil.copyfile(input_path, output_path)
