import datetime

from django.test import TestCase

from studio.models import Campaign, CampaignTarget, DayPost, DayPostImage, ImageAsset, PlatformOutput

from .utils import TempMediaMixin, image_upload


class OutputModelTests(TempMediaMixin, TestCase):
    def setUp(self):
        self.c = Campaign.objects.create(name="C", topic="t", start_date=datetime.date(2026, 12, 1))
        self.t = CampaignTarget.objects.create(campaign=self.c, platform="instagram", format="carousel")
        self.d = DayPost.objects.create(campaign=self.c, day_number=1, date=self.c.start_date)
        self.imgs = [ImageAsset.objects.create(image=image_upload(f"{i}.jpg")) for i in range(3)]
        for pos, img in reversed(list(enumerate(self.imgs))):
            DayPostImage.objects.create(day_post=self.d, image=img, position=pos, caption=f"cap{pos}")

    def test_ordered_images_and_captions(self):
        self.assertEqual(self.d.ordered_images(), self.imgs)
        self.assertEqual(self.d.captions(), ["cap0", "cap1", "cap2"])

    def test_combined_status_and_hashtags(self):
        out = PlatformOutput.objects.create(day_post=self.d, target=self.t, hashtags=["travel", "#beach"])
        self.assertEqual(out.status, PlatformOutput.PENDING)
        out.media_status = PlatformOutput.DONE
        self.assertEqual(out.status, PlatformOutput.RENDERING)
        out.text_status = PlatformOutput.DONE
        self.assertEqual(out.status, PlatformOutput.DONE)
        out.text_status = PlatformOutput.FAILED
        self.assertEqual(out.status, PlatformOutput.FAILED)
        self.assertEqual(out.hashtag_string(), "#travel #beach")
        self.assertFalse(out.is_video)
