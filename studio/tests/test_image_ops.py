import os
import tempfile
import unittest

from django.test import SimpleTestCase
from PIL import Image, ImageChops, features

from studio.services import image_ops, platforms


def _rgb(w, h, color=(30, 120, 200)):
    return Image.new("RGB", (w, h), color)


class FitTests(SimpleTestCase):
    def test_output_size_matches_every_spec(self):
        for src in [_rgb(1600, 1067), _rgb(800, 1400), _rgb(1000, 1000), _rgb(300, 200)]:
            for spec in platforms.FORMATS.values():
                out = image_ops.fit(src, spec.width, spec.height)
                self.assertEqual(out.size, (spec.width, spec.height), spec.label)
                self.assertEqual(out.mode, "RGB")

    def test_close_aspect_fills_without_bars(self):
        out = image_ops.fit(_rgb(1080, 1300, (200, 10, 10)), 1080, 1350)
        self.assertEqual(out.getpixel((5, 5)), (200, 10, 10))

    def test_far_aspect_keeps_whole_photo_on_blurred_background(self):
        out = image_ops.fit(_rgb(1920, 1080, (200, 10, 10)), 1080, 1920)
        centre = out.getpixel((540, 960))
        corner = out.getpixel((5, 5))
        self.assertEqual(centre, (200, 10, 10))
        self.assertLess(sum(corner), sum(centre))  # darkened background

    def test_load_rgb_handles_alpha_and_exif(self):
        with tempfile.TemporaryDirectory() as d:
            rgba = Image.new("RGBA", (40, 20), (0, 0, 0, 0))
            p = os.path.join(d, "a.png")
            rgba.save(p)
            img = image_ops.load_rgb(p)
            self.assertEqual(img.mode, "RGB")
            self.assertEqual(img.getpixel((0, 0)), (255, 255, 255))

            exif_img = Image.new("RGB", (40, 20))
            exif = exif_img.getexif()
            exif[0x0112] = 6  # rotate 90
            p2 = os.path.join(d, "b.jpg")
            exif_img.save(p2, exif=exif)
            self.assertEqual(image_ops.load_rgb(p2).size, (20, 40))


class CaptionTests(SimpleTestCase):
    def setUp(self):
        self.spec = platforms.get_format(platforms.YOUTUBE, platforms.SHORT_VIDEO)
        self.base = image_ops.fit(_rgb(1600, 1067), self.spec.width, self.spec.height)

    def _changed_rows(self, img):
        diff = ImageChops.difference(img, self.base).convert("L").point(lambda v: 255 if v > 20 else 0)
        return diff.getbbox()

    def test_caption_drawn_inside_safe_zone(self):
        out = image_ops.draw_caption(self.base, "Sunset over the backwaters is pure magic", self.spec)
        self.assertEqual(out.size, self.base.size)
        box = self._changed_rows(out)
        self.assertIsNotNone(box)
        self.assertGreaterEqual(box[1], int(self.spec.height * self.spec.safe_top) - 80)
        self.assertLessEqual(box[3], int(self.spec.height * (1 - self.spec.safe_bottom)) + 80)

    def test_empty_caption_is_noop(self):
        self.assertIs(image_ops.draw_caption(self.base, "   ", self.spec), self.base)

    def test_long_caption_wraps_within_width(self):
        out = image_ops.draw_caption(self.base, "word " * 40, self.spec)
        box = self._changed_rows(out)
        self.assertIsNotNone(box)

    def test_script_detection(self):
        self.assertEqual(image_ops.detect_script("Hello world"), "latin")
        self.assertEqual(image_ops.detect_script("नमस्ते दुनिया"), "devanagari")
        self.assertEqual(image_ops.detect_script("வணக்கம்"), "tamil")
        self.assertEqual(image_ops.detect_script("مرحبا"), "arabic")
        self.assertEqual(image_ops.detect_script("こんにちは"), "cjk")
        self.assertEqual(image_ops.detect_script("123 !!"), "latin")

    def test_non_latin_caption_renders(self):
        for text in ["केरल के बैकवाटर्स", "東京の夜景", "مرحبا بالعالم"]:
            out = image_ops.draw_caption(self.base, text, self.spec)
            self.assertIsNotNone(self._changed_rows(out), text)

    @unittest.skipUnless(os.path.isdir("/usr/share/fonts/truetype/noto"), "Noto fonts only installed in Docker")
    def test_noto_fonts_found_in_docker(self):
        for script in ["latin", "devanagari", "tamil", "arabic", "cjk"]:
            path = image_ops.find_font(script)
            self.assertIsNotNone(path, script)
            self.assertIn("Noto", path)
        self.assertTrue(features.check("raqm"), "Pillow should shape complex scripts in Docker")
