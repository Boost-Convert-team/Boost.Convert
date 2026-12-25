from PIL import Image

from Blueprints.services.convertions_services.images.image_animation import is_animated, save_animation
from Blueprints.services.convertions_services.images.image_loading import (
    get_upright_image,
    open_image,
)
from Blueprints.services.convertions_services.images.image_preservation import (
    HIGH_DEPTH_MODES,
    convert_to_opaque_image,
    get_matching_icc_profile,
    image_has_alpha,
    save_png_preserving_visual,
)


RESIZE_MODES = {"percent", "dimensions"}
DEFAULT_RESIZE_MODE = "percent"
MAX_OUTPUT_SIDE = 10000
JPEG_QUALITY = 92
WEBP_QUALITY = 90
WEBP_METHOD = 4


def convert_image_resize(input_path, output_path, options=None):
    options = options or {}

    def get_output_pixels(size: tuple[int, int]) -> int:
        return estimate_output_pixels(size, options)

    with open_image(input_path, get_output_pixels=get_output_pixels) as image:
        upright_image = get_upright_image(image)
        target_size = get_target_size(upright_image.size, options)

        if is_animated(image):
            save_resized_animation(image, target_size, output_path)
            return

        save_resized_image(resize_image(upright_image, target_size), image.format, output_path)


def resize_image(image: Image.Image, target_size: tuple[int, int]) -> Image.Image:
    return convert_to_resizable_mode(image).resize(target_size, Image.Resampling.LANCZOS)


def convert_to_resizable_mode(image: Image.Image) -> Image.Image:
    if image_has_alpha(image):
        return image if image.mode in {"RGBA", "LA"} else image.convert("RGBA")

    if image.mode in HIGH_DEPTH_MODES:
        return image

    return convert_to_opaque_image(image)


def save_resized_animation(image: Image.Image, target_size: tuple[int, int], output_path) -> None:
    save_options = {"quality": WEBP_QUALITY, "method": WEBP_METHOD} if image.format == "WEBP" else {}
    save_animation(
        image,
        output_path,
        lambda frame: resize_image(frame.convert("RGBA"), target_size),
        **save_options,
    )


def estimate_output_pixels(size: tuple[int, int], options: dict) -> int:
    upright_size = scale_size(size, options)
    rotated_size = scale_size(size[::-1], options)

    return max(upright_size[0] * upright_size[1], rotated_size[0] * rotated_size[1])


def get_target_size(size: tuple[int, int], options: dict) -> tuple[int, int]:
    return ensure_output_size(scale_size(size, options))


def scale_size(size: tuple[int, int], options: dict) -> tuple[int, int]:
    mode = options.get("resize_mode", DEFAULT_RESIZE_MODE)

    if mode not in RESIZE_MODES:
        mode = DEFAULT_RESIZE_MODE

    if mode == "percent":
        return scale_by_percent(size, read_positive_int(options, "resize_percent"))

    return fit_dimensions(
        size,
        read_positive_int(options, "resize_width"),
        read_positive_int(options, "resize_height"),
    )


def read_positive_int(options: dict, name: str) -> int:
    try:
        return max(0, int(options.get(name, 0)))
    except (TypeError, ValueError):
        return 0


def scale_by_percent(size: tuple[int, int], percent: int) -> tuple[int, int]:
    if percent <= 0:
        raise ValueError("Informe uma porcentagem maior que zero.")

    width, height = size

    return round(width * percent / 100), round(height * percent / 100)


def fit_dimensions(size: tuple[int, int], target_width: int, target_height: int) -> tuple[int, int]:
    width, height = size

    if not target_width and not target_height:
        raise ValueError("Informe a largura, a altura ou as duas.")

    if not target_height:
        scale = target_width / width
    elif not target_width:
        scale = target_height / height
    else:
        scale = min(target_width / width, target_height / height)

    return round(width * scale), round(height * scale)


def ensure_output_size(size: tuple[int, int]) -> tuple[int, int]:
    width, height = max(1, size[0]), max(1, size[1])

    if max(width, height) > MAX_OUTPUT_SIDE:
        raise ValueError(f"A imagem final passaria de {MAX_OUTPUT_SIDE} px. Escolha um tamanho menor.")

    return width, height


def save_resized_image(image: Image.Image, image_format: str | None, output_path) -> None:
    if image_format in {"JPEG", "MPO"}:
        image.save(
            output_path,
            "JPEG",
            quality=JPEG_QUALITY,
            subsampling=0,
            optimize=True,
            icc_profile=get_matching_icc_profile(image, image.mode),
        )
        return

    if image_format == "PNG":
        save_png_preserving_visual(image, output_path)
        return

    if image_format == "WEBP":
        image.save(
            output_path,
            "WEBP",
            quality=WEBP_QUALITY,
            method=WEBP_METHOD,
            icc_profile=get_matching_icc_profile(image, image.mode),
        )
        return

    raise ValueError("Formato invalido. Permitidos: jpg, jpeg, png, webp")
