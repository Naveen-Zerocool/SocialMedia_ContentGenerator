import datetime
import os
from unittest import mock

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

    def test_text_for_many_days_runs_as_one_task_from_a_worker(self):
        """Regression: chaining text tasks failed with 'Never call result.get() within a task'."""
        self.campaign.days = 4
        self.campaign.music_mode = Campaign.MUSIC_NONE
        self.campaign.save()
        self.campaign.targets.filter(platform="youtube").delete()
        # Simulate a worker process, where waiting on another task's result is forbidden.
        with mock.patch("celery.result.task_join_will_block", return_value=True), \
                self.captureOnCommitCallbacks(execute=True):
            tasks.generate_campaign.delay(self.campaign.pk)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.status, Campaign.DONE, self.campaign.status_message)
        self.assertEqual(PlatformOutput.objects.filter(text_status=PlatformOutput.DONE).count(), 4)

    def test_text_retry_resumes_from_failed_output(self):
        from studio.services.ai import claude

        self.campaign.music_mode = Campaign.MUSIC_NONE
        self.campaign.save()
        from studio.services.planner import build_day_posts

        build_day_posts(self.campaign)
        ids = list(PlatformOutput.objects.filter(target__platform="instagram").order_by("day_post__day_number").values_list("pk", flat=True))
        calls = []

        def fake_write(output_id, allow_retry):
            calls.append(output_id)
            if len(calls) == 2:
                raise claude.ClaudeRetryable("rate limited")

        with mock.patch.object(tasks, "_write_text", side_effect=fake_write), \
                mock.patch.object(tasks.generate_texts, "retry", side_effect=RuntimeError("retry")) as retry:
            with self.assertRaises(RuntimeError):
                tasks.generate_texts(ids)
        self.assertEqual(calls, ids[:2])
        self.assertEqual(retry.call_args.kwargs["args"], [ids[1:]])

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


@override_settings(ANTHROPIC_API_KEY="")
class StatusAndCleanupTests(TempMediaMixin, TestCase):
    def setUp(self):
        for i in range(3):
            ImageAsset.objects.create(image=image_upload(f"{i}.jpg"))
        self.campaign = Campaign.objects.create(
            name="C", topic="t", start_date=datetime.date(2026, 12, 1), days=10, images_per_post=3,
            music_mode=Campaign.MUSIC_NONE,
        )
        self.campaign.days = 1
        self.campaign.save()
        CampaignTarget.objects.create(campaign=self.campaign, platform="instagram", format="image_post")
        with self.captureOnCommitCallbacks(execute=True):
            tasks.generate_campaign(self.campaign.pk)
        self.output = PlatformOutput.objects.get()

    def test_progress(self):
        p = self.campaign.progress()
        self.assertEqual((p["outputs"], p["done"], p["failed"], p["percent"]), (1, 2, 0, 100))

    def test_rerender_replaces_files(self):
        old = self.output.files.get()
        old_path = old.file.path
        with self.captureOnCommitCallbacks(execute=True):
            tasks.queue_output(self.output, media=True, text=False)
        self.output.refresh_from_db()
        self.assertEqual(self.output.media_status, PlatformOutput.DONE)
        self.assertEqual(self.output.files.count(), 1)
        new_path = self.output.files.get().file.path
        self.assertTrue(os.path.exists(new_path))
        self.assertFalse(OutputFile.objects.filter(pk=old.pk).exists())
        if new_path != old_path:
            self.assertFalse(os.path.exists(old_path))

    def test_failed_render_recorded_then_retry_failed(self):
        with mock.patch.object(tasks, "_render", side_effect=RuntimeError("disk full")):
            tasks.render_output(self.output.pk)
        self.output.refresh_from_db()
        self.assertEqual(self.output.media_status, PlatformOutput.FAILED)
        self.assertIn("disk full", self.output.media_error)
        self.campaign.refresh_from_db()
        self.assertIn("failed", self.campaign.status_message)
        with self.captureOnCommitCallbacks(execute=True):
            tasks.render_campaign(self.campaign.pk, only_failed=True)
        self.output.refresh_from_db()
        self.assertEqual(self.output.media_status, PlatformOutput.DONE)

    def test_deleting_campaign_removes_files(self):
        paths = [f.file.path for f in OutputFile.objects.all()] + [self.output.thumbnail.path]
        self.assertTrue(all(os.path.exists(p) for p in paths))
        self.campaign.delete()
        self.assertFalse(any(os.path.exists(p) for p in paths))

    def test_manual_caption_mode_stops_before_rendering(self):
        self.campaign.caption_mode = Campaign.CAPTION_MANUAL
        self.campaign.save()
        with self.captureOnCommitCallbacks(execute=True):
            tasks.generate_campaign(self.campaign.pk)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.status, Campaign.DRAFT)
        self.assertIn("captions", self.campaign.status_message)
        self.assertEqual(PlatformOutput.objects.get().media_status, PlatformOutput.PENDING)
