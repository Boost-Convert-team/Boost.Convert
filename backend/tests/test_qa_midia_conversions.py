import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch


BACKEND_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(BACKEND_ROOT))

from Blueprints.services.convertions_services.audios import audio_conversion
from Blueprints.services.convertions_services.audios.flac_to_mp3_service import convert_flac_mp3
from Blueprints.services.convertions_services.audios.flac_to_wav_service import convert_flac_wav
from Blueprints.services.convertions_services.audios.mp3_to_mp4_service import convert_mp3_mp4
from Blueprints.services.convertions_services.audios.mp3_to_wav_service import convert_mp3_wav
from Blueprints.services.convertions_services.audios.ogg_to_mp3_service import convert_ogg_mp3
from Blueprints.services.convertions_services.audios.wav_to_flac_service import convert_wav_flac
from Blueprints.services.convertions_services.errors.conversion_errors import (
    build_friendly_conversion_error,
    get_user_friendly_conversion_error,
)
from Blueprints.services.convertions_services.runtime.ffmpeg_runner import (
    get_ffmpeg_command,
    read_ffmpeg_report,
    run_ffmpeg,
)
from Blueprints.services.convertions_services.runtime.media_probe import (
    INCOMPLETE_MEDIA_MESSAGE,
    parse_media_info,
    read_media_info,
)
from Blueprints.services.convertions_services.videos import (
    mp4_to_gif_service,
    mp4_to_webm_service,
    video_preservation,
)
from Blueprints.services.convertions_services.videos.avi_to_mp4_service import convert_avi_mp4
from Blueprints.services.convertions_services.videos.encoding_budget import VIDEO_TOO_LONG_MESSAGE
from Blueprints.services.convertions_services.videos.mkv_to_mp4_service import convert_mkv_mp4
from Blueprints.services.convertions_services.videos.mov_to_mp4_service import convert_mov_mp4
from Blueprints.services.convertions_services.videos.mp4_to_gif_service import convert_mp4_gif
from Blueprints.services.convertions_services.videos.mp4_to_mkv_service import convert_mp4_mkv
from Blueprints.services.convertions_services.videos.mp4_to_mov_service import convert_mp4_mov
from Blueprints.services.convertions_services.videos.mp4_to_mp3_service import convert_mp4_mp3
from Blueprints.services.convertions_services.videos.mp4_to_wav_service import convert_mp4_wav
from Blueprints.services.convertions_services.videos.mp4_to_webm_service import convert_mp4_webm
from Blueprints.services.convertions_services.videos.webm_to_mp4_service import convert_webm_mp4


TITLE = "Audiência de instrução – ação nº 5"
VIDEO_SOURCE = ("-f", "lavfi", "-i", "testsrc2=s=320x180:r=15:d=2")
AUDIO_SOURCE = ("-f", "lavfi", "-i", "sine=440:r=48000:d=2")
H264 = ("-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p")
ORIGINAL_GIF_OPTIONS = {"gif_fps": "original", "gif_width": "original", "gif_duration": "original"}


class MediaTestCase(unittest.TestCase):
    def setUp(self) -> None:
        self.folder = Path(tempfile.mkdtemp(prefix="midia ação "))
        self.addCleanup(shutil.rmtree, self.folder, ignore_errors=True)

    def path(self, name: str) -> str:
        return str(self.folder / name)

    def create(self, name: str, *arguments: str) -> str:
        path = self.path(name)
        run_ffmpeg([*arguments, path])

        return path

    def create_mp4(self, name: str = "video.mp4", *extra: str) -> str:
        return self.create(name, *VIDEO_SOURCE, *AUDIO_SOURCE, *H264, "-c:a", "aac", *extra)

    def create_cover(self) -> str:
        return self.create("capa.jpg", "-f", "lavfi", "-i", "testsrc2=s=200x200", "-frames:v", "1")

    def write(self, name: str, content: bytes) -> str:
        path = self.path(name)
        Path(path).write_bytes(content)

        return path

    def cut(self, source: str, name: str, ratio: float) -> str:
        content = Path(source).read_bytes()

        return self.write(name, content[: int(len(content) * ratio)])

    def read_frames(self, path: str) -> list[list[str]]:
        completed = subprocess.run(
            [get_ffmpeg_command(), "-v", "error", "-i", path, "-map", "0:v:0", "-f", "framemd5", "-"],
            capture_output=True,
            text=True,
            check=True,
        )

        return [line.replace(" ", "").split(",") for line in completed.stdout.splitlines() if line[0] != "#"]

    def read_image_hashes(self, path: str) -> list[str]:
        return [frame[-1] for frame in self.read_frames(path)]


