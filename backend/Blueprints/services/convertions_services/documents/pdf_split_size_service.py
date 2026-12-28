import os
import tempfile
import zipfile
from bisect import bisect_right
from dataclasses import dataclass
from itertools import accumulate
from pathlib import Path
from typing import Iterator, Sequence

import pymupdf

from Blueprints.services.convertions_services.documents.pdf_document import open_pdf
from Blueprints.services.convertions_services.documents.pdf_outline import OutlineEntry
from Blueprints.services.convertions_services.documents.pdf_process import BYTES_PER_MB, in_own_process
from Blueprints.services.convertions_services.documents.pdf_split_service import build_split_pdf
from Blueprints.services.convertions_services.documents.size_limits import BYTES_PER_LIMIT_MB, parse_size_limit
from Blueprints.services.convertions_services.naming.name_words import NameWords
from Blueprints.services.convertions_services.naming.output_names import (
    get_part_filename,
    read_document_name,
    read_name_words,
)


DEFAULT_MAX_SIZE_MB = "5"
MAX_GUIDED_ATTEMPTS = 6
TARGET_FILL = 0.99
GOOD_ENOUGH_FILL = 0.98


@dataclass(frozen=True)
class SplitPlan:
    source_pdf: pymupdf.Document
    outline: list[OutlineEntry]
    estimated_offsets: list[float]
    max_bytes: int


@dataclass(frozen=True)
class Measurement:
    end_page: int
    size: int


@in_own_process(above_bytes=2 * BYTES_PER_MB)
def convert_pdf_split_size(input_path, output_path, options=None):
    max_bytes = parse_size_limit((options or {}).get("max_size_mb") or DEFAULT_MAX_SIZE_MB)
    document_name = read_document_name(options)
    words = read_name_words(options)

    with open_pdf(input_path) as source_pdf:
        if os.path.getsize(input_path) <= max_bytes:
            write_parts_archive(output_path, document_name, [input_path], words)
            return

        plan = SplitPlan(
            source_pdf,
            source_pdf.get_toc(),
            estimate_page_offsets(source_pdf, os.path.getsize(input_path)),
            max_bytes,
        )

        with tempfile.TemporaryDirectory(prefix="boost-partes-") as temp_dir:
            part_paths = save_parts(build_parts(plan), Path(temp_dir))
            write_parts_archive(output_path, document_name, part_paths, words)


def save_parts(parts: Iterator[bytes], directory: Path) -> list[Path]:
    part_paths = []

    for part_number, content in enumerate(parts, start=1):
        part_path = directory / f"{part_number}.pdf"
        part_path.write_bytes(content)
        part_paths.append(part_path)

    return part_paths


def write_parts_archive(
    output_path: str | os.PathLike[str],
    document_name: str,
    part_paths: Sequence[str | os.PathLike[str]],
    words: NameWords,
) -> None:
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_STORED) as archive:
        for part_number, part_path in enumerate(part_paths, start=1):
            filename = get_part_filename(document_name, part_number, len(part_paths), words)
            archive.write(part_path, filename)


def estimate_page_offsets(document: pymupdf.Document, file_size: int) -> list[float]:
    seen_xrefs = set()
    page_sizes = []

    for page_index in range(document.page_count):
        new_xrefs = find_page_streams(document, page_index) - seen_xrefs
        seen_xrefs |= new_xrefs
        page_sizes.append(sum(len(document.xref_stream_raw(xref)) for xref in new_xrefs))

    scale = file_size / max(1, sum(page_sizes))

    return [offset * scale for offset in accumulate(page_sizes, initial=0)]


def find_page_streams(document: pymupdf.Document, page_index: int) -> set[int]:
    images = document.get_page_images(page_index)
    image_xrefs = {xref for image_xref, mask_xref, *_details in images for xref in (image_xref, mask_xref)}
    xrefs = image_xrefs | set(document[page_index].get_contents())

    return {xref for xref in xrefs if xref > 0 and document.xref_is_stream(xref)}


def build_parts(plan: SplitPlan) -> Iterator[bytes]:
    first_page = 0

    while first_page < plan.source_pdf.page_count:
        end_page, content = build_largest_part(plan, first_page)
        yield content
        first_page = end_page


def build_largest_part(plan: SplitPlan, first_page: int) -> tuple[int, bytes]:
    fitting_end = first_page
    exceeding_end = plan.source_pdf.page_count + 1
    fitting_content = b""
    measurements = []

    while exceeding_end - fitting_end > 1 and len(fitting_content) < plan.max_bytes * GOOD_ENOUGH_FILL:
        if len(measurements) < MAX_GUIDED_ATTEMPTS:
            guessed_end = guess_end_page(plan, first_page, measurements)
        else:
            guessed_end = (fitting_end + exceeding_end) // 2

        end_page = min(max(guessed_end, fitting_end + 1), exceeding_end - 1)
        content = build_split_pdf(plan.source_pdf, list(range(first_page, end_page)), plan.outline)
        measurements.append(Measurement(end_page, len(content)))

        if len(content) <= plan.max_bytes:
            fitting_end, fitting_content = end_page, content
        else:
            exceeding_end = end_page

    if not fitting_content:
        raise ValueError(describe_oversized_page(first_page + 1, measurements[-1].size, plan.max_bytes))

    return fitting_end, fitting_content


def guess_end_page(plan: SplitPlan, first_page: int, measurements: list[Measurement]) -> int:
    offsets = plan.estimated_offsets
    latest = measurements[-1] if measurements else Measurement(first_page, 0)
    missing_bytes = plan.max_bytes * TARGET_FILL - latest.size
    target_offset = offsets[latest.end_page] + missing_bytes * get_offset_per_byte(offsets, measurements)

    return bisect_right(offsets, target_offset) - 1


def get_offset_per_byte(offsets: list[float], measurements: list[Measurement]) -> float:
    if len(measurements) < 2:
        return 1.0

    previous, latest = measurements[-2:]
    size_change = latest.size - previous.size

    if size_change == 0:
        return 1.0

    return (offsets[latest.end_page] - offsets[previous.end_page]) / size_change


def describe_oversized_page(page_number: int, page_size: int, max_bytes: int) -> str:
    return (
        f"A página {page_number} sozinha tem {format_megabytes(page_size)} MB e passa do limite de "
        f"{format_megabytes(max_bytes)} MB. Use antes a ferramenta Comprimir PDF e tente de novo."
    )


def format_megabytes(size: int) -> str:
    return f"{size / BYTES_PER_LIMIT_MB:.2f}".rstrip("0").rstrip(".").replace(".", ",")
