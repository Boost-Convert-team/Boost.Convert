import tempfile
from pathlib import Path

from .libreoffice_service import PathLike, run_libreoffice_conversion
from .sheet_page_fit import get_fitted_workbook


def convert_xls_pdf(input_path: PathLike, output_path: PathLike) -> None:
    with tempfile.TemporaryDirectory(prefix="boost-planilha-") as temp_dir:
        workbook_path = Path(temp_dir) / "planilha.xlsx"
        run_libreoffice_conversion(input_path, workbook_path, "xlsx")
        source_path = get_fitted_workbook(workbook_path, temp_dir) or input_path
        run_libreoffice_conversion(source_path, output_path, "pdf")
