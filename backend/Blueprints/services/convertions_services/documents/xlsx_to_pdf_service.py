import subprocess
import tempfile

from .libreoffice_service import (
    OfficeConversionError,
    PathLike,
    ProtectedOfficeFileError,
    run_libreoffice_conversion,
)
from .office_pdf_fallback import convert_xlsx_to_pdf_fallback
from .sheet_page_fit import get_fitted_workbook


def convert_excel_pdf(input_path: PathLike, output_path: PathLike) -> None:
    try:
        with tempfile.TemporaryDirectory(prefix="boost-planilha-") as temp_dir:
            source_path = get_fitted_workbook(input_path, temp_dir) or input_path
            run_libreoffice_conversion(source_path, output_path, "pdf")
    except (OfficeConversionError, ProtectedOfficeFileError, subprocess.TimeoutExpired):
        raise
    except RuntimeError:
        convert_xlsx_to_pdf_fallback(input_path, output_path)
