import datetime

from django.contrib.auth import get_user_model
from django.test import TestCase

from studio.models import Campaign

from .utils import TempMediaMixin


class CampaignAdminTests(TempMediaMixin, TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser("admin", "a@example.com", "pw-12345-long")
        self.client.force_login(self.user)

    def _post(self, targets, pk=None):
        data = {
            "name": "Kerala", "topic": "Backwaters", "target_audience": "", "tone": "calm",
            "language": "hi", "days": "7", "start_date": "2026-12-01", "images_per_post": "5",
            "seconds_per_image": "", "music_mode": "generated", "caption_mode": "none", "image_fit": "match",
            "target_choices": targets,
        }
        url = f"/admin/studio/campaign/{pk}/change/" if pk else "/admin/studio/campaign/add/"
        return self.client.post(url, data)

    def test_create_campaign_with_targets(self):
        resp = self._post(["youtube:short_video", "instagram:carousel"])
        self.assertEqual(resp.status_code, 302, getattr(resp, "context", None) and resp.context["adminform"].form.errors)
        c = Campaign.objects.get()
        self.assertEqual(c.days, 7)
        self.assertIsNone(c.seconds_per_image)  # empty = Auto pacing
        self.assertEqual({(t.platform, t.format) for t in c.targets.all()},
                         {("youtube", "short_video"), ("instagram", "carousel")})
        # Edit: drop one target, add another.
        self._post(["instagram:carousel", "x:long_video"], pk=c.pk)
        self.assertEqual({(t.platform, t.format) for t in c.targets.all()},
                         {("instagram", "carousel"), ("x", "long_video")})

    def test_targets_required(self):
        resp = self._post([])
        self.assertEqual(resp.status_code, 200)
        self.assertFalse(Campaign.objects.exists())

    def test_save_and_generate_queues_task(self):
        from unittest import mock

        with mock.patch("studio.tasks.generate_campaign.delay") as delay, self.captureOnCommitCallbacks(execute=True):
            data = {
                "name": "Kerala", "topic": "Backwaters", "tone": "calm", "language": "en", "days": "10",
                "start_date": "2026-12-01", "images_per_post": "5", "seconds_per_image": "4",
                "music_mode": "none", "caption_mode": "none", "image_fit": "any", "target_choices": ["x:long_video"],
                "_save_and_generate": "1",
            }
            resp = self.client.post("/admin/studio/campaign/add/", data)
        c = Campaign.objects.get()
        self.assertRedirects(resp, f"/campaigns/{c.pk}/", fetch_redirect_response=False)
        delay.assert_called_once_with(c.pk)
        self.assertEqual(c.status, Campaign.QUEUED)

    def test_actions_refuse_when_busy_or_unplanned(self):
        from unittest import mock

        self._post(["x:long_video"])
        c = Campaign.objects.get()
        with mock.patch("studio.tasks.render_campaign.delay") as delay:
            resp = self.client.post("/admin/studio/campaign/", {"action": "render_existing_plan", "_selected_action": [c.pk]}, follow=True)
        self.assertContains(resp, "has not been planned yet")
        delay.assert_not_called()
        Campaign.objects.filter(pk=c.pk).update(status=Campaign.RENDERING)
        with mock.patch("studio.tasks.generate_campaign.delay") as delay:
            resp = self.client.post("/admin/studio/campaign/", {"action": "generate_content", "_selected_action": [c.pk]}, follow=True)
        self.assertContains(resp, "already being processed")
        delay.assert_not_called()

    def test_admin_pages_load(self):
        for url in ["/admin/", "/admin/studio/imageasset/", "/admin/studio/musictrack/",
                    "/admin/studio/campaign/", "/admin/studio/campaign/add/",
                    "/admin/studio/daypost/", "/admin/studio/platformoutput/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
