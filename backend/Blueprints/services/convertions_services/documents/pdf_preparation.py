import json
import mmap
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from Blueprints.services.convertions_services.documents.doc_to_pdf_service import convert_doc_pdf
from Blueprints.services.convertions_services.documents.docx_to_pdf_service import convert_docx_pdf
from Blueprints.services.convertions_services.documents.odt_to_pdf_service import convert_odt_pdf
from Blueprints.services.convertions_services.documents.pdf_document import open_pdf
from Blueprints.services.convertions_services.documents.pdf_ocr import count_pages_to_recognize
from Blueprints.services.convertions_services.documents.pdf_process import BYTES_PER_MB, in_own_process
from Blueprints.services.convertions_services.images.images_to_pdf_service import save_images_as_pdf


IMAGE_EXTENSIONS = ("jpg", "jpeg", "png", "heic", "webp")
OFFICE_CONVERTERS: dict[str, Callable] = {
    "doc": convert_doc_pdf,
    "docx": convert_docx_pdf,
    "odt": convert_odt_pdf,
}
PREPARABLE_EXTENSIONS = ("pdf", *OFFICE_CONVERTERS, *IMAGE_EXTENSIONS)
SIGNATURE_MARK = b"/ByteRange"


@dataclass(frozen=True)
class PdfInspection:
    page_count: int
    scanned_pages: int


def convert_to_pdf(source_path: Path, work_dir: Path) -> Path:
    extension = source_path.suffix.lower().lstrip(".")

    if extension == "pdf":
        return source_path

    pdf_path = work_dir / f"{source_path.stem}.pdf"

    if extension in IMAGE_EXTENSIONS:
        save_images_as_pdf([source_path], pdf_path)
        return pdf_path

    if extension not in OFFICE_CONVERTERS:
        raise ValueError("Este formato de arquivo não pode ser transformado em PDF aqui.")

    OFFICE_CONVERTERS[extension](source_path, pdf_path)

    return pdf_path


def inspect_pdf(pdf_path: Path) -> PdfInspection:
    with tempfile.TemporaryDirectory(prefix="boost-pdf-") as temp_dir:
        report_path = Path(temp_dir) / "conferencia.json"
        write_pdf_inspection(pdf_path, report_path)

        return PdfInspection(**json.loads(report_path.read_text(encoding="utf-8")))


@in_own_process(above_bytes=1 * BYTES_PER_MB)
def write_pdf_inspection(input_path, output_path, options=None):
    with open_pdf(input_path) as document:
        report = {
            "page_count": document.page_count,
            "scanned_pages": count_pages_to_recognize(document),
        }

    Path(output_path).write_text(json.dumps(report), encoding="utf-8")


def has_digital_signature(pdf_path: Path) -> bool:
    with open(pdf_path, "rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as content:
        return content.find(SIGNATURE_MARK) >= 0
