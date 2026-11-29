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
        for bad in (0.5, 61):
            c = Campaign(name="x", topic="y", start_date=datetime.date.today(), seconds_per_image=bad)
            with self.assertRaises(ValidationError):
                c.full_clean()
        for ok in (None, 1, 7.5, 60):
            Campaign(name="x", topic="y", start_date=datetime.date.today(), seconds_per_image=ok).full_clean()

    def test_any_number_of_days(self):
        for ok in (1, 7, 14, 23, 365):
            Campaign(name="x", topic="y", start_date=datetime.date.today(), days=ok).full_clean()
        for bad in (0, 366):
            with self.assertRaises(ValidationError):
                Campaign(name="x", topic="y", start_date=datetime.date.today(), days=bad).full_clean()

    def test_seconds_for_auto_and_fixed(self):
        auto = Campaign(name="x", topic="y", start_date=datetime.date.today())
        self.assertTrue(auto.auto_pacing)
        self.assertEqual(auto.seconds_for("short_video"), 2.5)
        self.assertEqual(auto.seconds_for("long_video"), 5.0)
        self.assertEqual(auto.seconds_for("short_video", suggested=3.2), 3.2)
        self.assertEqual(auto.seconds_for("short_video", suggested=12), 4.0)  # clamped to the Shorts range
        self.assertEqual(auto.seconds_for("long_video", suggested=0.5), 3.0)
        fixed = Campaign(name="x", topic="y", start_date=datetime.date.today(), seconds_per_image=6)
        self.assertEqual(fixed.seconds_for("short_video", suggested=2), 6.0)  # your value always wins
