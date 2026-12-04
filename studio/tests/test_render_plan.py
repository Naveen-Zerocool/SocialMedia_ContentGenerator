"""Rendering follows the viral plan: order, pacing, hook, CTA and thumbnail."""

import datetime

from django.test import TestCase, override_settings
from PIL import Image, ImageChops

from studio import tasks
from studio.models import Campaign, CampaignTarget, ImageAsset, PlatformOutput
from studio.services import image_ops, platforms
from studio.services.planner import build_day_posts
from studio.services.probe import ffprobe_json

from .utils import TempMediaMixin, image_upload

COLORS = [(220, 40, 40), (40, 200, 40), (40, 40, 220)]


@override_settings(ANTHROPIC_API_KEY="")
class RenderWithPlanTests(TempMediaMixin, TestCase):
    def setUp(self):
        for i, c in enumerate(COLORS):
            ImageAsset.objects.create(image=image_upload(f"{i}.jpg", 1080, 1920, c))
        self.campaign = Campaign.objects.create(
            name="YT", topic="t", start_date=datetime.date(2026, 12, 1), days=1, images_per_post=3,
            music_mode=Campaign.MUSIC_NONE, seconds_per_image=None,
        )
        self.short = CampaignTarget.objects.create(campaign=self.campaign, platform="youtube", format="short_video")
        self.long = CampaignTarget.objects.create(campaign=self.campaign, platform="youtube", format="long_video")
        self.carousel = CampaignTarget.objects.create(campaign=self.campaign, platform="instagram", format="carousel")
        build_day_posts(self.campaign)
        self.day = self.campaign.day_posts.get()

    def out(self, target):
        return PlatformOutput.objects.select_related("day_post__campaign", "target").get(day_post=self.day, target=target)

    def links(self, target):
        """The image set this target's output uses (vertical and 16:9 formats have their own)."""
        return self.out(target).image_links()

    def test_short_uses_plan_pacing_order_and_hook(self):
        o = self.out(self.short)
        o.plan = {"image_order": [2, 0, 1], "seconds_per_image": 2.0, "hook_text": "Wait for it", "cta_text": "Subscribe"}
        o.save()
        tasks.render_output(o.pk)
        o.refresh_from_db()
        self.assertEqual(o.media_status, PlatformOutput.DONE, o.media_error)
        self.assertAlmostEqual(o.duration, 3 * 2.0 + 0.8, places=2)
        info = ffprobe_json(o.files.get().file.path)
        self.assertAlmostEqual(float(info["format"]["duration"]), 6.8, delta=0.15)
        # The thumbnail comes from the first clip, which must be the plan's first image (index 2).
        with Image.open(o.thumbnail.path) as thumb:
            r, g, b = thumb.convert("RGB").resize((1, 1)).getpixel((0, 0))
        expected = self.links(self.short)[2].image
        with Image.open(expected.image.path) as src:
            er, eg, eb = src.convert("RGB").resize((1, 1)).getpixel((0, 0))
        self.assertLess(abs(r - er) + abs(g - eg) + abs(b - eb), 120)

    def test_long_video_gets_text_thumbnail(self):
        o = self.out(self.long)
        o.plan = {"image_order": [0, 1, 2], "seconds_per_image": 3.0, "thumbnail_text": "HIDDEN GEM"}
        o.save()
        tasks.render_output(o.pk)
        o.refresh_from_db()
        self.assertEqual(o.media_status, PlatformOutput.DONE, o.media_error)
        with Image.open(o.thumbnail.path) as thumb:
            self.assertEqual(thumb.size, (1280, 720))
            plain = image_ops.make_thumbnail(self.links(self.long)[0].image.image.path, (1280, 720))
            self.assertIsNotNone(ImageChops.difference(thumb.convert("RGB"), plain).getbbox())

    def test_auto_pacing_without_plan_uses_format_default(self):
        o = self.out(self.short)
        tasks.render_output(o.pk)
        o.refresh_from_db()
        self.assertAlmostEqual(o.duration, 3 * platforms.pacing_for("short_video")["default"] + 0.8, places=2)

    def test_overlays_can_be_turned_off(self):
        o = self.out(self.carousel)
        o.plan = {"image_order": [0, 1, 2], "hook_text": "Swipe", "cta_text": "Save this"}
        o.save()
        tasks.render_output(o.pk)
        with_text = [Image.open(f.file.path).convert("RGB") for f in self.out(self.carousel).ordered_files()]
        self.campaign.viral_overlays = False
        self.campaign.save()
        tasks.render_output(o.pk)
        plain = [Image.open(f.file.path).convert("RGB") for f in self.out(self.carousel).ordered_files()]
        self.assertIsNotNone(ImageChops.difference(with_text[0], plain[0]).getbbox())  # hook on first
        self.assertIsNone(ImageChops.difference(with_text[1], plain[1]).getbbox())  # middle untouched
        self.assertIsNotNone(ImageChops.difference(with_text[2], plain[2]).getbbox())  # CTA on last
