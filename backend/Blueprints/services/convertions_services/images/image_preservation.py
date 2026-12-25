import base64
import io
from dataclasses import dataclass

from PIL import Image, ImageCms

from Blueprints.services.convertions_services.images.image_loading import (
    ROTATED_ORIENTATIONS,
    ImagePath,
    get_exif_orientation,
    get_upright_image,
    open_image,
    register_heif_support,
)


HIGH_DEPTH_MODES = {"I", "I;16", "I;16B", "I;16L", "I;16N"}
WEBP_MAX_SIDE = 16383
WEBP_LOSSLESS_MAX_PIXELS = 50_000_000
WEBP_LOSSLESS_MEMORY_WEIGHT = 4
FAST_WEBP_MIN_PIXELS = 24_000_000
EMBEDDED_JPEG_QUALITY = 95


@dataclass(frozen=True)
class EncodedImage:
    width: int
    height: int
    content: bytes


def embed_raster_image_in_svg(input_path: ImagePath, output_path: ImagePath, mime_type: str) -> None:
    """Wrap raster pixels in SVG without vector tracing.

    Example: embed_raster_image_in_svg("logo.png", "logo.svg", "image/png")
    """

    with open_image(input_path) as image:
        encoded_image = encode_upright_image(image, input_path, mime_type)

    svg_text = _build_embedded_svg(mime_type, encoded_image)

    with open(output_path, "w", encoding="utf-8") as file:
        file.write(svg_text)


def encode_upright_image(image: Image.Image, input_path: ImagePath, mime_type: str) -> EncodedImage:
    if get_exif_orientation(image) not in ROTATED_ORIENTATIONS:
        with open(input_path, "rb") as file:
            return EncodedImage(image.width, image.height, file.read())

    upright_image = get_upright_image(image)
    buffer = io.BytesIO()

    if mime_type == "image/png":
        save_png_preserving_visual(upright_image, buffer)
    else:
        save_jpeg_preserving_visual(upright_image, buffer, EMBEDDED_JPEG_QUALITY)

    return EncodedImage(upright_image.width, upright_image.height, buffer.getvalue())


def convert_image_to_jpeg(input_path: ImagePath, output_path: ImagePath, quality: int) -> None:
    with open_image(input_path) as image:
        save_jpeg_preserving_visual(get_upright_image(image), output_path, quality)


def convert_image_to_png(input_path: ImagePath, output_path: ImagePath) -> None:
    with open_image(input_path) as image:
        save_png_preserving_visual(get_upright_image(image), output_path)


def convert_image_to_webp(input_path: ImagePath, output_path: ImagePath) -> None:
    with open_image(input_path, WEBP_LOSSLESS_MEMORY_WEIGHT) as image:
        save_webp_lossless(get_upright_image(image), output_path)


def save_jpeg_preserving_visual(image: Image.Image, output_path, quality: int = 100) -> None:
    """Save JPEG with minimal avoidable visual degradation.

    Example: save_jpeg_preserving_visual(image, "photo.jpg", 95)
    """
    opaque_image = convert_to_opaque_image(image)
    opaque_image.save(
        output_path,
        "JPEG",
        quality=quality,
        optimize=True,
        subsampling=0,
        icc_profile=get_matching_icc_profile(image, opaque_image.mode),
    )


def save_png_preserving_visual(image: Image.Image, output_path, **save_options: object) -> None:
    png_image = convert_cmyk_to_rgb(image) if image.mode == "CMYK" else image
    png_image.save(
        output_path,
        "PNG",
        icc_profile=get_matching_icc_profile(image, png_image.mode),
        **save_options,
    )


def save_webp_lossless(image: Image.Image, output_path: ImagePath) -> None:
    """Save WebP without lossy quality loss or alpha removal.

    Example: save_webp_lossless(image, "image.webp")
    """
    pixels = image.width * image.height
    ensure_webp_size(image.size)

    if pixels > WEBP_LOSSLESS_MAX_PIXELS:
        raise ValueError(
            f"A imagem é grande demais para WebP sem perdas. O limite é de "
            f"{WEBP_LOSSLESS_MAX_PIXELS // 1_000_000} megapixels. Reduza a imagem e envie novamente."
        )

    webp_image = convert_to_webp_mode(image)
    webp_image.save(
        output_path,
        "WEBP",
        lossless=True,
        method=0 if pixels > FAST_WEBP_MIN_PIXELS else 6,
        exact=True,
        icc_profile=get_matching_icc_profile(image, webp_image.mode),
    )


def ensure_webp_size(size: tuple[int, int]) -> None:
    if max(size) > WEBP_MAX_SIDE:
        raise ValueError(f"O formato WebP aceita no máximo {WEBP_MAX_SIDE} px de lado. Reduza a imagem.")


def image_has_alpha(image: Image.Image) -> bool:
    return image.has_transparency_data


def convert_to_opaque_image(image: Image.Image) -> Image.Image:
    if image_has_alpha(image):
        return flatten_transparency_on_white(image)

    if image.mode in {"RGB", "L"}:
        return image

    if image.mode == "1":
        return image.convert("L")

    if image.mode in HIGH_DEPTH_MODES:
        return reduce_to_8_bits(image)

    if image.mode == "CMYK":
        return convert_cmyk_to_rgb(image)

    return image.convert("RGB")


def convert_to_webp_mode(image: Image.Image) -> Image.Image:
    if not image_has_alpha(image):
        return convert_to_opaque_image(image)

    return image if image.mode == "RGBA" else image.convert("RGBA")


def flatten_transparency_on_white(image: Image.Image) -> Image.Image:
    rgba_image = image if image.mode == "RGBA" else image.convert("RGBA")
    background = Image.new("RGB", rgba_image.size, "white")
    background.paste(rgba_image, mask=rgba_image)

    return background


def reduce_to_8_bits(image: Image.Image) -> Image.Image:
    return image.convert("I").point(lambda value: value * (1 / 256)).convert("L")


def convert_cmyk_to_rgb(image: Image.Image) -> Image.Image:
    icc_profile = image.info.get("icc_profile")

    if not icc_profile:
        return image.convert("RGB")

    try:
        return ImageCms.profileToProfile(
            image,
            ImageCms.ImageCmsProfile(io.BytesIO(icc_profile)),
            ImageCms.createProfile("sRGB"),
            outputMode="RGB",
        )
    except (ImageCms.PyCMSError, OSError):
        return image.convert("RGB")


def get_matching_icc_profile(image: Image.Image, output_mode: str) -> bytes | None:
    icc_profile = image.info.get("icc_profile")

    if not icc_profile:
        return None

    expected_color_space = b"GRAY" if output_mode in {"1", "L", "LA", "I;16"} else b"RGB "

    return icc_profile if icc_profile[16:20] == expected_color_space else None


def _build_embedded_svg(mime_type: str, encoded_image: EncodedImage) -> str:
    width, height = encoded_image.width, encoded_image.height
    image_data = base64.b64encode(encoded_image.content).decode("ascii")

    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" '
        f'viewBox="0 0 {width} {height}">'
        f'<image width="{width}" height="{height}" href="data:{mime_type};base64,{image_data}"/>'
        "</svg>"
    )
