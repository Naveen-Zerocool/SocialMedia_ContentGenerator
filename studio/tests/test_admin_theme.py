"""The Django admin uses the app's theme, header and navigation."""

import datetime

from django.contrib.auth import get_user_model
from django.test import TestCase

from studio.models import Campaign, CampaignTarget, ImageAsset
from studio.services.planner import build_day_posts

from .utils import TempMediaMixin, image_upload


class AdminThemeTests(TempMediaMixin, TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_superuser("admin", "a@example.com", "pw-12345-long")
        self.client.force_login(self.user)

    def assertThemed(self, resp):
        self.assertEqual(resp.status_code, 200)
        html = resp.content.decode()
        self.assertIn("studio/tokens.css", html)
        self.assertIn("studio/admin.css", html)
        # Theme stylesheets load after Django's own (so they win), i.e. after responsive.css.
        self.assertGreater(html.index("studio/admin.css"), html.index("admin/css/responsive.css"))
        self.assertContains(resp, 'class="brand"')
        self.assertContains(resp, "Content Studio")

    def test_admin_pages_use_the_theme_and_app_nav(self):
        for url in ["/admin/", "/admin/studio/campaign/", "/admin/studio/campaign/add/",
                    "/admin/studio/imageasset/", "/admin/studio/imageasset/bulk-upload/",
                    "/admin/studio/musictrack/bulk-upload/"]:
            resp = self.client.get(url)
            self.assertThemed(resp)
            self.assertContains(resp, 'href="/"')  # Campaigns link back to the app
            self.assertContains(resp, "Sign out")
            self.assertNotContains(resp, "View site")
            self.assertNotContains(resp, 'id="nav-sidebar"')  # full-width pages like the app

    def test_login_page_is_themed(self):
        self.client.logout()
        resp = self.client.get("/admin/login/")
        self.assertThemed(resp)
        self.assertNotContains(resp, "Sign out")

    def test_campaign_form_extras(self):
        resp = self.client.get("/admin/studio/campaign/add/")
        self.assertContains(resp, "Save and generate content")
        self.assertContains(resp, 'class="page-intro"')
        self.assertContains(resp, 'id="id_target_choices"')
        self.assertNotContains(resp, "Status message")  # no empty Status section when adding

    def test_bulk_upload_has_drop_zone(self):
        resp = self.client.get("/admin/studio/imageasset/bulk-upload/")
        self.assertContains(resp, 'class="dropzone"')
        self.assertContains(resp, "Drop files here")

    def test_day_post_shows_image_previews_and_back_link(self):
        for i in range(3):
            ImageAsset.objects.create(image=image_upload(f"{i}.jpg"))
        c = Campaign.objects.create(name="C", topic="t", start_date=datetime.date(2026, 12, 1), days=1,
                                    images_per_post=3, music_mode=Campaign.MUSIC_NONE)
        CampaignTarget.objects.create(campaign=c, platform="x", format="long_video")
        day = build_day_posts(c)[0]
        resp = self.client.get(f"/admin/studio/daypost/{day.pk}/change/")
        self.assertThemed(resp)
        self.assertContains(resp, 'class="inline-preview"', count=3)
        self.assertContains(resp, f'href="/campaigns/{c.pk}/day/1/"')
        self.assertContains(resp, "Back to day 1")
