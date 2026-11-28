from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase

from studio.models import ImageAsset, MusicTrack

from .utils import TempMediaMixin, image_upload, make_tone_bytes


class AssetModelTests(TempMediaMixin, TestCase):
    def test_image_dimensions_and_orientation(self):
        land = ImageAsset.objects.create(image=image_upload("a.jpg", 800, 400))
        port = ImageAsset.objects.create(image=image_upload("b.jpg", 400, 800))
        sq = ImageAsset.objects.create(image=image_upload("c.jpg", 500, 510))
        self.assertEqual((land.width, land.height), (800, 400))
        self.assertEqual(land.orientation, ImageAsset.LANDSCAPE)
        self.assertEqual(port.orientation, ImageAsset.PORTRAIT)
        self.assertEqual(sq.orientation, ImageAsset.SQUARE)
        self.assertEqual(land.original_name, "a.jpg")

    def test_music_duration_is_probed(self):
        track = MusicTrack.objects.create(
            file=SimpleUploadedFile("tone.mp3", make_tone_bytes(2), content_type="audio/mpeg")
        )
        track.refresh_from_db()
        self.assertEqual(track.title, "tone")
        self.assertAlmostEqual(track.duration, 2.0, delta=0.2)
