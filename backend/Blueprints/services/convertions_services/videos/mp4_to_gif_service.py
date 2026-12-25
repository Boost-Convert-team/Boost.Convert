import os

from Blueprints.services.convertions_services.conversion_rules.conversion_option_values import (
    get_gif_duration,
    get_gif_fps,
    get_gif_width,
)
from Blueprints.services.convertions_services.runtime.ffmpeg_runner import (
    build_input_arguments,
    run_video_encoding,
)
from Blueprints.services.convertions_services.runtime.media_probe import (
    MediaInfo,
    ensure_complete_media,
    read_media_info,
)


DEFAULT_GIF_DURATION_SECONDS = 10
DEFAULT_GIF_FPS = 10
DEFAULT_GIF_WIDTH = 480
FALLBACK_FRAME_RATE = 30
MAX_SINGLE_PASS_PIXELS = 50_000_000
MAX_GIF_PIXELS = 1_000_000_000
PALETTE_FILTER = "palettegen=stats_mode=diff"
DITHER_FILTER = "paletteuse=dither=bayer:bayer_scale=5"
MISSING_VIDEO_MESSAGE = "O arquivo enviado não tem imagem de vídeo para virar GIF, só áudio."
GIF_TOO_BIG_MESSAGE = (
    "Este GIF ficaria grande demais. "
    "Escolha uma duração, uma largura ou uma quantidade de frames menor."
)


def convert_mp4_gif(input_path, output_path, options=None):
    options = options or {}
    media = read_media_info(input_path)
    duration = _get_gif_duration(options)

    if media.audios and not media.videos:
        raise RuntimeError(MISSING_VIDEO_MESSAGE)

    pixels = _count_gif_pixels(media, options, duration)

    if pixels > MAX_GIF_PIXELS:
        raise RuntimeError(GIF_TOO_BIG_MESSAGE)

    trim_arguments = ["-t", str(duration)] if duration else []
    input_arguments = [*trim_arguments, *build_input_arguments(input_path)]
    create_gif = _create_gif_in_one_pass if pixels <= MAX_SINGLE_PASS_PIXELS else _create_gif_in_two_passes
    create_gif(input_arguments, output_path, _build_gif_filter_chain(options))

    ensure_complete_media(media, input_path, output_path, duration)


def _create_gif_in_one_pass(input_arguments, output_path, filter_chain) -> None:
    run_video_encoding([
        *input_arguments,
        "-an",
        "-filter_complex", f"[0:v]{filter_chain},split[s0][s1];[s0]{PALETTE_FILTER}[p];[s1][p]{DITHER_FILTER}",
        "-loop", "0",
        output_path,
    ])


def _create_gif_in_two_passes(input_arguments, output_path, filter_chain) -> None:
    """One pass keeps every frame in memory until the palette is ready; two passes keep only one."""

    palette_path = f"{output_path}.palette.png"

    try:
        run_video_encoding([
            *input_arguments,
            "-an",
            "-filter_complex", f"[0:v]{filter_chain},{PALETTE_FILTER}",
            "-frames:v", "1",
            "-update", "1",
            palette_path,
        ])

        run_video_encoding([
            *input_arguments,
            "-i", palette_path,
            "-an",
            "-filter_complex", f"[0:v]{filter_chain}[frames];[frames][1:v]{DITHER_FILTER}",
            "-loop", "0",
            output_path,
        ])
    finally:
        _remove_palette(palette_path)


def _remove_palette(palette_path: str) -> None:
    if os.path.exists(palette_path): os.remove(palette_path)


def _count_gif_pixels(media: MediaInfo, options, duration: int | None) -> float:
    if not media.videos:
        return 0

    video = media.videos[0]
    source_seconds = media.duration_seconds or duration or 0
    seconds = min(source_seconds, duration) if duration else source_seconds
    frame_rate = _choose_gif_fps(options) or video.frame_rate or FALLBACK_FRAME_RATE
    longest_side = max(video.width, video.height)
    width = min(_choose_gif_width(options) or longest_side, longest_side)
    height = width * longest_side / max(1, min(video.width, video.height))

    return seconds * frame_rate * min(width * height, video.width * video.height)


def _build_gif_filter_chain(options):
    filters = []
    gif_fps = _choose_gif_fps(options)
    gif_width = _choose_gif_width(options)

    if gif_fps: filters.append(f"fps={gif_fps}")
    if gif_width: filters.append(f"scale='min({gif_width},iw)':-2:flags=lanczos")

    return ",".join(filters) if filters else "null"


def _choose_gif_fps(options) -> int | None:
    return get_gif_fps(options) if "gif_fps" in options else DEFAULT_GIF_FPS


def _choose_gif_width(options) -> int | None:
    return get_gif_width(options) if "gif_width" in options else DEFAULT_GIF_WIDTH


def _get_gif_duration(options):
    return get_gif_duration(options) if "gif_duration" in options else DEFAULT_GIF_DURATION_SECONDS
