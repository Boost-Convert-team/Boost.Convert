import math
from dataclasses import dataclass
from typing import Iterator

import numpy
import pymupdf
from PIL import Image


OCR_DPI = 200
A4_PIXELS_AT_OCR_DPI = 1654 * 2339
MAX_OCR_PIXELS = 9_000_000
POINTS_PER_INCH = 72
MAX_SOURCE_PIXELS = 150_000_000
ANALYSIS_SIDE = 1000
BLANK_CONTRAST = 24
SIDEWAYS_SCORE_RATIO = 1.5
MIN_BAND_INK_RATIO = 0.005
MAX_SKEW_DEGREES = 6
MIN_SKEW_DEGREES = 0.4


@dataclass(frozen=True)
class OcrImage:
    image: Image.Image
    dpi: int
    image_to_visible: pymupdf.Matrix

    def rotated(self, degrees: float) -> "OcrImage":
        rotated_image = self.image.rotate(
            degrees,
            resample=Image.Resampling.BILINEAR,
            expand=True,
            fillcolor="white",
        )
        back_to_original = build_rotation_back(self.image.size, rotated_image.size, degrees)

        return OcrImage(rotated_image, self.dpi, back_to_original * self.image_to_visible)

    def is_blank(self) -> bool:
        darkest, lightest = self.image.convert("L").reduce(4).getextrema()

        return lightest - darkest < BLANK_CONTRAST


def build_rotation_back(
    original_size: tuple[int, int],
    rotated_size: tuple[int, int],
    degrees: float,
) -> pymupdf.Matrix:
    cosine = math.cos(math.radians(degrees))
    sine = math.sin(math.radians(degrees))
    to_center = pymupdf.Matrix(1, 0, 0, 1, -rotated_size[0] / 2, -rotated_size[1] / 2)
    rotation = pymupdf.Matrix(cosine, sine, -sine, cosine, 0, 0)
    from_center = pymupdf.Matrix(1, 0, 0, 1, original_size[0] / 2, original_size[1] / 2)

    return to_center * rotation * from_center


def render_ocr_image(page: pymupdf.Page, hidden_rects: list[pymupdf.Rect]) -> OcrImage:
    ensure_reasonable_images(page)
    dpi = round(choose_ocr_dpi(page))
    pixmap = page.get_pixmap(dpi=dpi, alpha=False)
    image = Image.frombytes("RGB", (pixmap.width, pixmap.height), pixmap.samples)
    points_per_pixel = POINTS_PER_INCH / dpi

    for rect in hidden_rects:
        visible_rect = rect * page.rotation_matrix / points_per_pixel
        image.paste("white", tuple(visible_rect.irect))

    image_to_visible = pymupdf.Matrix(points_per_pixel, points_per_pixel)

    return OcrImage(image, dpi, image_to_visible)


def ensure_reasonable_images(page: pymupdf.Page) -> None:
    if any(info["width"] * info["height"] > MAX_SOURCE_PIXELS for info in page.get_image_info()):
        raise ValueError(f"A imagem da página {page.number + 1} é grande demais para o OCR.")


def choose_ocr_dpi(page: pymupdf.Page) -> float:
    square_inches = max(abs(page.rect.width * page.rect.height) / POINTS_PER_INCH**2, 0.01)
    dpi_with_a4_pixels = math.sqrt(A4_PIXELS_AT_OCR_DPI / square_inches)
    highest_allowed_dpi = math.sqrt(MAX_OCR_PIXELS / square_inches)
    image_dpi = get_highest_image_dpi(page)
    wanted_dpi = max(OCR_DPI, min(image_dpi, dpi_with_a4_pixels))
    useful_dpi = max(image_dpi, dpi_with_a4_pixels)

    return max(1, min(wanted_dpi, useful_dpi, highest_allowed_dpi))


def get_highest_image_dpi(page: pymupdf.Page) -> float:
    resolutions = [
        info["width"] * POINTS_PER_INCH / max(math.hypot(info["transform"][0], info["transform"][1]), 1)
        for info in page.get_image_info()
    ]

    return max(resolutions, default=0)


def list_upright_candidates(ocr_image: OcrImage) -> Iterator[OcrImage]:
    ink = read_ink(ocr_image.image)
    quarter_turns = (1, 3, 0, 2) if has_sideways_lines(ink) else (0, 2, 1, 3)

    for quarter_turn in quarter_turns:
        yield straighten(ocr_image, ink, quarter_turn)


def straighten(ocr_image: OcrImage, ink: numpy.ndarray, quarter_turn: int) -> OcrImage:
    degrees = quarter_turn * 90 + find_skew(numpy.rot90(ink, quarter_turn))

    if abs(degrees) < MIN_SKEW_DEGREES:
        return ocr_image

    return ocr_image.rotated(degrees)


def read_ink(image: Image.Image) -> numpy.ndarray:
    reduced = image.convert("L")
    reduced.thumbnail((ANALYSIS_SIDE, ANALYSIS_SIDE), Image.Resampling.BOX)
    pixels = numpy.asarray(reduced, dtype=numpy.float32)
    paper = numpy.percentile(pixels, 90)

    return (pixels < paper * 0.75).astype(numpy.uint8)


def has_sideways_lines(ink: numpy.ndarray) -> bool:
    if count_text_bands(ink) > count_text_bands(ink.T):
        return False

    return measure_lines(ink.T) > measure_lines(ink) * SIDEWAYS_SCORE_RATIO


def count_text_bands(ink: numpy.ndarray) -> int:
    has_ink = ink.mean(axis=1) > MIN_BAND_INK_RATIO

    return int(numpy.count_nonzero(has_ink[1:] & ~has_ink[:-1]))


def measure_lines(ink: numpy.ndarray) -> float:
    margin_rows, margin_columns = (side // 20 for side in ink.shape)
    center = ink[margin_rows : ink.shape[0] - margin_rows, margin_columns : ink.shape[1] - margin_columns]
    rows = center.sum(axis=1, dtype=numpy.float64)

    return float(numpy.square(numpy.diff(rows)).sum()) / max(center.shape[1], 1)


def find_skew(ink: numpy.ndarray) -> float:
    image = Image.fromarray(ink * 255)

    coarse_skew = find_best_angle(image, numpy.arange(-MAX_SKEW_DEGREES, MAX_SKEW_DEGREES + 1, 1.0))
    fine_angles = coarse_skew + numpy.arange(-0.75, 1.0, 0.25)

    return find_best_angle(image, fine_angles)


def find_best_angle(image: Image.Image, angles: numpy.ndarray) -> float:
    scores = [measure_lines(numpy.asarray(image.rotate(float(angle))) // 255) for angle in angles]

    if max(scores) <= scores[int(numpy.argmin(numpy.abs(angles)))] * 1.05:
        return float(angles[int(numpy.argmin(numpy.abs(angles)))])

    return float(angles[int(numpy.argmax(scores))])
