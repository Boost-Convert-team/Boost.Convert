import os
from collections.abc import Mapping

from Blueprints.services.convertions_services.conversion_rules.conversion_option_values import (
    get_audio_bitrate,
    get_sample_rate,
)
from Blueprints.services.convertions_services.runtime.ffmpeg_runner import (
    FFmpegArgument,
    build_input_arguments,
    run_ffmpeg,
    run_ffmpeg_with_fallback,
)
from Blueprints.services.convertions_services.runtime.media_probe import (
    MediaInfo,
    MediaStream,
    ensure_complete_media,
    read_media_info,
)


COVER_CODECS = {"mjpeg", "png"}
LOSSLESS_CODECS = {"flac", "alac"}
TRANSPARENT_BITRATES = {"256k", "320k"}
FAST_LAME_LEVEL = "7"
MAX_WAV_BYTES = 4_000_000_000
WAV_TOO_BIG_MESSAGE = (
    "Este áudio é longo demais para WAV: o arquivo passaria de 4 GB. "
    "Converta para MP3 ou divida o áudio em partes."
)
WAV_CODEC_BY_SAMPLE_FORMAT = {"s16": "pcm_s16le", "s16p": "pcm_s16le", "s32": "pcm_s32le", "s32p": "pcm_s32le"}
DEFAULT_WAV_CODEC = "pcm_s24le"
BYTES_PER_SAMPLE = {"pcm_s16le": 2, "pcm_s24le": 3, "pcm_s32le": 4}


def convert_to_mp3(
    input_path: FFmpegArgument,
    output_path: FFmpegArgument,
    options: Mapping[str, str] | None = None,
) -> None:
    media = read_media_info(input_path)

    _convert_keeping_cover(input_path, output_path, media, _build_mp3_encoding(options or {}))


def convert_to_flac(input_path: FFmpegArgument, output_path: FFmpegArgument) -> None:
    media = read_media_info(input_path)

    _convert_keeping_cover(input_path, output_path, media, ["-c:a", "flac"])


def convert_to_wav(
    input_path: FFmpegArgument,
    output_path: FFmpegArgument,
    options: Mapping[str, str] | None = None,
) -> None:
    media = read_media_info(input_path)
    sample_rate = get_sample_rate(options or {})
    codec = _choose_wav_codec(media)
    _ensure_wav_fits(media, codec, sample_rate)

    arguments = [*build_input_arguments(input_path), "-vn", *_build_metadata_arguments(media, input_path)]

    if sample_rate:
        arguments.extend(["-ar", str(sample_rate)])

    run_ffmpeg([*arguments, "-c:a", codec, "-fs", str(MAX_WAV_BYTES), output_path])

    if os.path.getsize(output_path) >= MAX_WAV_BYTES * 0.999:
        raise RuntimeError(WAV_TOO_BIG_MESSAGE)

    ensure_complete_media(media, input_path, output_path)


def _build_mp3_encoding(options: Mapping[str, str]) -> list[str]:
    bitrate = get_audio_bitrate(options)
    encoding = ["-c:a", "libmp3lame", "-b:a", bitrate, "-id3v2_version", "3"]

    if bitrate in TRANSPARENT_BITRATES:
        encoding.extend(["-compression_level", FAST_LAME_LEVEL])

    return encoding


def _convert_keeping_cover(
    input_path: FFmpegArgument,
    output_path: FFmpegArgument,
    media: MediaInfo,
    encoding: list[str],
) -> None:
    base = [*build_input_arguments(input_path), *_build_metadata_arguments(media, input_path)]
    without_cover = [*base, "-vn", *encoding, output_path]
    cover = _find_cover(media)

    if cover is None:
        run_ffmpeg(without_cover)
    else:
        with_cover = [*base, *_build_cover_arguments(cover), *encoding, output_path]
        run_ffmpeg_with_fallback(with_cover, without_cover)

    ensure_complete_media(media, input_path, output_path)


def _build_cover_arguments(cover: MediaStream) -> list[str]:
    return [
        "-map", "0:a:0",
        "-map", f"0:{cover.index}",
        "-c:v", "copy",
        "-disposition:v:0", "attached_pic",
    ]


def _find_cover(media: MediaInfo) -> MediaStream | None:
    if not media.audios:
        return None

    return next((cover for cover in media.covers if cover.codec in COVER_CODECS), None)


def _build_metadata_arguments(media: MediaInfo, input_path: FFmpegArgument) -> list[str]:
    """OGG keeps title and artist on the audio stream, while the other containers keep them on the file."""

    is_ogg = os.path.splitext(os.fspath(input_path))[1].lower() == ".ogg"

    return ["-map_metadata", "0:s:a:0"] if is_ogg and media.audios else []


def _choose_wav_codec(media: MediaInfo) -> str:
    audio = media.audios[0] if media.audios else None

    if audio is None or audio.codec not in LOSSLESS_CODECS:
        return DEFAULT_WAV_CODEC

    return WAV_CODEC_BY_SAMPLE_FORMAT.get(audio.sample_format, DEFAULT_WAV_CODEC)


def _ensure_wav_fits(media: MediaInfo, codec: str, sample_rate: int | None) -> None:
    if not media.audios or not media.duration_seconds:
        return

    audio = media.audios[0]
    bytes_per_second = (sample_rate or audio.sample_rate) * audio.channels * BYTES_PER_SAMPLE[codec]

    if bytes_per_second * media.duration_seconds > MAX_WAV_BYTES:
        raise RuntimeError(WAV_TOO_BIG_MESSAGE)
