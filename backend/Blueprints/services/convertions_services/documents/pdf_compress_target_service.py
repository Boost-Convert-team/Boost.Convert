import math
import os
import shutil
import tempfile
from dataclasses import dataclass
from pathlib import Path

import pymupdf

from Blueprints.services.convertions_services.documents.pdf_document import choose_garbage_level, open_pdf
from Blueprints.services.convertions_services.documents.pdf_image_compression import (
    CompressionLevel,
    PdfImage,
    can_become_jpeg,
    compress_image,
    compress_images,
    find_images,
    is_loose_black_and_white,
)
from Blueprints.services.convertions_services.documents.pdf_process import BYTES_PER_MB, in_own_process
from Blueprints.services.convertions_services.documents.size_limits import BYTES_PER_LIMIT_MB, parse_size_limit


DEFAULT_TARGET_SIZE_MB = "5"
SAMPLE_IMAGES = 5
ESTIMATE_TOLERANCE = 1.05
TARGET_LEVELS = (
    CompressionLevel(dpi=300, jpeg_quality=85),
    CompressionLevel(dpi=250, jpeg_quality=80),
    CompressionLevel(dpi=200, jpeg_quality=80),
    CompressionLevel(dpi=200, jpeg_quality=70),
    CompressionLevel(dpi=170, jpeg_quality=70),
    CompressionLevel(dpi=150, jpeg_quality=70),
    CompressionLevel(dpi=150, jpeg_quality=60),
    CompressionLevel(dpi=130, jpeg_quality=60),
    CompressionLevel(dpi=120, jpeg_quality=50),
    CompressionLevel(dpi=110, jpeg_quality=45),
    CompressionLevel(dpi=100, jpeg_quality=40),
    CompressionLevel(dpi=90, jpeg_quality=35),
)
LOWEST_LEVEL = TARGET_LEVELS[-1]


@dataclass(frozen=True)
class ImageSample:
    images: list[PdfImage]
    images_bytes: int
    all_images_bytes: int
    other_bytes: int


@in_own_process(above_bytes=1 * BYTES_PER_MB)
def convert_pdf_compress_target(input_path, output_path, options=None):
    size_limit = parse_size_limit((options or {}).get("target_size_mb", DEFAULT_TARGET_SIZE_MB))

    with tempfile.TemporaryDirectory(prefix="boost-pdf-") as temp_dir:
        lossless_path = Path(temp_dir) / "sem_perda.pdf"
        reduced_path = Path(temp_dir) / "reduzido.pdf"

        fitting_path = find_fitting_pdf(Path(input_path), lossless_path, reduced_path, size_limit)
        shutil.copyfile(fitting_path, output_path)


def find_fitting_pdf(input_path: Path, lossless_path: Path, reduced_path: Path, size_limit: int) -> Path:
    with open_pdf(input_path) as document:
        if get_size(input_path) <= size_limit:
            return input_path

        save_without_loss(document, lossless_path)

    smallest_path = min(input_path, lossless_path, key=get_size)

    if get_size(smallest_path) <= size_limit:
        return smallest_path

    reduce_images_to_fit(smallest_path, reduced_path, size_limit)

    return reduced_path


def save_without_loss(document: pymupdf.Document, path: Path) -> None:
    if any(is_loose_black_and_white(image) for image in find_images(document)):
        document.rewrite_images(color=False, gray=False, bitonal=True)

    save_pdf(document, path)


def save_pdf(document: pymupdf.Document, path: Path) -> None:
    document.save(
        path,
        garbage=choose_garbage_level(document),
        deflate=True,
        deflate_images=True,
        deflate_fonts=True,
        use_objstms=1,
        encryption=pymupdf.PDF_ENCRYPT_KEEP,
    )


def reduce_images_to_fit(source_path: Path, reduced_path: Path, size_limit: int) -> None:
    sample = pick_sample(source_path)

    if not sample.images:
        raise ValueError(build_too_big_message(size_limit, get_size(source_path)))

    correction = 1.0

    for level in TARGET_LEVELS:
        estimated_size = estimate_size(source_path, sample, level)

        if level != LOWEST_LEVEL and estimated_size * correction > size_limit * ESTIMATE_TOLERANCE:
            continue

        save_with_level(source_path, reduced_path, level)
        reduced_size = get_size(reduced_path)

        if reduced_size <= size_limit:
            return

        correction = reduced_size / estimated_size

    raise ValueError(build_too_big_message(size_limit, reduced_size))


def pick_sample(source_path: Path) -> ImageSample:
    with open_pdf(source_path) as document:
        images = [image for image in find_images(document) if can_become_jpeg(document, image)]
        images.sort(key=lambda image: get_image_bytes(document, image))
        step = max(1, math.ceil(len(images) / SAMPLE_IMAGES))
        sampled_images = images[step // 2::step]
        all_images_bytes = sum(get_image_bytes(document, image) for image in images)

        return ImageSample(
            images=sampled_images,
            images_bytes=sum(get_image_bytes(document, image) for image in sampled_images),
            all_images_bytes=all_images_bytes,
            other_bytes=get_size(source_path) - all_images_bytes,
        )


def estimate_size(source_path: Path, sample: ImageSample, level: CompressionLevel) -> float:
    with open_pdf(source_path) as document:
        for image in sample.images:
            compress_image(document, image, level)

        reduced_bytes = sum(get_image_bytes(document, image) for image in sample.images)

    return sample.other_bytes + sample.all_images_bytes * reduced_bytes / sample.images_bytes


def get_image_bytes(document: pymupdf.Document, image: PdfImage) -> int:
    return len(document.xref_stream_raw(image.xref))


def save_with_level(source_path: Path, reduced_path: Path, level: CompressionLevel) -> None:
    with open_pdf(source_path) as document:
        compress_images(document, level)
        save_pdf(document, reduced_path)


def get_size(path: Path) -> int:
    return os.path.getsize(path)


def build_too_big_message(size_limit: int, smallest_size: int) -> str:
    return (
        f"Não foi possível chegar a {format_megabytes(size_limit)} sem prejudicar a leitura. "
        f"O menor tamanho possível foi {format_megabytes(smallest_size)}. "
        "Para enviar em partes, use a ferramenta Dividir PDF por Tamanho."
    )


def format_megabytes(size: int) -> str:
    hundredths = math.ceil(size * 100 / BYTES_PER_LIMIT_MB)

    return f"{hundredths / 100:.2f}".rstrip("0").rstrip(".").replace(".", ",") + " MB"
