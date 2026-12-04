"""Each campaign records when generation started, when it finished and how long it took."""

import datetime
from unittest import mock

from django.contrib.auth import get_user_model
from django.test import SimpleTestCase, TestCase, override_settings
from django.utils import timezone

from studio import tasks
from studio.models import Campaign, CampaignTarget, ImageAsset, PlatformOutput, format_duration

from .utils import TempMediaMixin, image_upload


class FormatDurationTests(SimpleTestCase):
    def test_formats(self):
        self.assertEqual(format_duration(45.4), "45s")
        self.assertEqual(format_duration(432), "7m 12s")
        self.assertEqual(format_duration(3780), "1h 03m")


@override_settings(ANTHROPIC_API_KEY="")
class GenerationTimingTests(TempMediaMixin, TestCase):
    def setUp(self):
        for i in range(3):
            ImageAsset.objects.create(image=image_upload(f"{i}.jpg"))
        self.campaign = Campaign.objects.create(
            name="Timing", topic="t", start_date=datetime.date(2026, 12, 1), days=1, images_per_post=3,
            music_mode=Campaign.MUSIC_NONE, image_fit=Campaign.IMAGE_FIT_ANY,
        )
        CampaignTarget.objects.create(campaign=self.campaign, platform="instagram", format="image_post")

    def run_generation(self):
        with self.captureOnCommitCallbacks(execute=True):
            tasks.generate_campaign(self.campaign.pk)
        self.campaign.refresh_from_db()

    def test_full_run_records_start_end_and_duration(self):
        before = timezone.now()
        self.run_generation()
        c = self.campaign
        self.assertEqual(c.status, Campaign.DONE)
        self.assertGreaterEqual(c.generation_started_at, before)
        self.assertGreaterEqual(c.generation_finished_at, c.generation_started_at)
        self.assertGreaterEqual(c.generation_seconds, 0)
        self.assertNotEqual(c.generation_time_display, "-")

    def test_retry_is_a_new_run_but_single_output_update_is_not(self):
        self.run_generation()
        first_start, first_end = self.campaign.generation_started_at, self.campaign.generation_finished_at
        # Re-rendering one output keeps the campaign's run times.
        out = PlatformOutput.objects.get()
        with self.captureOnCommitCallbacks(execute=True):
            tasks.queue_output(out, media=True, text=False)
        self.campaign.refresh_from_db()
        self.assertEqual((self.campaign.generation_started_at, self.campaign.generation_finished_at), (first_start, first_end))
        # Re-rendering the campaign starts a new run.
        with self.captureOnCommitCallbacks(execute=True):
            tasks.render_campaign(self.campaign.pk)
        self.campaign.refresh_from_db()
        self.assertGreater(self.campaign.generation_started_at, first_start)
        self.assertGreaterEqual(self.campaign.generation_finished_at, self.campaign.generation_started_at)

    def test_planning_failure_still_records_the_end(self):
        ImageAsset.objects.update(is_active=False)
        self.run_generation()
        self.assertEqual(self.campaign.status, Campaign.FAILED)
        self.assertIsNotNone(self.campaign.generation_finished_at)

    def test_running_campaign_shows_time_so_far(self):
        self.campaign.generation_started_at = timezone.now() - datetime.timedelta(seconds=75)
        self.campaign.status = Campaign.RENDERING
        self.campaign.save()
        self.assertGreaterEqual(self.campaign.generation_seconds, 75)
        self.assertTrue(self.campaign.generation_time_display.startswith("1m"))

    def test_shown_in_ui_status_json_and_admin(self):
        self.run_generation()
        user = get_user_model().objects.create_superuser("a", "a@example.com", "pw-12345-long")
        self.client.force_login(user)
        detail = self.client.get(f"/campaigns/{self.campaign.pk}/")
        self.assertContains(detail, "Time taken")
        self.assertContains(detail, 'id="run-duration"')
        self.assertContains(self.client.get("/"), "Generated in")
        data = self.client.get(f"/campaigns/{self.campaign.pk}/status/").json()
        self.assertIsNotNone(data["run"]["started"])
        self.assertIsNotNone(data["run"]["finished"])
        self.assertContains(self.client.get("/admin/studio/campaign/"), "Time taken")
