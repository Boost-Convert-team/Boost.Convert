import re
from dataclasses import dataclass

from Blueprints.services.convertions_services.runtime.ffmpeg_runner import (
    FFmpegArgument,
    is_input_truncated,
    read_ffmpeg_report,
)


INCOMPLETE_MEDIA_MESSAGE = (
    "O arquivo enviado está incompleto: falta parte do áudio ou do vídeo. "
    "Envie uma cópia completa do original."
)
MIN_COMPLETE_RATIO = 0.95
CHANNELS_BY_LAYOUT = {"mono": 1, "stereo": 2, "quad": 4, "2.1": 3, "4.0": 4, "5.0": 5, "5.1": 6, "6.1": 7, "7.1": 8}

DURATION_PATTERN = re.compile(r"^  Duration: (\d+):(\d+):(\d+(?:\.\d+)?)", re.MULTILINE)
STREAM_PATTERN = re.compile(
    r"^  Stream #0:(\d+)(?:\[\w+\])?(?:\([^)]*\))?: (Video|Audio|Subtitle): (\w+)(.*)$",
    re.MULTILINE,
)
PIXEL_FORMAT_PATTERN = re.compile(r", (\w+)(?:\([^)]*\))?, \d+x\d+")
FRAME_SIZE_PATTERN = re.compile(r", (\d+)x(\d+)")
FRAME_RATE_PATTERN = re.compile(r", ([\d.]+)(k?) fps")
SAMPLE_RATE_PATTERN = re.compile(r", (\d+) Hz, ([^,\s]+)(?: channels)?(?:, (\w+(?: \(\d+ bit\))?))?")


@dataclass(frozen=True)
class MediaStream:
    index: int
    kind: str
    codec: str
    is_cover: bool = False
    pixel_format: str = ""
    width: int = 0
    height: int = 0
    frame_rate: float = 0
    sample_rate: int = 0
    channels: int = 0
    sample_format: str = ""


@dataclass(frozen=True)
class MediaInfo:
    duration_seconds: float | None
    streams: tuple[MediaStream, ...]

    @property
    def videos(self) -> list[MediaStream]:
        return [stream for stream in self.streams if stream.kind == "video" and not stream.is_cover]

    @property
    def audios(self) -> list[MediaStream]:
        return [stream for stream in self.streams if stream.kind == "audio"]

    @property
    def subtitles(self) -> list[MediaStream]:
        return [stream for stream in self.streams if stream.kind == "subtitle"]

    @property
    def covers(self) -> list[MediaStream]:
        return [stream for stream in self.streams if stream.is_cover]


def read_media_info(input_path: FFmpegArgument) -> MediaInfo:
    return parse_media_info(read_ffmpeg_report(input_path))


def parse_media_info(report: str) -> MediaInfo:
    return MediaInfo(
        duration_seconds=_parse_duration(report),
        streams=tuple(_build_stream(match) for match in STREAM_PATTERN.finditer(report)),
    )


def ensure_complete_media(
    media: MediaInfo,
    input_path: FFmpegArgument,
    output_path: FFmpegArgument,
    max_seconds: int | None = None,
) -> None:
    """Refuses a cut upload, which FFmpeg converts up to the cut and reports as success."""

    if not media.duration_seconds:
        return

    expected_seconds = min(media.duration_seconds, max_seconds or media.duration_seconds)
    output_seconds = read_media_info(output_path).duration_seconds

    if output_seconds is None or output_seconds >= expected_seconds * MIN_COMPLETE_RATIO:
        return

    if _has_exact_duration(media) or is_input_truncated(input_path):
        raise RuntimeError(INCOMPLETE_MEDIA_MESSAGE)


def _has_exact_duration(media: MediaInfo) -> bool:
    return any(audio.codec == "flac" for audio in media.audios) and not media.videos


def _parse_duration(report: str) -> float | None:
    match = DURATION_PATTERN.search(report)

    if match is None:
        return None

    hours, minutes, seconds = match.groups()

    return int(hours) * 3600 + int(minutes) * 60 + float(seconds)


def _build_stream(match: re.Match[str]) -> MediaStream:
    index, kind, codec, details = match.groups()

    if kind == "Video":
        return _build_video_stream(int(index), codec, details)

    if kind == "Audio":
        return _build_audio_stream(int(index), codec, details)

    return MediaStream(int(index), "subtitle", codec)


def _build_video_stream(index: int, codec: str, details: str) -> MediaStream:
    pixel_format = PIXEL_FORMAT_PATTERN.search(details)
    frame_size = FRAME_SIZE_PATTERN.search(details)
    frame_rate = FRAME_RATE_PATTERN.search(details)

    return MediaStream(
        index=index,
        kind="video",
        codec=codec,
        is_cover="(attached pic)" in details,
        pixel_format=pixel_format.group(1) if pixel_format else "",
        width=int(frame_size.group(1)) if frame_size else 0,
        height=int(frame_size.group(2)) if frame_size else 0,
        frame_rate=_parse_frame_rate(frame_rate),
    )


def _parse_frame_rate(match: re.Match[str] | None) -> float:
    if match is None:
        return 0

    return float(match.group(1)) * (1000 if match.group(2) else 1)


def _build_audio_stream(index: int, codec: str, details: str) -> MediaStream:
    match = SAMPLE_RATE_PATTERN.search(details)

    if match is None:
        return MediaStream(index, "audio", codec)

    sample_rate, layout, sample_format = match.groups()

    return MediaStream(
        index=index,
        kind="audio",
        codec=codec,
        sample_rate=int(sample_rate),
        channels=_count_channels(layout),
        sample_format=sample_format or "",
    )


def _count_channels(layout: str) -> int:
    if layout.isdigit():
        return int(layout)

    return CHANNELS_BY_LAYOUT.get(layout.split("(")[0], 2)
