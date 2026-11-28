from django.test import SimpleTestCase

from studio.services import platforms as P


class PlatformSpecTests(SimpleTestCase):
    def test_every_platform_has_at_least_one_format(self):
        for key, _ in P.PLATFORM_CHOICES:
            self.assertTrue(P.formats_for(key), key)
            self.assertIn(key, P.PLATFORMS)

    def test_dimensions_are_even_and_aspects_match_format(self):
        for (platform, fmt), spec in P.FORMATS.items():
            self.assertEqual(spec.width % 2, 0, spec.label)
            self.assertEqual(spec.height % 2, 0, spec.label)
            if fmt == P.SHORT_VIDEO:
                self.assertAlmostEqual(spec.aspect, 9 / 16, places=3)
            if fmt == P.LONG_VIDEO:
                self.assertAlmostEqual(spec.aspect, 16 / 9, places=3)

    def test_video_formats_have_duration_cap(self):
        for spec in P.FORMATS.values():
            if spec.is_video:
                self.assertIsNotNone(spec.max_seconds, spec.label)
            else:
                self.assertGreaterEqual(spec.max_images, 1)

    def test_lookup_errors(self):
        with self.assertRaises(P.UnsupportedFormat):
            P.get_format(P.THREADS, P.LONG_VIDEO)
        with self.assertRaises(P.UnsupportedFormat):
            P.get_platform("tiktok")

    def test_key_limits(self):
        self.assertEqual(P.get_platform(P.X).text.description, 280)
        self.assertEqual(P.get_platform(P.THREADS).text.description, 500)
        self.assertEqual(P.get_platform(P.YOUTUBE).text.title, 100)
        self.assertEqual(P.get_platform(P.REDDIT).text.max_hashtags, 0)

    def test_target_choices_round_trip(self):
        for value, _ in P.target_choices():
            platform, fmt = value.split(":")
            P.get_format(platform, fmt)
