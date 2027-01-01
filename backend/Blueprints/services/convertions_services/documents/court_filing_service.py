import os
import tempfile
import zipfile
from dataclasses import dataclass
from pathlib import Path

from Blueprints.services.convertions_services.documents.pdf_compress_service import convert_pdf_compress
from Blueprints.services.convertions_services.documents.pdf_compress_target_service import convert_pdf_compress_target
from Blueprints.services.convertions_services.documents.pdf_number_pages_service import convert_pdf_number_pages
from Blueprints.services.convertions_services.documents.pdf_ocr_service import convert_pdf_ocr
from Blueprints.services.convertions_services.documents.pdf_preparation import (
    convert_to_pdf,
    has_digital_signature,
    inspect_pdf,
)
from Blueprints.services.convertions_services.documents.pdf_split_size_service import convert_pdf_split_size
from Blueprints.services.convertions_services.documents.pdf_to_pdfa_service import convert_pdf_pdfa
from Blueprints.services.convertions_services.documents.size_limits import (
    BYTES_PER_LIMIT_MB,
    MIN_LIMIT_MB,
    parse_size_limit,
)
from Blueprints.services.convertions_services.naming.output_names import get_document_name, pad_number
from Blueprints.services.convertions_services.validation.filenames import get_ascii_filename


DEFAULT_MAX_SIZE_MB = "5"
DEFAULT_SCANNED_PAGE_LIMIT = 200
MAX_NAME_CHARACTERS = 60
MAX_ARCHIVE_ATTEMPTS = 4
SAFETY_MARGIN = 0.95
REPORT_FILENAME = "LEIA-ME_conferencia.txt"
SIGNED_NOTE = "já estava assinado digitalmente: não foi alterado, para a assinatura continuar valendo"
SIGNED_TOO_BIG_NOTE = "ATENÇÃO: passa do limite. Peça uma versão menor ou divida antes de assinar"
NOT_ARCHIVED_NOTE = "ATENÇÃO: não foi possível gerar em PDF/A, ficou em PDF comum"


@dataclass(frozen=True)
class FilingSettings:
    max_bytes: int
    recognize_text: bool
    archive: bool
    number_sheets: bool
    scanned_page_limit: int


@dataclass(frozen=True)
class PreparedDocument:
    name: str
    path: Path
    page_count: int
    scanned_pages: int
    is_signed: bool


@dataclass(frozen=True)
class FiledDocument:
    name: str
    parts: list[Path]
    page_count: int
    notes: list[str]


def convert_court_filing(input_path, output_path, options=None):
    options = options or {}
    settings = read_settings(options)
    source_paths = list_source_paths(Path(input_path), Path(output_path))

    with tempfile.TemporaryDirectory(prefix="tribunal-", dir=input_path) as temp_dir:
        documents = prepare_documents(source_paths, Path(temp_dir), options.get("archive_filenames") or {})
        ensure_scanned_page_limit(documents, settings)
        filed_documents = file_documents(documents, Path(temp_dir), settings)
        write_archive(Path(output_path), filed_documents, settings)


def read_settings(options: dict) -> FilingSettings:
    return FilingSettings(
        max_bytes=parse_size_limit(options.get("max_size_mb") or DEFAULT_MAX_SIZE_MB),
        recognize_text=options.get("court_ocr", "yes") == "yes",
        archive=options.get("court_pdfa", "yes") == "yes",
        number_sheets=options.get("court_numbering", "no") == "yes",
        scanned_page_limit=int(options.get("scanned_page_limit", DEFAULT_SCANNED_PAGE_LIMIT)),
    )


def list_source_paths(input_dir: Path, output_path: Path) -> list[Path]:
    paths = sorted(path for path in input_dir.iterdir() if path.is_file() and path.name != output_path.name)

    if not paths:
        raise ValueError("Envie pelo menos um arquivo.")

    return paths


def prepare_documents(
    source_paths: list[Path],
    temp_dir: Path,
    original_names: dict[str, str],
) -> list[PreparedDocument]:
    documents = []

    for position, source_path in enumerate(source_paths, start=1):
        try:
            documents.append(prepare_document(source_path, temp_dir, original_names))
        except ValueError as error:
            raise ValueError(describe_position(position, error)) from error

    return documents


