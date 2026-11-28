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
            "language": "hi", "days": "10", "start_date": "2026-12-01", "images_per_post": "5",
            "seconds_per_image": "4", "music_mode": "generated", "caption_mode": "none",
            "target_choices": targets,
        }
        url = f"/admin/studio/campaign/{pk}/change/" if pk else "/admin/studio/campaign/add/"
        return self.client.post(url, data)

    def test_create_campaign_with_targets(self):
        resp = self._post(["youtube:short_video", "instagram:carousel"])
        self.assertEqual(resp.status_code, 302, getattr(resp, "context", None) and resp.context["adminform"].form.errors)
        c = Campaign.objects.get()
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

    def test_admin_pages_load(self):
        for url in ["/admin/", "/admin/studio/imageasset/", "/admin/studio/musictrack/",
                    "/admin/studio/campaign/", "/admin/studio/campaign/add/",
                    "/admin/studio/daypost/", "/admin/studio/platformoutput/"]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
