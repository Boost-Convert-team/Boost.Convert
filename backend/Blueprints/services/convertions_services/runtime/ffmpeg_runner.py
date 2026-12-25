import os
import re
import shutil
import subprocess
from functools import lru_cache
from os import PathLike
from threading import BoundedSemaphore
from typing import Sequence, Union

from Blueprints.services.convertions_services.conversion_rules.conversion_option_values import (
    get_conversion_timeout_seconds,
)
from Blueprints.services.convertions_services.runtime.media_dependencies import find_ffmpeg_executable


FFmpegArgument = Union[str, PathLike[str]]

ALLOWED_INPUT_FORMATS = "mov,matroska,webm,avi,mp3,aac,ogg,flac,wav,w64,asf,gif"
MAX_FRAME_PIXELS = 36_000_000
PROBE_TIMEOUT_SECONDS = 60
VIDEO_ENCODING_NICENESS = "10"
TRUNCATED_INPUT_PATTERN = re.compile(r"partial file|File ended prematurely")

video_encoding_slots = BoundedSemaphore(max(1, (os.cpu_count() or 1) // 2))


@lru_cache(maxsize=1)
def get_ffmpeg_command() -> str:
    ffmpeg_path = find_ffmpeg_executable()

    if not ffmpeg_path:
        raise RuntimeError("FFmpeg nao encontrado. Instale imageio-ffmpeg ou adicione ffmpeg ao PATH.")

    return ffmpeg_path


def build_input_arguments(input_path: FFmpegArgument) -> list[FFmpegArgument]:
    """Blocks playlists and concat scripts disguised as media, which could read other files or URLs."""

    return [
        "-format_whitelist", ALLOWED_INPUT_FORMATS,
        "-protocol_whitelist", "file",
        "-max_pixels", str(MAX_FRAME_PIXELS),
        "-i", input_path,
    ]


def run_ffmpeg(
    arguments: Sequence[FFmpegArgument],
    command_prefix: Sequence[str] = (),
) -> str:
    completed = subprocess.run(
        [*command_prefix, get_ffmpeg_command(), "-y", "-hide_banner", "-loglevel", "error", *arguments],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        check=True,
        timeout=get_conversion_timeout_seconds(),
    )

    return decode_process_output(completed.stderr)


def run_ffmpeg_with_fallback(
    primary_arguments: Sequence[FFmpegArgument],
    fallback_arguments: Sequence[FFmpegArgument],
) -> None:
    try:
        run_ffmpeg(primary_arguments)
    except subprocess.CalledProcessError:
        run_ffmpeg(fallback_arguments)


def run_video_encoding(arguments: Sequence[FFmpegArgument]) -> str:
    """Encodes one video per CPU at a time, so parallel jobs do not push each other past the timeout."""

    with video_encoding_slots:
        return run_ffmpeg(arguments, get_low_priority_prefix())


def get_low_priority_prefix() -> list[str]:
    nice_path = shutil.which("nice") if os.name == "posix" else None

    return [nice_path, "-n", VIDEO_ENCODING_NICENESS] if nice_path else []


def read_ffmpeg_report(
    input_path: FFmpegArgument,
    output_arguments: Sequence[FFmpegArgument] = (),
) -> str:
    completed = subprocess.run(
        [get_ffmpeg_command(), "-hide_banner", *build_input_arguments(input_path), *output_arguments],
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        timeout=PROBE_TIMEOUT_SECONDS,
    )

    return decode_process_output(completed.stderr)


def is_input_truncated(input_path: FFmpegArgument) -> bool:
    messages = run_ffmpeg([*build_input_arguments(input_path), "-map", "0", "-c", "copy", "-f", "null", "-"])

    return TRUNCATED_INPUT_PATTERN.search(messages) is not None


def decode_process_output(output: bytes | None) -> str:
    return output.decode("utf-8", errors="replace") if isinstance(output, bytes) else ""
