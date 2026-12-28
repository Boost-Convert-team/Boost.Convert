import subprocess

from Blueprints.services.convertions_services.runtime.ffmpeg_runner import (
    FFmpegArgument,
    build_input_arguments,
    run_ffmpeg,
)
from Blueprints.services.convertions_services.runtime.media_probe import (
    MediaInfo,
    read_media_info,
)
from Blueprints.services.convertions_services.validation.file_security import remove_file_quietly


BACKGROUND = "color=c=0x111827:s=1280x720:r=1"
FIT_COVER_FILTER = (
    "scale=1280:720:force_original_aspect_ratio=decrease:force_divisible_by=2:out_range=tv,"
    "format=yuv420p"
)
STILL_FRAMES = "10"
AUDIO_BITRATE = "192k"
# Com o servidor ocupado, a espera padrão de 10 s acaba antes de o áudio chegar, e o vídeo sai mais longo que a música.
MAX_AUDIO_WAIT_SECONDS = "36000"


def convert_mp3_mp4(input_path, output_path, options=None):
    """Repeats a ten-second still clip under the audio, so only one image is encoded for any length."""

    still_path = f"{output_path}.still.mp4"
    audio_path = f"{output_path}.audio.m4a"

    try:
        _create_still_clip(input_path, still_path, read_media_info(input_path))

        try:
            _join_still_and_audio(input_path, still_path, output_path)
        except subprocess.CalledProcessError:
            _encode_audio(input_path, audio_path)
            _join_still_and_audio(audio_path, still_path, output_path)
    finally:
        remove_file_quietly(still_path)
        remove_file_quietly(audio_path)


def _create_still_clip(input_path: FFmpegArgument, still_path: str, media: MediaInfo) -> None:
    run_ffmpeg([
        *build_input_arguments(input_path),
        "-filter_complex", _build_still_filter(media),
        "-map", "[video]",
        "-frames:v", STILL_FRAMES,
        "-c:v", "libx264",
        "-preset", "veryfast",
        "-tune", "stillimage",
        "-crf", "18",
        "-pix_fmt", "yuv420p",
        "-g", STILL_FRAMES,
        "-bf", "0",
        still_path,
    ])


def _build_still_filter(media: MediaInfo) -> str:
    if not media.covers:
        return f"{BACKGROUND}[video]"

    cover_index = media.covers[0].index

    return (
        f"{BACKGROUND}[background];"
        f"[0:{cover_index}]{FIT_COVER_FILTER}[cover];"
        "[background][cover]overlay=(W-w)/2:(H-h)/2:eof_action=repeat[video]"
    )


def _join_still_and_audio(
    audio_path: FFmpegArgument,
    still_path: str,
    output_path: FFmpegArgument,
) -> None:
    run_ffmpeg([
        *build_input_arguments(audio_path),
        "-stream_loop", "-1",
        "-i", still_path,
        "-map", "1:v",
        "-map", "0:a:0",
        "-c", "copy",
        "-map_metadata", "0",
        "-shortest",
        "-shortest_buf_duration", MAX_AUDIO_WAIT_SECONDS,
        "-movflags", "+faststart",
        output_path,
    ])


def _encode_audio(input_path: FFmpegArgument, audio_path: str) -> None:
    run_ffmpeg([
        *build_input_arguments(input_path),
        "-vn",
        "-c:a", "aac",
        "-b:a", AUDIO_BITRATE,
        audio_path,
    ])
