"""Confere, sem tocar no banco, se as conversões rodam em processo separado nesta máquina."""

import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from Blueprints.services.convertions_services.documents.txt_to_pdf_service import convert_txt_pdf
from Blueprints.services.convertions_services.runtime.isolated_conversion import (
    ConversionRequest,
    convert_in_child_process,
    get_process_context,
)


def never_finish(input_path: str, output_path: str) -> None:
    subprocess.run([sys.executable, "-c", "import time; time.sleep(300)"], check=True)


def build_request(convert_function, folder: Path, timeout_seconds: int) -> ConversionRequest:
    return ConversionRequest(
        convert_function=convert_function,
        input_path=str(folder / "entrada.txt"),
        output_path=str(folder / "saida.pdf"),
        options={},
        temp_dir=str(folder),
        timeout_seconds=timeout_seconds,
        niceness=5,
    )


def check_conversion(folder: Path) -> bool:
    for attempt in range(1, 4):
        started_at = time.monotonic()
        convert_in_child_process(build_request(convert_txt_pdf, folder, 60))
        print(f"conversão {attempt}: {time.monotonic() - started_at:.2f}s")

    return (folder / "saida.pdf").read_bytes().startswith(b"%PDF")


def check_timeout(folder: Path) -> bool:
    try:
        convert_in_child_process(build_request(never_finish, folder, 2))
    except subprocess.TimeoutExpired:
        return True

    return False


def main() -> int:
    print("modo:", get_process_context().get_start_method())

    with tempfile.TemporaryDirectory() as directory:
        folder = Path(directory)
        (folder / "entrada.txt").write_text("Petição inicial", encoding="utf-8")
        converted = check_conversion(folder)
        timed_out = check_timeout(folder)

    print("conversão isolada:", "ok" if converted else "FALHOU")
    print("limite de tempo:", "ok" if timed_out else "FALHOU")

    return 0 if converted and timed_out else 1


if __name__ == "__main__":
    sys.exit(main())