class MediaProbeTests(unittest.TestCase):
    def test_reads_streams_of_every_kind(self) -> None:
        media = parse_media_info(
            "  Duration: 01:02:03.50, start: 0.000000, bitrate: 100 kb/s\n"
            "  Stream #0:0[0x1](pt-BR): Video: h264 (High) (avc1 / 0x31637661), yuv420p(tv, bt709, progressive), "
            "1920x1080 [SAR 1:1 DAR 16:9], 8000 kb/s, 29.97 fps, 30 tbr, 90k tbn (default)\n"
            "  Stream #0:1: Audio: flac, 96000 Hz, 5.1(side), s32 (24 bit) (default)\n"
            "  Stream #0:2: Video: mjpeg (Baseline), yuvj420p(pc, bt470bg/unknown/unknown), 300x300, 90k tbr (attached pic)\n"
            "  Stream #0:3: Subtitle: hdmv_pgs_subtitle\n"
        )

        video, audio = media.videos[0], media.audios[0]
        self.assertEqual(3723.5, media.duration_seconds)
        self.assertEqual(("h264", "yuv420p", 1920, 1080, 29.97), (video.codec, video.pixel_format, video.width, video.height, video.frame_rate))
        self.assertEqual(("flac", 96000, 6, "s32 (24 bit)"), (audio.codec, audio.sample_rate, audio.channels, audio.sample_format))
        self.assertEqual([2], [cover.index for cover in media.covers])
        self.assertEqual(["hdmv_pgs_subtitle"], [subtitle.codec for subtitle in media.subtitles])


class MaliciousInputTests(MediaTestCase):
    def test_concat_script_disguised_as_media_cannot_read_other_files(self) -> None:
        self.create("segredo.wav", *AUDIO_SOURCE)
        script = b"ffconcat version 1.0\nfile segredo.wav\n"
        mp3 = self.write("a.mp3", b"ID3\x04\x00\x00\x00\x00\x00\x00" + script)
        webm = self.write("a.webm", script)

        with self.assertRaises(subprocess.CalledProcessError):
            convert_mp3_wav(mp3, self.path("a.wav"))

        with self.assertRaises(subprocess.CalledProcessError):
            convert_webm_mp4(webm, self.path("a.mp4"))

    def test_playlist_disguised_as_media_is_refused(self) -> None:
        self.create("trecho.aac", *AUDIO_SOURCE)
        playlist = b"#EXTM3U\n#EXT-X-TARGETDURATION:2\n#EXTINF:2,\ntrecho.aac\n#EXT-X-ENDLIST\n"
        webm = self.write("a.webm", playlist)

        with self.assertRaises(subprocess.CalledProcessError):
            convert_webm_mp4(webm, self.path("a.mp4"))


