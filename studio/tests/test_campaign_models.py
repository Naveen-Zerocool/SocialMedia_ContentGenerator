import datetime

from django.core.exceptions import ValidationError
from django.test import TestCase

from studio.models import Campaign, CampaignTarget, ImageAsset

from .utils import TempMediaMixin, image_upload


def make_campaign(**kw):
    defaults = dict(name="Test", topic="Beach sunsets", start_date=datetime.date(2026, 12, 1))
    defaults.update(kw)
    return Campaign.objects.create(**defaults)


class CampaignModelTests(TempMediaMixin, TestCase):
    def test_image_pool_defaults_to_all_active(self):
        a = ImageAsset.objects.create(image=image_upload("a.jpg"))
        b = ImageAsset.objects.create(image=image_upload("b.jpg"))
        ImageAsset.objects.create(image=image_upload("c.jpg"), is_active=False)
        c = make_campaign()
        self.assertEqual(set(c.image_pool()), {a, b})
        c.images.add(a)
        self.assertEqual(list(c.image_pool()), [a])

    def test_target_validation(self):
        c = make_campaign()
        ok = CampaignTarget(campaign=c, platform="youtube", format="short_video")
        ok.full_clean()
        self.assertEqual(ok.spec.width, 1080)
        bad = CampaignTarget(campaign=c, platform="threads", format="long_video")
        with self.assertRaises(ValidationError):
            bad.full_clean()

    def test_seconds_per_image_bounds(self):
        c = Campaign(name="x", topic="y", start_date=datetime.date.today(), seconds_per_image=1)
        with self.assertRaises(ValidationError):
            c.full_clean()
