import os
import tempfile

from django.test import SimpleTestCase
from PIL import Image

from studio.services import image_ops, music_synth, platforms, video
from studio.services.probe import ffprobe_json


class TimingTests(SimpleTestCase):
    def test_total_length(self):
        t = video.plan_timing(5, 4, None)
        self.assertEqual(t.total, 5 * 4 + 0.8)

    def test_capped_by_platform_max(self):
        t = video.plan_timing(5, 40, 140)
        self.assertLessEqual(t.total, 140)
        self.assertAlmostEqual(t.total, 140, places=1)

    def test_single_image_has_no_transition(self):
        self.assertEqual(video.plan_timing(1, 3, None).transition, 0)

    def test_needs_images(self):
        with self.assertRaises(video.RenderError):
            video.plan_timing(0, 3, None)


class RenderTests(SimpleTestCase):
    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.tmp = tempfile.TemporaryDirectory()
        cls.dir = cls.tmp.name
        cls.music = os.path.join(cls.dir, "music.wav")
        audio, _ = music_synth.generate(5, seed=1)  # shorter than the video, so it must loop
        music_synth.write_wav(cls.music, audio)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()
        super().tearDownClass()

    def _frames(self, spec, n=3):
        paths = []
        for i in range(n):
            img = image_ops.fit(Image.new("RGB", (1200, 800), (60 * i, 100, 200)), spec.width, spec.height)
            p = os.path.join(self.dir, f"{spec.platform}_{spec.format}_{i}.jpg")
            image_ops.save_jpeg(img, p)
            paths.append(p)
        return paths

    def _check(self, path, spec, expected_seconds):
        info = ffprobe_json(path)
        v = next(s for s in info["streams"] if s["codec_type"] == "video")
        a = next(s for s in info["streams"] if s["codec_type"] == "audio")
        self.assertEqual((v["width"], v["height"]), (spec.width, spec.height))
        self.assertEqual(v["codec_name"], "h264")
        self.assertEqual(v["pix_fmt"], "yuv420p")
        self.assertEqual(v["r_frame_rate"], "30/1")
        self.assertEqual(a["codec_name"], "aac")
        self.assertEqual(int(a["sample_rate"]), 48000)
        self.assertAlmostEqual(float(info["format"]["duration"]), expected_seconds, delta=0.15)

    def test_vertical_short_with_music(self):
        spec = platforms.get_format(platforms.YOUTUBE, platforms.SHORT_VIDEO)
        out = os.path.join(self.dir, "short.mp4")
        timing = video.render_video(self._frames(spec), out, spec, 2.5, self.music, seed=1)
        self._check(out, spec, timing.total)
        thumb = os.path.join(self.dir, "thumb.jpg")
        video.extract_thumbnail(out, thumb, spec.thumbnail)
        with Image.open(thumb) as im:
            self.assertEqual(im.size, spec.thumbnail)

    def test_landscape_without_music(self):
        spec = platforms.get_format(platforms.X, platforms.LONG_VIDEO)
        out = os.path.join(self.dir, "land.mp4")
        timing = video.render_video(self._frames(spec, 2), out, spec, 2, None, seed=2)
        self._check(out, spec, timing.total)

    def test_rejects_image_format(self):
        spec = platforms.get_format(platforms.INSTAGRAM, platforms.CAROUSEL)
        with self.assertRaises(video.RenderError):
            video.render_video([], "x.mp4", spec, 2)