def describe_position(position: int, error: ValueError) -> str:
    return f"Problema no {position}º arquivo da lista. {error}"


def prepare_document(
    source_path: Path,
    temp_dir: Path,
    original_names: dict[str, str],
) -> PreparedDocument:
    pdf_path = convert_to_pdf(source_path, temp_dir)
    inspection = inspect_pdf(pdf_path)

    return PreparedDocument(
        name=get_court_name(original_names.get(source_path.name, source_path.name)),
        path=pdf_path,
        page_count=inspection.page_count,
        scanned_pages=inspection.scanned_pages,
        is_signed=has_digital_signature(pdf_path),
    )


def get_court_name(original_name: str) -> str:
    return get_ascii_filename(get_document_name(original_name))[:MAX_NAME_CHARACTERS].strip("._-") or "documento"


def ensure_scanned_page_limit(documents: list[PreparedDocument], settings: FilingSettings) -> None:
    if not settings.recognize_text:
        return

    scanned_pages = sum(document.scanned_pages for document in documents if not document.is_signed)

    if scanned_pages > settings.scanned_page_limit:
        raise ValueError(
            f"Os arquivos têm {scanned_pages} páginas escaneadas e o seu plano aceita "
            f"{settings.scanned_page_limit} por envio. Envie menos arquivos por vez."
        )


def file_documents(
    documents: list[PreparedDocument],
    temp_dir: Path,
    settings: FilingSettings,
) -> list[FiledDocument]:
    filed_documents = []
    first_sheet = 1

    for position, document in enumerate(documents, start=1):
        work_dir = temp_dir / f"documento-{position:03d}"
        work_dir.mkdir()
        name = f"{pad_number(position, len(documents))}_{document.name}"

        try:
            filed_documents.append(file_document(document, name, work_dir, settings, first_sheet))
        except ValueError as error:
            raise ValueError(describe_position(position, error)) from error

        first_sheet += document.page_count

    return filed_documents


def file_document(
    document: PreparedDocument,
    name: str,
    work_dir: Path,
    settings: FilingSettings,
    first_sheet: int,
) -> FiledDocument:
    if document.is_signed:
        return FiledDocument(
            name,
            [document.path],
            document.page_count,
            describe_signed_document(document, settings),
        )

    notes = []
    pdf_path = document.path

    if settings.recognize_text and document.scanned_pages:
        pdf_path = recognize_text(pdf_path, work_dir)
        notes.append(f"texto reconhecido em {document.scanned_pages} página(s) escaneada(s)")

    if settings.number_sheets:
        pdf_path = number_sheets(pdf_path, work_dir, first_sheet)

    parts, is_archived = fit_document(pdf_path, work_dir, settings)

    if len(parts) > 1:
        notes.append(f"dividido em {len(parts)} partes para caber no limite")

    if settings.archive and not is_archived:
        notes.append(NOT_ARCHIVED_NOTE)

    return FiledDocument(name, parts, document.page_count, notes)


def describe_signed_document(document: PreparedDocument, settings: FilingSettings) -> list[str]:
    if os.path.getsize(document.path) <= settings.max_bytes:
        return [SIGNED_NOTE]

    return [SIGNED_NOTE, SIGNED_TOO_BIG_NOTE]


def recognize_text(pdf_path: Path, work_dir: Path) -> Path:
    output_path = work_dir / "pesquisavel.pdf"
    convert_pdf_ocr(pdf_path, output_path, {})

    return output_path


def number_sheets(pdf_path: Path, work_dir: Path, first_sheet: int) -> Path:
    output_path = work_dir / "numerado.pdf"
    convert_pdf_number_pages(
        pdf_path,
        output_path,
        {
            "number_format": "sheet",
            "number_position": "top-right",
            "number_start": str(first_sheet),
        },
    )

    return output_path


