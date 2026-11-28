import numpy as np
from django.test import SimpleTestCase, TestCase

from studio.models import MusicTrack
from studio.services import music_synth
from studio.services.probe import duration_seconds, ffprobe_json

from .utils import TempMediaMixin


class SynthTests(SimpleTestCase):
    def test_duration_and_shape(self):
        for seconds in (5, 12.5):
            audio, info = music_synth.generate(seconds, seed=1)
            self.assertEqual(audio.shape, (int(seconds * music_synth.SAMPLE_RATE), 2))
            self.assertAlmostEqual(info.duration, seconds, places=2)

    def test_no_clipping_and_not_silent(self):
        for style in music_synth.STYLES:
            audio, _ = music_synth.generate(8, seed=4, style=style)
            peak = float(np.max(np.abs(audio)))
            self.assertLessEqual(peak, 0.9)  # normalised to -1 dBFS (~0.891)
            self.assertGreater(float(np.sqrt(np.mean(audio**2))), 0.02, style)
            self.assertFalse(np.isnan(audio).any())

    def test_deterministic_per_seed(self):
        a, ia = music_synth.generate(4, seed=42)
        b, ib = music_synth.generate(4, seed=42)
        c, _ = music_synth.generate(4, seed=43)
        np.testing.assert_array_equal(a, b)
        self.assertEqual(ia.description, ib.description)
        self.assertFalse(np.array_equal(a, c))

    def test_fades(self):
        audio, _ = music_synth.generate(10, seed=2)
        self.assertLess(float(np.max(np.abs(audio[:100]))), 0.05)
        self.assertLess(float(np.max(np.abs(audio[-100:]))), 0.05)

    def test_invalid_duration(self):
        with self.assertRaises(ValueError):
            music_synth.generate(0)


class CreateTrackTests(TempMediaMixin, TestCase):
    def test_create_track_saves_aac(self):
        track = music_synth.create_track(6, seed=7)
        self.assertEqual(track.source, MusicTrack.GENERATED)
        self.assertTrue(track.file.name.endswith(".m4a"))
        self.assertAlmostEqual(duration_seconds(track.file.path), 6, delta=0.2)
        streams = ffprobe_json(track.file.path)["streams"]
        self.assertEqual(streams[0]["codec_name"], "aac")
        self.assertEqual(int(streams[0]["channels"]), 2)
