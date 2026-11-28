import io
import os
import zipfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings

from studio.models import ImageAsset, MusicTrack
from studio.services import zip_import

from .utils import TempMediaMixin, make_image_bytes, make_tone_bytes


def _zip(entries: dict[str, bytes], compression=zipfile.ZIP_DEFLATED) -> SimpleUploadedFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=compression) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return SimpleUploadedFile("pack.zip", buf.getvalue(), "application/zip")


class ZipImportTests(TempMediaMixin, TestCase):
    def test_good_zip_with_folders_and_junk(self):
        up = _zip({
            "photos/a.jpg": make_image_bytes(),
            "photos/sub/b.png": make_image_bytes(fmt="PNG"),
            "__MACOSX/photos/._a.jpg": b"junk",
            "photos/.DS_Store": b"junk",
        })
        result = zip_import.import_files([up], zip_import.IMAGE, "batch1")
        self.assertEqual(len(result.created), 2)
        self.assertEqual(result.skipped, [])
        self.assertEqual(ImageAsset.objects.filter(uploaded_batch="batch1").count(), 2)

    def test_zip_slip_paths_are_rejected(self):
        up = _zip({"../../evil.jpg": make_image_bytes(), "/abs/evil2.jpg": make_image_bytes()})
        result = zip_import.import_files([up], zip_import.IMAGE)
        self.assertEqual(result.created, [])
        self.assertEqual(len(result.skipped), 2)
        self.assertTrue(all("unsafe path" in reason for _, reason in result.skipped))

    def test_saved_files_stay_inside_media_root(self):
        up = _zip({"deep/nested/c.jpg": make_image_bytes()})
        asset = zip_import.import_files([up], zip_import.IMAGE).created[0]
        path = os.path.realpath(asset.image.path)
        self.assertTrue(path.startswith(os.path.realpath(self._media_dir)))
        self.assertEqual(os.path.basename(path), "c.jpg")

    def test_non_image_and_fake_image(self):
        up = _zip({"readme.txt": b"hello", "fake.jpg": b"this is not a jpeg"})
        result = zip_import.import_files([up], zip_import.IMAGE)
        self.assertEqual(result.created, [])
        reasons = dict(result.skipped)
        self.assertIn("not an accepted", reasons["readme.txt"])
        self.assertIn("not a valid image", reasons["fake.jpg"])

    @override_settings(MAX_UPLOAD_MB=1)
    def test_oversize_zip_rejected(self):
        up = _zip({"big.jpg": b"\0" * (2 * 1024 * 1024)}, compression=zipfile.ZIP_STORED)
        result = zip_import.import_files([up], zip_import.IMAGE)
        self.assertEqual(result.created, [])
        self.assertIn("limit", result.skipped[0][1])

    def test_zip_bomb_ratio_rejected(self):
        up = _zip({"bomb.jpg": b"\0" * (5 * 1024 * 1024)})  # compresses ~1000:1
        result = zip_import.import_files([up], zip_import.IMAGE)
        self.assertEqual(result.created, [])
        self.assertIn("compression", result.skipped[0][1])

    def test_not_a_zip(self):
        up = SimpleUploadedFile("broken.zip", b"nope", "application/zip")
        result = zip_import.import_files([up], zip_import.IMAGE)
        self.assertIn("not a valid ZIP", result.skipped[0][1])

    def test_audio_import_and_validation(self):
        up = _zip({"music/song.mp3": make_tone_bytes(1), "music/fake.mp3": b"plain text"})
        result = zip_import.import_files([up], zip_import.AUDIO)
        self.assertEqual(len(result.created), 1)
        self.assertEqual(MusicTrack.objects.count(), 1)
        self.assertIn("audio", dict(result.skipped)["music/fake.mp3"])