class AudioTests(MediaTestCase):
    def test_flac_to_mp3_keeps_cover_and_title(self) -> None:
        flac = self.create(
            "capa.flac",
            *AUDIO_SOURCE,
            "-i", self.create_cover(),
            "-map", "0", "-map", "1",
            "-c:v", "copy",
            "-disposition:v", "attached_pic",
            "-metadata", f"title={TITLE}",
        )

        convert_flac_mp3(flac, self.path("capa.mp3"))

        self.assertEqual(["mjpeg"], [cover.codec for cover in read_media_info(self.path("capa.mp3")).covers])
        self.assertIn(TITLE, read_ffmpeg_report(self.path("capa.mp3")))

    def test_whatsapp_ogg_keeps_title_in_mp3(self) -> None:
        ogg = self.create("PTT áudio.ogg", *AUDIO_SOURCE, "-c:a", "libopus", "-metadata", f"title={TITLE}")

        convert_ogg_mp3(ogg, self.path("audio.mp3"))

        self.assertIn(TITLE, read_ffmpeg_report(self.path("audio.mp3")))

    def test_flac_to_wav_keeps_bit_depth(self) -> None:
        for bits, codec in ((16, "pcm_s16le"), (24, "pcm_s24le")):
            wav = self.create(f"{bits}.wav", *AUDIO_SOURCE, "-c:a", codec)
            convert_wav_flac(wav, self.path(f"{bits}.flac"))
            convert_flac_wav(self.path(f"{bits}.flac"), self.path(f"{bits}_volta.wav"))

            self.assertEqual(codec, read_media_info(self.path(f"{bits}_volta.wav")).audios[0].codec)

    def test_mp3_to_mp4_has_playable_video_with_the_audio_length(self) -> None:
        for sample_rate in ("44100", "8000"):
            mp3 = self.create(f"{sample_rate}.mp3", *AUDIO_SOURCE, "-ar", sample_rate)
            convert_mp3_mp4(mp3, self.path(f"{sample_rate}.mp4"))
            media = read_media_info(self.path(f"{sample_rate}.mp4"))

            self.assertEqual(("h264", "yuv420p"), (media.videos[0].codec, media.videos[0].pixel_format))
            self.assertAlmostEqual(2, media.duration_seconds, delta=0.5)

        self.assertEqual([], [*self.folder.glob("*.still.mp4"), *self.folder.glob("*.m4a")])

    def test_wav_above_four_gigabytes_is_refused_before_writing(self) -> None:
        flac = self.create("longo.flac", *AUDIO_SOURCE)

        with patch.object(audio_conversion, "MAX_WAV_BYTES", 100_000):
            with self.assertRaises(RuntimeError) as context:
                convert_flac_wav(flac, self.path("longo.wav"))

        self.assertIn("4 GB", get_user_friendly_conversion_error(context.exception))
        self.assertFalse(Path(self.path("longo.wav")).exists())

    def test_cut_flac_is_refused(self) -> None:
        flac = self.create("inteiro.flac", *AUDIO_SOURCE)

        with self.assertRaisesRegex(RuntimeError, INCOMPLETE_MEDIA_MESSAGE):
            convert_flac_mp3(self.cut(flac, "cortado.flac", 0.4), self.path("a.mp3"))


