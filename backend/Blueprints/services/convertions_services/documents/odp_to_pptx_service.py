from .libreoffice_service import PathLike, run_libreoffice_conversion


def convert_odp_pptx(input_path: PathLike, output_path: PathLike) -> None:
    run_libreoffice_conversion(input_path, output_path, "pptx")
