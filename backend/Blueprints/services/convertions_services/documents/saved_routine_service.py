import shutil
import tempfile
from pathlib import Path

from Blueprints.services.convertions_services.documents.pdf_preparation import convert_to_pdf
from Blueprints.services.convertions_services.runtime.routine_steps import ROUTINE_STEPS_BY_SLUG


def convert_saved_routine(input_path, output_path, options=None):
    steps = (options or {}).get("steps") or []

    if not steps:
        raise ValueError("Esta rotina não tem nenhum passo. Edite a rotina e tente de novo.")

    with tempfile.TemporaryDirectory(prefix="rotina-", dir=Path(output_path).parent) as temp_dir:
        current_path = convert_to_pdf(Path(input_path), Path(temp_dir))

        for position, step in enumerate(steps, start=1):
            current_path = run_step(step, position, current_path, Path(temp_dir))

        shutil.copyfile(current_path, output_path)


def run_step(step: dict, position: int, source_path: Path, work_dir: Path) -> Path:
    routine_step = ROUTINE_STEPS_BY_SLUG.get(step.get("tool"))

    if routine_step is None:
        raise ValueError(f"O passo {position} desta rotina não existe mais. Edite a rotina e tente de novo.")

    step_path = work_dir / f"passo-{position:02d}.pdf"

    try:
        routine_step.convert_function(source_path, step_path, step.get("options") or {})
    except ValueError as error:
        raise ValueError(f"A rotina parou no passo {position}. {error}") from error

    return step_path
