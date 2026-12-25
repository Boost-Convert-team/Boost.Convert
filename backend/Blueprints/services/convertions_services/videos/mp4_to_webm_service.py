from Blueprints.services.convertions_services.conversion_rules.conversion_option_values import (
    get_vp9_crf,
)
from Blueprints.services.convertions_services.runtime.ffmpeg_runner import (
    build_input_arguments,
    run_ffmpeg,
    run_video_encoding,
)
from Blueprints.services.convertions_services.runtime.media_probe import (
    MediaInfo,
    MediaStream,
    ensure_complete_media,
    read_media_info,
)
from Blueprints.services.convertions_services.videos.encoding_budget import (
    count_video_pixels,
    ensure_fits_in_time,
    fits_in_time,
)


DEFAULT_WEBM_QUALITY = "balanced"
WEBM_QUALITIES = {"smaller", "balanced", "high"}
WEBM_VIDEO_CODECS = {"vp8", "vp9", "av1"}
WEBM_AUDIO_CODECS = {"opus", "vorbis"}

SLOW_PIXELS_PER_SECOND = 4_000_000
NORMAL_PIXELS_PER_SECOND = 8_000_000
IMPOSSIBLE_PIXELS_PER_SECOND = 100_000_000


def convert_mp4_webm(input_path, output_path, options=None):
    options = _normalize_webm_options(options or {})
    media = read_media_info(input_path)
    arguments = [
        *build_input_arguments(input_path),
        "-map", "0:V?",
        "-map", "0:a?",
        *_build_video_arguments(media, options),
        *_build_audio_arguments(media),
        "-map_metadata", "0",
        output_path,
    ]
    run = run_ffmpeg if _can_copy_video(media) else run_video_encoding
    run(arguments)

    ensure_complete_media(media, input_path, output_path)


def _normalize_webm_options(options):
    normalized = dict(options or {})
    normalized.setdefault("video_quality", DEFAULT_WEBM_QUALITY)
    if normalized["video_quality"] not in WEBM_QUALITIES: normalized["video_quality"] = DEFAULT_WEBM_QUALITY

    return normalized


def _can_copy_video(media: MediaInfo) -> bool:
    return bool(media.streams) and all(video.codec in WEBM_VIDEO_CODECS for video in media.videos)


def _build_video_arguments(media: MediaInfo, options) -> list[str]:
    if _can_copy_video(media):
        return ["-c:v", "copy"]

    pixels = count_video_pixels(media)
    ensure_fits_in_time(pixels, IMPOSSIBLE_PIXELS_PER_SECOND)
    deadline, cpu_used = _choose_vp9_speed(pixels, options)

    return [
        "-c:v", "libvpx-vp9",
        "-crf", str(get_vp9_crf(options)),
        "-b:v", "0",
        "-deadline", deadline,
        "-cpu-used", cpu_used,
        "-row-mt", "1",
        "-threads", "0",
        "-pix_fmt", "yuv420p",
    ]


def _choose_vp9_speed(pixels: float, options) -> tuple[str, str]:
    if options["video_quality"] == "smaller" and fits_in_time(pixels, SLOW_PIXELS_PER_SECOND):
        return "good", "5"

    if fits_in_time(pixels, NORMAL_PIXELS_PER_SECOND):
        return "realtime", "5"

    return "realtime", "8"


def _build_audio_arguments(media: MediaInfo) -> list[str]:
    arguments = []

    for position, audio in enumerate(media.audios):
        arguments.extend(_build_audio_track_arguments(position, audio))

    return arguments


def _build_audio_track_arguments(position: int, audio: MediaStream) -> list[str]:
    if audio.codec in WEBM_AUDIO_CODECS:
        return [f"-c:a:{position}", "copy"]

    arguments = [f"-c:a:{position}", "libopus", f"-b:a:{position}", "128k"]

    if audio.channels <= 2:
        return arguments

    return [
        *arguments[:-1], "256k",
        f"-filter:a:{position}", "aformat=channel_layouts=7.1|5.1|stereo",
    ]
