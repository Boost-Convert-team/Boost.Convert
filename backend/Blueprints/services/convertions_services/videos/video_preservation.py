import os
import re
import subprocess
from collections.abc import Mapping
from dataclasses import dataclass, replace
from os import PathLike
from typing import Union

from Blueprints.services.convertions_services.conversion_rules.conversion_option_values import (
    get_h264_crf,
    get_h264_preset,
)
from Blueprints.services.convertions_services.runtime.ffmpeg_runner import (
    FFmpegArgument,
    build_input_arguments,
    read_ffmpeg_report,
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


VideoPath = Union[str, PathLike[str]]

PLAYABLE_H264_PIXEL_FORMATS = {"yuv420p", "yuvj420p"}
TEXT_SUBTITLE_CODECS = {"ass", "mov_text", "ssa", "subrip", "webvtt"}
PLAYABLE_FRAME_FILTER = "crop=trunc(iw/2)*2:trunc(ih/2)*2,scale=out_range=tv,format=yuv420p"

FIND_B_FRAME_ARGUMENTS = (
    "-map", "0:V:0",
    "-t", "10",
    "-vf", "select=eq(pict_type\\,B)",
    "-frames:v", "1",
    "-f", "null",
    "-",
)

FASTEST_H264_PRESET = "ultrafast"
DEFAULT_PRESET_PIXELS_PER_SECOND = 12_000_000
FASTEST_PRESET_PIXELS_PER_SECOND = 35_000_000
IMPOSSIBLE_PIXELS_PER_SECOND = 200_000_000


@dataclass(frozen=True)
class ContainerRules:
    playable_video: frozenset[str] | None
    storable_video: frozenset[str] | None
    storable_audio: frozenset[str] | None
    text_subtitle_encoder: str
    has_faststart: bool


MP4_RULES = ContainerRules(
    playable_video=frozenset({"h264"}),
    storable_video=frozenset({"h264", "hevc", "mpeg4", "vp9", "av1"}),
    storable_audio=frozenset({"aac", "mp3"}),
    text_subtitle_encoder="mov_text",
    has_faststart=True,
)
MOV_RULES = ContainerRules(
    playable_video=frozenset({"h264", "hevc", "prores"}),
    storable_video=frozenset({"h264", "hevc", "prores", "mpeg4"}),
    storable_audio=frozenset({"aac", "mp3", "alac", "ac3"}),
    text_subtitle_encoder="mov_text",
    has_faststart=True,
)
MKV_RULES = ContainerRules(
    playable_video=None,
    storable_video=None,
    storable_audio=None,
    text_subtitle_encoder="srt",
    has_faststart=False,
)
RULES_BY_EXTENSION = {".mp4": MP4_RULES, ".mov": MOV_RULES, ".mkv": MKV_RULES}


def convert_video_container_preserving_streams(
    input_path: VideoPath,
    output_path: VideoPath,
    options: Mapping[str, str] | None = None,
) -> None:
    """Copy every stream the output can play and re-encode only the others.

    Example: convert_video_container_preserving_streams("input.mkv", "output.mp4")
    """
    rules = RULES_BY_EXTENSION[os.path.splitext(os.fspath(output_path))[1].lower()]
    media = read_media_info(input_path)
    _convert_streams(input_path, output_path, media, rules, options or {})

    ensure_complete_media(media, input_path, output_path)


def _convert_streams(
    input_path: VideoPath,
    output_path: VideoPath,
    media: MediaInfo,
    rules: ContainerRules,
    options: Mapping[str, str],
) -> None:
    can_store_video = all(_is_accepted(video.codec, rules.storable_video) for video in media.videos)

    if all(_is_playable(video, rules) for video in media.videos) and not _has_unordered_frames(input_path, media):
        _copy_or_encode(input_path, output_path, media, rules, options)
        return

    copy_arguments = _build_copy_arguments(input_path, output_path, media, rules)

    if can_store_video and not fits_in_time(count_video_pixels(media), FASTEST_PRESET_PIXELS_PER_SECOND):
        run_ffmpeg(copy_arguments)
        return

    try:
        _encode_video(input_path, output_path, media, rules, options)
    except subprocess.TimeoutExpired:
        if not can_store_video:
            raise

        run_ffmpeg(copy_arguments)


def _has_unordered_frames(input_path: VideoPath, media: MediaInfo) -> bool:
    """AVI does not store the display time, so copying H.264 with B-frames plays them out of order."""

    is_avi = os.path.splitext(os.fspath(input_path))[1].lower() == ".avi"

    if not is_avi or not any(video.codec == "h264" for video in media.videos):
        return False

    report = read_ffmpeg_report(input_path, FIND_B_FRAME_ARGUMENTS)

    return re.search(r"frame=\s*[1-9]", report) is not None


def _copy_or_encode(
    input_path: VideoPath,
    output_path: VideoPath,
    media: MediaInfo,
    rules: ContainerRules,
    options: Mapping[str, str],
) -> None:
    try:
        run_ffmpeg(_build_copy_arguments(input_path, output_path, media, rules))
    except subprocess.CalledProcessError:
        if not media.videos:
            raise

        media_without_subtitles = replace(media, streams=(*media.videos, *media.audios))
        _encode_video(input_path, output_path, media_without_subtitles, rules, options)


def _encode_video(
    input_path: VideoPath,
    output_path: VideoPath,
    media: MediaInfo,
    rules: ContainerRules,
    options: Mapping[str, str],
) -> None:
    pixels = count_video_pixels(media)
    ensure_fits_in_time(pixels, IMPOSSIBLE_PIXELS_PER_SECOND)
    video_arguments = [
        "-map", "0:V",
        "-c:v", "libx264",
        "-preset", _choose_h264_preset(pixels),
        "-crf", str(get_h264_crf(options)),
        "-vf", PLAYABLE_FRAME_FILTER,
    ]

    run_video_encoding(_build_arguments(input_path, output_path, media, rules, video_arguments))


def _choose_h264_preset(pixels: float) -> str:
    if fits_in_time(pixels, DEFAULT_PRESET_PIXELS_PER_SECOND):
        return get_h264_preset()

    return FASTEST_H264_PRESET


def _build_copy_arguments(
    input_path: VideoPath,
    output_path: VideoPath,
    media: MediaInfo,
    rules: ContainerRules,
) -> list[FFmpegArgument]:
    video_arguments = ["-map", "0:V?", "-c:v", "copy"]

    if rules.has_faststart and any(video.codec == "hevc" for video in media.videos):
        video_arguments.extend(["-tag:v", "hvc1"])

    return _build_arguments(input_path, output_path, media, rules, video_arguments)


def _build_arguments(
    input_path: VideoPath,
    output_path: VideoPath,
    media: MediaInfo,
    rules: ContainerRules,
    video_arguments: list[str],
) -> list[FFmpegArgument]:
    faststart = ["-movflags", "+faststart"] if rules.has_faststart else []

    return [
        *build_input_arguments(input_path),
        *video_arguments,
        *_build_audio_arguments(media, rules),
        *_build_subtitle_arguments(media, rules),
        "-map_metadata", "0",
        *faststart,
        output_path,
    ]


def _build_audio_arguments(media: MediaInfo, rules: ContainerRules) -> list[str]:
    arguments = ["-map", "0:a?"]

    for position, audio in enumerate(media.audios):
        codec = "copy" if _is_accepted(audio.codec, rules.storable_audio) else "aac"
        arguments.extend([f"-c:a:{position}", codec])

    return arguments


def _build_subtitle_arguments(media: MediaInfo, rules: ContainerRules) -> list[str]:
    arguments = []
    subtitles = [subtitle for subtitle in media.subtitles if _can_keep_subtitle(subtitle, rules)]

    for position, subtitle in enumerate(subtitles):
        is_text = subtitle.codec in TEXT_SUBTITLE_CODECS
        codec = rules.text_subtitle_encoder if is_text else "copy"
        arguments.extend(["-map", f"0:{subtitle.index}", f"-c:s:{position}", codec])

    return arguments


def _can_keep_subtitle(subtitle: MediaStream, rules: ContainerRules) -> bool:
    return subtitle.codec in TEXT_SUBTITLE_CODECS or rules is MKV_RULES


def _is_playable(video: MediaStream, rules: ContainerRules) -> bool:
    if not _is_accepted(video.codec, rules.playable_video):
        return False

    if rules.playable_video is None or video.codec != "h264":
        return True

    return video.pixel_format in PLAYABLE_H264_PIXEL_FORMATS


def _is_accepted(codec: str, accepted: frozenset[str] | None) -> bool:
    return accepted is None or codec in accepted
