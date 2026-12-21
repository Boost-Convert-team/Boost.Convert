import subprocess
from functools import lru_cache
from os import PathLike
from typing import Sequence, Union

from Blueprints.services.convertions_services.conversion_rules.conversion_option_values import (
    get_conversion_timeout_seconds,
)
from Blueprints.services.convertions_services.runtime.media_dependencies import find_ffmpeg_executable


FFmpegArgument = Union[str, PathLike[str]]


@lru_cache(maxsize=1)
def get_ffmpeg_command() -> str:
    ffmpeg_path = find_ffmpeg_executable()

    if not ffmpeg_path:
        raise RuntimeError("FFmpeg nao encontrado. Instale imageio-ffmpeg ou adicione ffmpeg ao PATH.")

    return ffmpeg_path


def run_ffmpeg(arguments: Sequence[FFmpegArgument]) -> None:
    subprocess.run(
        [get_ffmpeg_command(), "-y", "-hide_banner", "-loglevel", "error", *arguments],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        check=True,
        timeout=get_conversion_timeout_seconds(),
    )


def run_ffmpeg_with_fallback(
    primary_arguments: Sequence[FFmpegArgument],
    fallback_arguments: Sequence[FFmpegArgument],
) -> None:
    try:
        run_ffmpeg(primary_arguments)
    except subprocess.CalledProcessError:
        run_ffmpeg(fallback_arguments)
