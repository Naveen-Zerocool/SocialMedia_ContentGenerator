import datetime

from django.test import TestCase, override_settings

from studio import tasks
from studio.models import Campaign, CampaignTarget, ImageAsset, MusicTrack, OutputFile, PlatformOutput
from studio.services.probe import ffprobe_json

from .utils import TempMediaMixin, image_upload


@override_settings(ANTHROPIC_API_KEY="")
class PipelineTests(TempMediaMixin, TestCase):
    """Runs the whole pipeline with tasks executed inline (eager mode in tests)."""

    def setUp(self):
        for i in range(5):
            ImageAsset.objects.create(image=image_upload(f"{i}.jpg", 1200, 800, (40 * i, 90, 160)))
        self.campaign = Campaign.objects.create(
            name="Demo", topic="Calm abstract colours", start_date=datetime.date(2026, 12, 1),
            days=10, images_per_post=3, seconds_per_image=2, music_mode=Campaign.MUSIC_GENERATED,
        )
        self.campaign.days = 2  # keep the test fast; the field choices are enforced by forms only
        self.campaign.save()
        CampaignTarget.objects.create(campaign=self.campaign, platform="youtube", format="short_video")
        CampaignTarget.objects.create(campaign=self.campaign, platform="instagram", format="carousel")

    def test_full_pipeline_without_api_key(self):
        with self.captureOnCommitCallbacks(execute=True):
            tasks.generate_campaign(self.campaign.pk)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.status, Campaign.DONE, self.campaign.status_message)
        self.assertIn("placeholder", self.campaign.status_message)
        outputs = PlatformOutput.objects.filter(day_post__campaign=self.campaign)
        self.assertEqual(outputs.count(), 4)
        for o in outputs:
            self.assertEqual(o.media_status, PlatformOutput.DONE, o.media_error)
            self.assertEqual(o.text_status, PlatformOutput.DONE)
            self.assertTrue(o.text_is_placeholder)
            self.assertTrue(o.thumbnail)
        short = outputs.get(day_post__day_number=1, target__platform="youtube")
        vid = short.files.get()
        self.assertEqual(vid.kind, OutputFile.VIDEO)
        info = ffprobe_json(vid.file.path)
        self.assertEqual(info["streams"][0]["width"], 1080)
        self.assertEqual(info["streams"][0]["height"], 1920)
        carousel = outputs.get(day_post__day_number=1, target__platform="instagram")
        self.assertEqual(carousel.files.count(), 3)
        self.assertEqual(MusicTrack.objects.filter(source=MusicTrack.GENERATED).count(), 2)
