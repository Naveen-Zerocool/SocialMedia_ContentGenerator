"""End-to-end YouTube pipeline with a mocked Claude: viral plan -> render -> text."""

import datetime
from types import SimpleNamespace
from unittest import mock

from django.test import TestCase, override_settings

from studio import tasks
from studio.models import Campaign, CampaignTarget, ImageAsset, PlatformOutput
from studio.services.ai import claude, metadata, viral
from studio.services.probe import ffprobe_json

from .test_ai import response
from .utils import TempMediaMixin, image_upload


class SchemaAwareFakeClient:
    """Answers each request with an object of the requested schema."""

    def __init__(self):
        self.calls = []
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        schema = kwargs["output_format"]
        n = sum(1 for c in self.calls if c["output_format"] is schema)
        if schema is viral.ViralPlan:
            text = kwargs["messages"][0]["content"][0]["text"]
            is_long = "16:9" in text
            return response(viral.ViralPlan(
                hook_text=f"Hook number {n}", cta_text="Subscribe for more", image_order=[3, 2, 1],
                seconds_per_image=6.0 if is_long else 2.0,
                thumbnail_text="HIDDEN GEM" if is_long else "", title_angle="calm escape",
                posting_time="Sat 10 am", tips=["Pin a question", "Reply to comments"],
            ))
        if schema is metadata.YouTubeMeta:
            return response(metadata.YouTubeMeta(
                title=f"Calm colours to reset your mind #{n}", description="Breathe and relax.",
                tags=["calm", "relaxing"], hashtags=["Shorts", "calm", "relax"], category="People & Blogs",
            ))
        raise AssertionError(f"unexpected schema {schema}")


@override_settings(ANTHROPIC_API_KEY="test-key")
class YouTubePipelineTests(TempMediaMixin, TestCase):
    def setUp(self):
        claude.get_client.cache_clear()
        for i in range(6):
            ImageAsset.objects.create(image=image_upload(f"{i}.jpg", 1200, 800, (40 * i, 90, 160)))
        self.campaign = Campaign.objects.create(
            name="YouTube test", topic="Calm abstract colour art", start_date=datetime.date(2026, 12, 1),
            days=2, images_per_post=3, seconds_per_image=None, music_mode=Campaign.MUSIC_GENERATED,
        )
        CampaignTarget.objects.create(campaign=self.campaign, platform="youtube", format="short_video")
        CampaignTarget.objects.create(campaign=self.campaign, platform="youtube", format="long_video")
        self.fake = SchemaAwareFakeClient()
        patcher = mock.patch.object(claude, "get_client", return_value=self.fake)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_plan_render_and_text(self):
        with self.captureOnCommitCallbacks(execute=True):
            tasks.generate_campaign(self.campaign.pk)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.status, Campaign.DONE, self.campaign.status_message)

        for o in PlatformOutput.objects.select_related("target", "day_post"):
            self.assertEqual(o.media_status, PlatformOutput.DONE, o.media_error)
            self.assertEqual(o.plan["source"], "ai")
            self.assertFalse(o.text_is_placeholder, o.text_error)
            self.assertTrue(o.title.startswith("Calm colours"))
            is_long = o.target.format == "long_video"
            pace = 6.0 if is_long else 2.0
            self.assertEqual(o.plan["seconds_per_image"], pace)
            info = ffprobe_json(o.files.get().file.path)
            self.assertAlmostEqual(float(info["format"]["duration"]), 3 * pace + 0.8, delta=0.15)
            v = info["streams"][0]
            self.assertEqual((v["width"], v["height"]), (1920, 1080) if is_long else (1080, 1920))
            if is_long:
                self.assertEqual(o.plan["thumbnail_text"], "HIDDEN GEM")

        # Day 2 plans were told which hooks day 1 already used.
        plan_calls = [c for c in self.fake.calls if c["output_format"] is viral.ViralPlan]
        self.assertEqual(len(plan_calls), 4)
        day2_texts = [c["messages"][0]["content"][0]["text"] for c in plan_calls if "Day 2 of 2" in c["messages"][0]["content"][0]["text"]]
        self.assertTrue(all("Hooks already used" in t for t in day2_texts))
        # The text request carries the plan's strategy.
        meta_texts = [c["messages"][0]["content"][0]["text"] for c in self.fake.calls if c["output_format"] is metadata.YouTubeMeta]
        self.assertTrue(all("Viral strategy" in t and "calm escape" in t for t in meta_texts))
        self.assertTrue(any("HIDDEN GEM" in t for t in meta_texts))

    def test_ai_plan_off_uses_defaults(self):
        self.campaign.use_viral_plan = False
        self.campaign.save()
        with self.captureOnCommitCallbacks(execute=True):
            tasks.generate_campaign(self.campaign.pk)
        plans = [o.plan for o in PlatformOutput.objects.all()]
        self.assertTrue(all(p["source"] == "default" for p in plans))
        self.assertFalse(any(c["output_format"] is viral.ViralPlan for c in self.fake.calls))
