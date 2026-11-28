import io
import zipfile

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from studio.models import ImageAsset, MusicTrack

from .utils import TempMediaMixin, make_image_bytes, make_tone_bytes


class BulkUploadViewTests(TempMediaMixin, TestCase):
    def setUp(self):
        user = get_user_model().objects.create_superuser("admin", "a@example.com", "pw-12345-long")
        self.client.force_login(user)

    def test_page_loads_and_button_shown(self):
        self.assertEqual(self.client.get("/admin/studio/imageasset/bulk-upload/").status_code, 200)
        self.assertContains(self.client.get("/admin/studio/imageasset/"), "Bulk upload")

    def test_upload_multiple_images_and_zip(self):
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("trip/one.jpg", make_image_bytes())
            zf.writestr("trip/two.png", make_image_bytes(fmt="PNG"))
        files = [
            SimpleUploadedFile("a.jpg", make_image_bytes(), "image/jpeg"),
            SimpleUploadedFile("pack.zip", buf.getvalue(), "application/zip"),
        ]
        resp = self.client.post("/admin/studio/imageasset/bulk-upload/", {"files": files, "batch": "trip"})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(ImageAsset.objects.filter(uploaded_batch="trip").count(), 3)

    def test_upload_music(self):
        f = SimpleUploadedFile("song.mp3", make_tone_bytes(1), "audio/mpeg")
        resp = self.client.post("/admin/studio/musictrack/bulk-upload/", {"files": [f]})
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(MusicTrack.objects.count(), 1)

    def test_skipped_files_listed(self):
        f = SimpleUploadedFile("notes.txt", b"hello", "text/plain")
        resp = self.client.post("/admin/studio/imageasset/bulk-upload/", {"files": [f]})
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, "notes.txt")
        self.assertEqual(ImageAsset.objects.count(), 0)
