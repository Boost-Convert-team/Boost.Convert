import tempfile
import zipfile
from pathlib import Path

import pymupdf

from Blueprints.services.convertions_services.documents.pdf_document import choose_garbage_level, open_pdf
from Blueprints.services.convertions_services.images.images_to_pdf_service import save_images_as_pdf
from Blueprints.services.convertions_services.naming.output_names import MAX_ARCHIVE_ENTRY_BYTES, pad_number
from Blueprints.services.convertions_services.validation.filenames import cut_to_bytes, get_readable_filename

PDF_SUFFIX = ".pdf"
SIGNATURE_MARK = b"/ByteRange"
LONGEST_ENDING_BYTES = len("_original_10.heic")
DEFAULT_LABEL = "documento"


def convert_requested_documents(input_path, output_path, options=None) -> None:
    documents = (options or {}).get("documents", [])

    if not documents:
        raise ValueError("Ainda não chegou nenhum documento neste pedido.")

    with (
        tempfile.TemporaryDirectory(prefix="boost-pedido-") as work_dir,
        zipfile.ZipFile(output_path, "w", zipfile.ZIP_STORED) as archive,
    ):
        for document in documents:
            paths = [Path(input_path, Path(filename).name) for filename in document["files"]]
            write_document(archive, build_stem(document["position"], document["label"]), paths, Path(work_dir))


def build_stem(position: int, label: str) -> str:
    readable = get_readable_filename(label.replace("/", "-").replace("\\", "-")) or DEFAULT_LABEL
    stem = f"{pad_number(position, position)}_{readable.replace(' ', '_')}"

    return cut_to_bytes(stem, MAX_ARCHIVE_ENTRY_BYTES - LONGEST_ENDING_BYTES)


def write_document(
    archive: zipfile.ZipFile,
    stem: str,
    paths: list[Path],
    work_dir: Path,
) -> None:
    if len(paths) == 1 and is_pdf(paths[0]):
        archive.write(paths[0], f"{stem}{PDF_SUFFIX}")
        return

    joined_path = work_dir / f"{stem[:2]}{PDF_SUFFIX}"
    kept_originals = join_files(paths, joined_path, work_dir)

    if len(kept_originals) < len(paths):
        archive.write(joined_path, f"{stem}{PDF_SUFFIX}")

    for number, path in kept_originals:
        archive.write(path, f"{stem}_original_{number}{path.suffix}")


def join_files(
    paths: list[Path],
    joined_path: Path,
    work_dir: Path,
) -> list[tuple[int, Path]]:
    kept_originals = []

    with pymupdf.open() as joined:
        for number, path in enumerate(paths, start=1):
            if has_digital_signature(path) or not append_file(joined, path, work_dir):
                kept_originals.append((number, path))

        if joined.page_count:
            joined.save(joined_path, garbage=choose_garbage_level(joined), deflate=True)

    return kept_originals


def append_file(joined: pymupdf.Document, path: Path, work_dir: Path) -> bool:
    try:
        with open_pdf(get_pdf_path(path, work_dir)) as document:
            joined.insert_pdf(document)
    except (ValueError, RuntimeError):
        return False

    return True


def get_pdf_path(path: Path, work_dir: Path) -> Path:
    if is_pdf(path):
        return path

    pdf_path = work_dir / f"{path.stem}{PDF_SUFFIX}"
    save_images_as_pdf([path], pdf_path)

    return pdf_path


def has_digital_signature(path: Path) -> bool:
    return is_pdf(path) and SIGNATURE_MARK in path.read_bytes()


def is_pdf(path: Path) -> bool:
    return path.suffix == PDF_SUFFIX
