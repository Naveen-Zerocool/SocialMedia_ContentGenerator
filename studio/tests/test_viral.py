from studio.models import PlatformOutput
from studio.services import platforms
from studio.services.ai import viral

from .test_ai import AITestBase, response


def plan(**kw):
    data = dict(
        hook_text="Wait for the last one", cta_text="Subscribe for more", image_order=[3, 1, 2],
        seconds_per_image=2.0, thumbnail_text="HIDDEN PARADISE", title_angle="secret spot",
        posting_time="Fri 5 pm IST", tips=["Pin a question", "Reply fast", "", "Use a playlist", "extra"],
    )
    data.update(kw)
    return viral.ViralPlan(**data)


class ViralPlanTests(AITestBase):
    def setUp(self):
        super().setUp()
        self.campaign.seconds_per_image = None  # Auto pacing
        self.campaign.save()
        self.images = self.day.ordered_images()

    def test_youtube_short_plan_normalised(self):
        fake = self.use([response(plan(hook_text="This lake looks unreal at sunrise honestly wow"))])
        out = self.output("youtube")
        data = viral.generate(out, self.images, ["Old hook"])
        self.assertEqual(data["image_order"], [2, 0, 1])
        self.assertEqual(data["seconds_per_image"], 2.0)
        self.assertLessEqual(len(data["hook_text"].split()), viral.MAX_HOOK_WORDS)
        self.assertEqual(data["thumbnail_text"], "")  # Shorts don't use thumbnail text
        self.assertEqual(data["tips"], ["Pin a question", "Reply fast", "Use a playlist", "extra"])
        self.assertEqual(data["source"], "ai")
        text = fake.calls[0]["messages"][0]["content"][0]["text"]
        self.assertIn("YouTube Short", text)
        self.assertIn("between 1.5 and 4.0", text)
        self.assertIn("Old hook", text)
        self.assertIn("Hindi", text)
        self.assertIn("YouTube Short", fake.calls[0]["system"][0]["text"])

    def test_pacing_clamped_and_fixed_pacing_wins(self):
        self.use([response(plan(seconds_per_image=9)), response(plan(seconds_per_image=9))])
        self.assertEqual(viral.generate(self.output("youtube"), self.images, [])["seconds_per_image"], 4.0)
        self.campaign.seconds_per_image = 6
        self.campaign.save()
        out = PlatformOutput.objects.select_related("day_post__campaign").get(pk=self.output("youtube").pk)
        self.assertEqual(viral.generate(out, self.images, [])["seconds_per_image"], 6.0)

    def test_invalid_order_falls_back(self):
        self.use([response(plan(image_order=[1, 1, 9]))])
        self.assertEqual(viral.generate(self.output("x"), self.images, [])["image_order"], [0, 1, 2])

    def test_youtube_long_keeps_thumbnail_text(self):
        from studio.models import CampaignTarget

        target = CampaignTarget.objects.create(campaign=self.campaign, platform="youtube", format="long_video")
        out = PlatformOutput.objects.create(day_post=self.day, target=target)
        self.use([response(plan(seconds_per_image=20))])
        data = viral.generate(out, self.images, [])
        self.assertEqual(data["thumbnail_text"], "HIDDEN PARADISE")
        self.assertEqual(data["seconds_per_image"], 10.0)

    def test_image_post_has_no_pacing(self):
        self.use([response(plan())])
        data = viral.generate(self.output("instagram"), self.images, [])
        self.assertNotIn("seconds_per_image", data)

    def test_fallback_plan(self):
        data = viral.fallback_plan(self.output("youtube"), 3, "no key")
        self.assertEqual(data["image_order"], [0, 1, 2])
        self.assertEqual(data["seconds_per_image"], platforms.pacing_for("short_video")["default"])
        self.assertEqual(data["hook_text"], "")
        self.assertIn("2-4 pm", data["posting_time"])
        self.assertEqual(data["source"], "default")
