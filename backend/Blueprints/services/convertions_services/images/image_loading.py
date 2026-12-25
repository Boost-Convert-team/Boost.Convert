from collections.abc import Callable, Iterator
from contextlib import contextmanager
from os import PathLike
from threading import Condition
from typing import Union

import pillow_heif
from PIL import Image, ImageOps


ImagePath = Union[str, PathLike[str]]

READABLE_FORMATS = ("JPEG", "PNG", "WEBP", "HEIF")
EXIF_ORIENTATION = 0x0112
ROTATED_ORIENTATIONS = range(2, 9)
MAX_IMAGE_PIXELS = 120_000_000
PIXELS_IN_MEMORY = 48_000_000

UNREADABLE_IMAGE_MESSAGE = (
    "Não foi possível ler a imagem. O arquivo está incompleto ou corrompido. "
    "Abra a imagem, salve uma nova cópia e envie novamente."
)
IMAGE_TOO_LARGE_MESSAGE = (
    f"A imagem tem resolução grande demais. O limite é de {MAX_IMAGE_PIXELS // 1_000_000} megapixels. "
    "Reduza a imagem e envie novamente."
)


class PixelBudget:
    """Limita os pixels abertos ao mesmo tempo, para conversões simultâneas não esgotarem a memória."""

    def __init__(self, capacity: int) -> None:
        self.capacity = capacity
        self.available = capacity
        self.condition = Condition()

    @contextmanager
    def reserve(self, pixels: int) -> Iterator[None]:
        amount = min(max(pixels, 1), self.capacity)

        with self.condition:
            self.condition.wait_for(lambda: self.available >= amount)
            self.available -= amount

        try:
            yield
        finally:
            with self.condition:
                self.available += amount
                self.condition.notify_all()


pixel_budget = PixelBudget(PIXELS_IN_MEMORY)


def register_heif_support() -> None:
    pillow_heif.register_heif_opener()


@contextmanager
def open_image(
    input_path: ImagePath,
    memory_weight: int = 1,
    get_output_pixels: Callable[[tuple[int, int]], int] | None = None,
) -> Iterator[Image.Image]:
    register_heif_support()

    with open_image_header(input_path) as image:
        ensure_supported_resolution(image.size)
        pixels = image.width * image.height * getattr(image, "n_frames", 1) * memory_weight

        if get_output_pixels is not None:
            pixels += get_output_pixels(image.size)

        with pixel_budget.reserve(pixels):
            load_pixels(image)
            yield image


def open_image_header(input_path: ImagePath) -> Image.Image:
    try:
        return Image.open(input_path, formats=READABLE_FORMATS)
    except Image.DecompressionBombError as error:
        raise ValueError(IMAGE_TOO_LARGE_MESSAGE) from error
    except (OSError, SyntaxError, ValueError) as error:
        raise ValueError(UNREADABLE_IMAGE_MESSAGE) from error


def ensure_supported_resolution(size: tuple[int, int]) -> None:
    width, height = size

    if width * height > MAX_IMAGE_PIXELS:
        raise ValueError(IMAGE_TOO_LARGE_MESSAGE)


def load_pixels(image: Image.Image) -> None:
    try:
        image.load()
    except (OSError, SyntaxError, ValueError, EOFError, RuntimeError) as error:
        raise ValueError(UNREADABLE_IMAGE_MESSAGE) from error


def get_exif_orientation(image: Image.Image) -> int:
    try:
        return image.getexif().get(EXIF_ORIENTATION, 1)
    except Exception:
        return 1


def get_upright_image(image: Image.Image) -> Image.Image:
    if get_exif_orientation(image) not in ROTATED_ORIENTATIONS:
        return image

    return ImageOps.exif_transpose(image)
