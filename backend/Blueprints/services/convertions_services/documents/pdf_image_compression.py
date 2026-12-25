import io
import math
from dataclasses import dataclass

import pymupdf
from PIL import Image


POINTS_PER_INCH = 72
DPI_TOLERANCE = 1.15
PHOTO_PAGE_MAX_DPI = 100
PHOTO_PAGE_INCHES = 14
MAX_IMAGE_PIXELS = 80_000_000
MIN_IMAGE_BYTES = 8 * 1024
MAX_KEPT_SIZE_RATIO = 0.9
DEFAULT_COMPRESSION_LEVEL = "balanced"
JPEG_MODES = {1: "L", 3: "RGB"}
DEVICE_COLOR_SPACES = {"L": "/DeviceGray", "RGB": "/DeviceRGB"}
KEPT_COLOR_SPACES = {"DeviceGray", "DeviceRGB", "ICCBased", "CalGray", "CalRGB"}
REPLACED_COLOR_SPACES = {"", "Indexed"}
FAX_FILTERS = {"CCITTFaxDecode", "JBIG2Decode"}
UNSAFE_IMAGE_KEYS = ("Mask", "Decode", "SMaskInData")

ImageSize = tuple[int, int]


@dataclass(frozen=True)
class CompressionLevel:
    dpi: int
    jpeg_quality: int


@dataclass(frozen=True)
class PdfImage:
    xref: int
    size: ImageSize
    bits_per_component: int
    color_space: str
    filters: str
    displayed_dpi: float


COMPRESSION_LEVELS = {
    "light": CompressionLevel(dpi=200, jpeg_quality=80),
    "balanced": CompressionLevel(dpi=150, jpeg_quality=70),
    "strong": CompressionLevel(dpi=120, jpeg_quality=50),
}


def compress_images(document: pymupdf.Document, level: CompressionLevel) -> None:
    images = find_images(document)

    for image in images:
        if can_become_jpeg(document, image):
            compress_image(document, image, level)

    if any(is_loose_black_and_white(image) for image in images):
        document.rewrite_images(color=False, gray=False, bitonal=True)


def find_images(document: pymupdf.Document) -> list[PdfImage]:
    images: dict[int, PdfImage] = {}

    for page in document:
        displayed_dpi_by_size = get_displayed_dpi_by_size(page)

        for xref, _mask, width, height, bits, color_space, _alternate, _name, filters in page.get_images():
            displayed_dpi = displayed_dpi_by_size.get((width, height))

            if displayed_dpi is None or displayed_dpi >= get_known_dpi(images, xref):
                continue

            images[xref] = PdfImage(xref, (width, height), bits, color_space, filters, displayed_dpi)

    return list(images.values())


def get_known_dpi(images: dict[int, PdfImage], xref: int) -> float:
    return images[xref].displayed_dpi if xref in images else math.inf


def get_displayed_dpi_by_size(page: pymupdf.Page) -> dict[ImageSize, float]:
    dpi_by_size: dict[ImageSize, float] = {}

    for info in page.get_image_info():
        size = (info["width"], info["height"])
        dpi_by_size[size] = min(dpi_by_size.get(size, math.inf), get_displayed_dpi(info))

    return dpi_by_size


def get_displayed_dpi(image_info: dict) -> float:
    a, b, c, d, _e, _f = image_info["transform"]
    horizontal_dpi = image_info["width"] * POINTS_PER_INCH / max(math.hypot(a, b), 0.01)
    vertical_dpi = image_info["height"] * POINTS_PER_INCH / max(math.hypot(c, d), 0.01)

    return min(horizontal_dpi, vertical_dpi)


def is_loose_black_and_white(image: PdfImage) -> bool:
    return image.bits_per_component == 1 and image.filters not in FAX_FILTERS


def can_become_jpeg(document: pymupdf.Document, image: PdfImage) -> bool:
    if image.bits_per_component != 8 or has_unsafe_keys(document, image.xref):
        return False

    if image.size[0] * image.size[1] > MAX_IMAGE_PIXELS:
        return False

    if image.color_space not in KEPT_COLOR_SPACES | REPLACED_COLOR_SPACES:
        return False

    return len(document.xref_stream_raw(image.xref) or b"") >= MIN_IMAGE_BYTES


def has_unsafe_keys(document: pymupdf.Document, xref: int) -> bool:
    if any(document.xref_get_key(xref, key)[0] != "null" for key in UNSAFE_IMAGE_KEYS):
        return True

    return document.xref_get_key(xref, "SMask/Matte")[0] != "null"


def compress_image(document: pymupdf.Document, image: PdfImage, level: CompressionLevel) -> None:
    target_size = get_target_size(image, level)
    picture = read_picture(document, image, target_size)

    if picture is None:
        return

    if picture.size != target_size:
        picture = picture.resize(target_size, Image.Resampling.LANCZOS, reducing_gap=2)

    jpeg = encode_jpeg(picture, level)

    if len(jpeg) < len(document.xref_stream_raw(image.xref)) * MAX_KEPT_SIZE_RATIO:
        replace_image(document, image, jpeg, picture)


def get_target_size(image: PdfImage, level: CompressionLevel) -> ImageSize:
    scale = get_scale(image, level)

    if scale * DPI_TOLERANCE >= 1:
        return image.size

    width, height = image.size

    return max(1, round(width * scale)), max(1, round(height * scale))


# Foto de celular em PDF costuma virar uma página gigante, de 1 pixel por ponto.
def get_scale(image: PdfImage, level: CompressionLevel) -> float:
    if image.displayed_dpi <= PHOTO_PAGE_MAX_DPI:
        return level.dpi * PHOTO_PAGE_INCHES / max(image.size)

    return level.dpi / image.displayed_dpi


def read_picture(document: pymupdf.Document, image: PdfImage, target_size: ImageSize) -> Image.Image | None:
    if image.filters == "DCTDecode":
        return read_jpeg(document.xref_stream_raw(image.xref), target_size)

    pixmap = pymupdf.Pixmap(document, image.xref)
    mode = JPEG_MODES.get(pixmap.n)

    if mode is None or pixmap.alpha:
        return None

    return Image.frombytes(mode, (pixmap.width, pixmap.height), pixmap.samples)


def read_jpeg(jpeg: bytes, target_size: ImageSize) -> Image.Image | None:
    try:
        picture = Image.open(io.BytesIO(jpeg))
        picture.draft(None, target_size)
        picture.load()
    except (OSError, Image.DecompressionBombError):
        return None

    return picture if picture.mode in JPEG_MODES.values() else None


def encode_jpeg(picture: Image.Image, level: CompressionLevel) -> bytes:
    buffer = io.BytesIO()
    picture.save(buffer, "JPEG", quality=level.jpeg_quality, optimize=True, progressive=True)

    return buffer.getvalue()


def replace_image(document: pymupdf.Document, image: PdfImage, jpeg: bytes, picture: Image.Image) -> None:
    xref = image.xref

    document.update_stream(xref, jpeg, new=True, compress=False)
    document.xref_set_key(xref, "Filter", "/DCTDecode")
    document.xref_set_key(xref, "DecodeParms", "null")
    document.xref_set_key(xref, "Width", str(picture.width))
    document.xref_set_key(xref, "Height", str(picture.height))
    document.xref_set_key(xref, "BitsPerComponent", "8")

    if image.color_space in REPLACED_COLOR_SPACES:
        document.xref_set_key(xref, "ColorSpace", DEVICE_COLOR_SPACES[picture.mode])