class VideoContainerTests(MediaTestCase):
    def assert_browser_playable(self, path: str) -> None:
        media = read_media_info(path)
        self.assertTrue(media.videos)

        for video in media.videos:
            self.assertEqual("h264", video.codec)
            self.assertIn(video.pixel_format, {"yuv420p", "yuvj420p"})

        for audio in media.audios:
            self.assertIn(audio.codec, {"aac", "mp3"})

    def test_outputs_play_in_browsers_whatever_the_source_codec(self) -> None:
        sources = (
            (convert_avi_mp4, "xvid.avi", ("-c:v", "mpeg4", "-c:a", "mp3")),
            (convert_avi_mp4, "camera.avi", ("-c:v", "mjpeg", "-c:a", "pcm_s16le")),
            (convert_mov_mp4, "prores.mov", ("-c:v", "prores_ks", "-c:a", "pcm_s24le")),
            (convert_mov_mp4, "iphone.mov", ("-c:v", "libx265", "-pix_fmt", "yuv420p10le", "-tag:v", "hvc1", "-c:a", "aac")),
            (convert_mkv_mp4, "ac3.mkv", (*H264, "-c:a", "ac3")),
            (convert_webm_mp4, "vp9.webm", ("-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8", "-c:a", "libopus")),
        )

        for convert, name, codecs in sources:
            with self.subTest(name):
                source = self.create(name, *VIDEO_SOURCE, *AUDIO_SOURCE, *codecs)
                convert(source, self.path(f"{name}.mp4"))
                self.assert_browser_playable(self.path(f"{name}.mp4"))

    def test_odd_dimensions_become_even(self) -> None:
        source = self.create("impar.avi", *VIDEO_SOURCE, "-vf", "scale=321:181,format=yuv444p", "-c:v", "mjpeg", "-strict", "-1")

        convert_avi_mp4(source, self.path("par.mp4"))

        video = read_media_info(self.path("par.mp4")).videos[0]
        self.assertEqual((320, 180), (video.width, video.height))

    def test_mkv_with_subtitle_and_attachment_keeps_video_untouched(self) -> None:
        subtitle = self.write("legenda.srt", "1\n00:00:00,100 --> 00:00:01,000\nExcelência, ação\n".encode())
        source = self.create(
            "legenda.mkv",
            "-i", self.create_mp4(),
            "-i", subtitle,
            "-map", "0", "-map", "1",
            "-c", "copy",
            "-attach", self.write("fonte.ttf", b"fonte"),
            "-metadata:s:t", "mimetype=application/x-truetype-font",
        )

        convert_mkv_mp4(source, self.path("saida.mp4"))
        convert_mp4_mkv(self.path("saida.mp4"), self.path("volta.mkv"))

        self.assertEqual(["mov_text"], [item.codec for item in read_media_info(self.path("saida.mp4")).subtitles])
        self.assertEqual(["subrip"], [item.codec for item in read_media_info(self.path("volta.mkv")).subtitles])
        self.assertEqual(self.read_image_hashes(source), self.read_image_hashes(self.path("volta.mkv")))

    def test_avi_h264_with_b_frames_keeps_display_order(self) -> None:
        source = self.create("b.avi", *VIDEO_SOURCE, "-c:v", "libx264", "-preset", "fast", "-bf", "2", "-pix_fmt", "yuv420p")

        convert_avi_mp4(source, self.path("b.mp4"))

        frame_times = [frame[2] for frame in self.read_frames(self.path("b.mp4"))]
        self.assertEqual([str(position) for position in range(30)], frame_times)

    def test_phone_rotation_survives_every_container(self) -> None:
        source = self.create("deitado.mp4", "-display_rotation", "90", "-i", self.create_mp4(), "-c", "copy")

        for convert, name in ((convert_mp4_mkv, "a.mkv"), (convert_mp4_mov, "a.mov")):
            convert(source, self.path(name))
            self.assertIn("rotation of 90", read_ffmpeg_report(self.path(name)))

        convert_mp4_webm(source, self.path("a.webm"))
        video = read_media_info(self.path("a.webm")).videos[0]
        self.assertEqual((180, 320), (video.width, video.height))

    def test_hevc_too_long_to_encode_is_copied_with_apple_tag(self) -> None:
        source = self.create("longo.mov", *VIDEO_SOURCE, "-c:v", "libx265", "-pix_fmt", "yuv420p", "-tag:v", "hvc1")

        with patch.object(video_preservation, "FASTEST_PRESET_PIXELS_PER_SECOND", 1):
            convert_mov_mp4(source, self.path("longo.mp4"))

        self.assertIn("hevc (Main) (hvc1", read_ffmpeg_report(self.path("longo.mp4")))

    def test_encoding_timeout_falls_back_to_copy(self) -> None:
        source = self.create("lento.mov", *VIDEO_SOURCE, "-c:v", "libx265", "-pix_fmt", "yuv420p", "-tag:v", "hvc1")

        with patch.object(video_preservation, "run_video_encoding", side_effect=subprocess.TimeoutExpired("ffmpeg", 1)):
            convert_mov_mp4(source, self.path("lento.mp4"))

        self.assertEqual("hevc", read_media_info(self.path("lento.mp4")).videos[0].codec)

    def test_cut_upload_is_refused_instead_of_delivering_half_video(self) -> None:
        whole = self.create_mp4("inteiro.mp4", "-movflags", "+faststart")
        source = self.cut(whole, "cortado.mp4", 0.5)
        converters = (
            (convert_mp4_mkv, "a.mkv"),
            (convert_mp4_mov, "a.mov"),
            (convert_mp4_webm, "a.webm"),
            (convert_mp4_gif, "a.gif"),
            (convert_mp4_mp3, "a.mp3"),
            (convert_mp4_wav, "a.wav"),
        )

        for convert, name in converters:
            with self.subTest(name), self.assertRaisesRegex(RuntimeError, INCOMPLETE_MEDIA_MESSAGE):
                convert(source, self.path(name))

    def test_video_longer_than_audio_is_not_mistaken_for_a_cut_file(self) -> None:
        source = self.create("curto.mp4", *VIDEO_SOURCE, "-f", "lavfi", "-i", "sine=440:d=1", *H264, "-c:a", "aac")

        convert_mp4_mp3(source, self.path("curto.mp3"))

        self.assertAlmostEqual(1, read_media_info(self.path("curto.mp3")).duration_seconds, delta=0.2)


