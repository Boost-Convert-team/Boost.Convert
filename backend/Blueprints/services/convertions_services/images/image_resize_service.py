from PIL import Image, ImageOps

from Blueprints.services.convertions_services.images.image_preservation import (
    flatten_transparency_on_white,
    image_has_alpha,
)


RESIZE_MODES = {"percent", "dimensions"}
DEFAULT_RESIZE_MODE = "percent"
MAX_OUTPUT_SIDE = 10000
JPEG_QUALITY = 92
WEBP_QUALITY = 90


def convert_image_resize(input_path, output_path, options=None):
    options = options or {}

    with Image.open(input_path) as image:
        upright_image = ImageOps.exif_transpose(image)
        target_size = get_target_size(upright_image.size, options)
        resized_image = upright_image.resize(target_size, Image.Resampling.LANCZOS)
        save_resized_image(resized_image, image.format, output_path, image.info.get("icc_profile"))


def get_target_size(size: tuple[int, int], options: dict) -> tuple[int, int]:
    mode = options.get("resize_mode", DEFAULT_RESIZE_MODE)

    if mode not in RESIZE_MODES:
        mode = DEFAULT_RESIZE_MODE

    if mode == "percent":
        target_size = scale_by_percent(size, read_positive_int(options, "resize_percent"))
    else:
        target_size = fit_dimensions(
            size,
            read_positive_int(options, "resize_width"),
            read_positive_int(options, "resize_height"),
        )

    return ensure_output_size(target_size)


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


def save_resized_image(image: Image.Image, image_format: str | None, output_path, icc_profile: bytes | None) -> None:
    if image_format == "JPEG":
        rgb_image = flatten_transparency_on_white(image) if image_has_alpha(image) else image.convert("RGB")
        rgb_image.save(
            output_path,
            "JPEG",
            quality=JPEG_QUALITY,
            subsampling=0,
            optimize=True,
            icc_profile=icc_profile,
        )
        return

    if image_format == "PNG":
        image.save(output_path, "PNG", optimize=True)
        return

    if image_format == "WEBP":
        image.save(
            output_path,
            "WEBP",
            quality=WEBP_QUALITY,
            method=6,
            icc_profile=icc_profile,
        )
        return

    raise ValueError("Formato invalido. Permitidos: jpg, jpeg, png, webp")