def fit_document(pdf_path: Path, work_dir: Path, settings: FilingSettings) -> tuple[list[Path], bool]:
    if not settings.archive:
        return split_to_fit(pdf_path, work_dir, settings.max_bytes), False

    target_bytes = settings.max_bytes

    for attempt in range(1, MAX_ARCHIVE_ATTEMPTS + 1):
        attempt_dir = work_dir / f"tentativa-{attempt}"
        attempt_dir.mkdir()
        parts = split_to_fit(pdf_path, attempt_dir, target_bytes)

        try:
            archived_parts = [archive_part(part, attempt_dir, number) for number, part in enumerate(parts, start=1)]
        except ValueError:
            break

        largest_part = max(os.path.getsize(part) for part in archived_parts)

        if largest_part <= settings.max_bytes:
            return archived_parts, True

        target_bytes = int(target_bytes * settings.max_bytes / largest_part * SAFETY_MARGIN)

    return split_to_fit(pdf_path, work_dir, settings.max_bytes), False


def archive_part(part_path: Path, work_dir: Path, number: int) -> Path:
    output_path = work_dir / f"pdfa-{number:03d}.pdf"
    convert_pdf_pdfa(part_path, output_path, {})

    return output_path


def split_to_fit(pdf_path: Path, work_dir: Path, max_bytes: int) -> list[Path]:
    if os.path.getsize(pdf_path) <= max_bytes:
        return [pdf_path]

    compressed_path = work_dir / "comprimido.pdf"
    convert_pdf_compress(pdf_path, compressed_path, {"compression_level": "balanced"})

    if os.path.getsize(compressed_path) <= max_bytes:
        return [compressed_path]

    try:
        return split_by_size(compressed_path, work_dir, max_bytes)
    except ValueError:
        return [compress_heavy_page(pdf_path, work_dir, max_bytes)]


def compress_heavy_page(pdf_path: Path, work_dir: Path, max_bytes: int) -> Path:
    output_path = work_dir / "no-limite.pdf"
    convert_pdf_compress_target(pdf_path, output_path, {"target_size_mb": format_limit(max_bytes)})

    return output_path


def split_by_size(pdf_path: Path, work_dir: Path, max_bytes: int) -> list[Path]:
    archive_path = work_dir / "partes.zip"
    parts_dir = work_dir / "partes"
    convert_pdf_split_size(pdf_path, archive_path, {"max_size_mb": format_limit(max_bytes)})

    with zipfile.ZipFile(archive_path) as archive:
        archive.extractall(parts_dir)

    return sorted(parts_dir.iterdir())


def format_limit(max_bytes: int) -> str:
    return f"{max(max_bytes / BYTES_PER_LIMIT_MB, MIN_LIMIT_MB):.6f}"


def write_archive(output_path: Path, documents: list[FiledDocument], settings: FilingSettings) -> None:
    report_lines = []

    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_STORED) as archive:
        for document in documents:
            for part_path, filename in name_parts(document):
                archive.write(part_path, filename)
                report_lines.append(f"{filename} - {format_megabytes(os.path.getsize(part_path))}")

            report_lines += [f"   {note}" for note in document.notes]

        archive.writestr(REPORT_FILENAME, build_report(documents, report_lines, settings))


def name_parts(document: FiledDocument) -> list[tuple[Path, str]]:
    if len(document.parts) == 1:
        return [(document.parts[0], f"{document.name}.pdf")]

    return [
        (part_path, f"{document.name}_parte_{pad_number(number, len(document.parts))}.pdf")
        for number, part_path in enumerate(document.parts, start=1)
    ]


def build_report(
    documents: list[FiledDocument],
    report_lines: list[str],
    settings: FilingSettings,
) -> str:
    page_count = sum(document.page_count for document in documents)
    lines = [
        "CONFERÊNCIA DOS DOCUMENTOS",
        f"Limite escolhido por arquivo: {format_megabytes(settings.max_bytes)}",
        f"Documentos: {len(documents)} | Páginas: {page_count}",
        "",
        *report_lines,
        "",
        "Confira os arquivos antes de protocolar. Este arquivo é só para você, não precisa enviar.",
    ]

    return "\ufeff" + "\r\n".join(lines) + "\r\n"


def format_megabytes(size: int) -> str:
    return f"{size / BYTES_PER_LIMIT_MB:.2f}".replace(".", ",") + " MB"
