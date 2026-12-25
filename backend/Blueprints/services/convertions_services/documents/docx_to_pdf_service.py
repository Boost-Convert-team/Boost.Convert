import os
import subprocess

from .libreoffice_service import (
    OfficeConversionError,
    PathLike,
    ProtectedOfficeFileError,
    run_libreoffice_conversion,
)
from .office_pdf_fallback import convert_docx_to_pdf_fallback, docx_needs_office_layout


def convert_docx_pdf(input_path: PathLike, output_path: PathLike) -> None:
    if _convert_with_word(input_path, output_path):
        return

    try:
        run_libreoffice_conversion(input_path, output_path, "pdf")
    except (OfficeConversionError, ProtectedOfficeFileError, subprocess.TimeoutExpired):
        raise
    except RuntimeError:
        if docx_needs_office_layout(input_path):
            raise

        convert_docx_to_pdf_fallback(input_path, output_path)

    if not _has_pdf_output(output_path):
        raise RuntimeError("Arquivo final nao foi criado.")


def _convert_with_word(input_path: PathLike, output_path: PathLike) -> bool:
    try:
        from docx2pdf import convert

        convert(input_path, output_path)
    except Exception:
        return False

    return _has_pdf_output(output_path)


def _has_pdf_output(output_path: PathLike) -> bool:
    return os.path.exists(output_path) and os.path.getsize(output_path) > 0