class WebmTests(MediaTestCase):
    def test_streams_already_in_webm_codecs_are_copied(self) -> None:
        source = self.create(
            "vp9.mp4",
            *VIDEO_SOURCE,
            *AUDIO_SOURCE,
            "-c:v", "libvpx-vp9", "-deadline", "realtime", "-cpu-used", "8",
            "-c:a", "libopus",
        )

        with patch.object(mp4_to_webm_service, "run_video_encoding") as run_video_encoding:
            convert_mp4_webm(source, self.path("a.webm"))

        run_video_encoding.assert_not_called()
        self.assertEqual("vp9", read_media_info(self.path("a.webm")).videos[0].codec)

    def test_surround_audio_is_accepted(self) -> None:
        source = self.create(
            "cinema.mp4",
            *VIDEO_SOURCE,
            *AUDIO_SOURCE,
            *H264,
            "-c:a", "ac3",
            "-af", "aformat=channel_layouts=5.1(side)",
        )

        convert_mp4_webm(source, self.path("cinema.webm"))

        self.assertEqual(6, read_media_info(self.path("cinema.webm")).audios[0].channels)

    def test_impossible_length_fails_fast_with_clear_message(self) -> None:
        source = self.create_mp4()

        with patch.object(mp4_to_webm_service, "IMPOSSIBLE_PIXELS_PER_SECOND", 1):
            with self.assertRaises(RuntimeError) as context:
                convert_mp4_webm(source, self.path("a.webm"))

        self.assertEqual(VIDEO_TOO_LONG_MESSAGE, get_user_friendly_conversion_error(context.exception))


class GifTests(MediaTestCase):
    def test_two_passes_produce_the_same_gif_as_one(self) -> None:
        source = self.create_mp4()
        convert_mp4_gif(source, self.path("um.gif"), ORIGINAL_GIF_OPTIONS)

        with patch.object(mp4_to_gif_service, "MAX_SINGLE_PASS_PIXELS", 0):
            convert_mp4_gif(source, self.path("dois.gif"), ORIGINAL_GIF_OPTIONS)

        self.assertEqual(Path(self.path("um.gif")).read_bytes(), Path(self.path("dois.gif")).read_bytes())
        self.assertEqual([], list(self.folder.glob("*.palette.png")))

    def test_huge_gif_is_refused_with_clear_message(self) -> None:
        source = self.create_mp4()

        with patch.object(mp4_to_gif_service, "MAX_GIF_PIXELS", 1_000):
            with self.assertRaises(RuntimeError) as context:
                convert_mp4_gif(source, self.path("a.gif"), ORIGINAL_GIF_OPTIONS)

        self.assertIn("grande demais", get_user_friendly_conversion_error(context.exception))

    def test_audio_only_mp4_does_not_blame_missing_audio(self) -> None:
        source = self.create("so_audio.mp4", *AUDIO_SOURCE, "-c:a", "aac")

        with self.assertRaises(RuntimeError) as context:
            convert_mp4_gif(source, self.path("a.gif"))

        self.assertIn("só áudio", build_friendly_conversion_error(context.exception).message)


if __name__ == "__main__":
    unittest.main()
