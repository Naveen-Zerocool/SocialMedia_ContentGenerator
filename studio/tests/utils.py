"""Helpers shared by tests: temporary media root and sample files."""

import io
import shutil
import subprocess
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from PIL import Image


class TempMediaMixin:
    """Point MEDIA_ROOT at a throwaway folder for the test class."""

    @classmethod
    def setUpClass(cls):
        cls._media_dir = tempfile.mkdtemp(prefix="cg-media-")
        cls._media_override = override_settings(MEDIA_ROOT=cls._media_dir)
        cls._media_override.enable()
        super().setUpClass()

    @classmethod
    def tearDownClass(cls):
        super().tearDownClass()
        cls._media_override.disable()
        shutil.rmtree(cls._media_dir, ignore_errors=True)


def make_image_bytes(w=640, h=480, color=(200, 80, 40), fmt="JPEG") -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (w, h), color).save(buf, fmt)
    return buf.getvalue()


def image_upload(name="photo.jpg", w=640, h=480, color=(200, 80, 40)):
    return SimpleUploadedFile(name, make_image_bytes(w, h, color), content_type="image/jpeg")


def make_tone_bytes(seconds=2, fmt="mp3") -> bytes:
    """Generate a short sine tone with ffmpeg."""
    with tempfile.TemporaryDirectory() as d:
        out = f"{d}/tone.{fmt}"
        subprocess.run(
            ["ffmpeg", "-v", "error", "-f", "lavfi", "-i", f"sine=frequency=440:duration={seconds}", out],
            check=True,
        )
        with open(out, "rb") as fh:
            return fh.read()
