from Blueprints.services.convertions_services.conversion_rules.conversion_option_values import (
    get_conversion_timeout_seconds,
)
from Blueprints.services.convertions_services.runtime.media_probe import MediaInfo, MediaStream


DEFAULT_FRAME_RATE = 30
VIDEO_TOO_LONG_MESSAGE = (
    "Este vídeo é longo demais para esta conversão. "
    "Divida o vídeo em partes menores e tente novamente."
)


def count_video_pixels(media: MediaInfo) -> float:
    """Total pixels to encode, or zero when the file does not say how long it is."""

    duration = media.duration_seconds or 0

    return sum(count_pixels_per_second(video) * duration for video in media.videos)


def count_pixels_per_second(video: MediaStream) -> float:
    return video.width * video.height * (video.frame_rate or DEFAULT_FRAME_RATE)


def fits_in_time(pixels: float, pixels_per_second: int) -> bool:
    return pixels <= pixels_per_second * get_conversion_timeout_seconds()


def ensure_fits_in_time(pixels: float, pixels_per_second: int) -> None:
    if not fits_in_time(pixels, pixels_per_second):
        raise RuntimeError(VIDEO_TOO_LONG_MESSAGE)
