"""Times are shown in the viewer's browser (or chosen) time zone."""

import datetime
import zoneinfo

from django.contrib.auth import get_user_model
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.utils import timezone

from studio import timezones
from studio.models import Campaign


class HelperTests(SimpleTestCase):
    def test_validation(self):
        self.assertTrue(timezones.is_valid("Asia/Kolkata"))
        self.assertTrue(timezones.is_valid("UTC"))
        for bad in (None, "", "Mars/Olympus", "../../etc/passwd", "x" * 100):
            self.assertFalse(timezones.is_valid(bad), bad)
        self.assertIn("America/New_York", timezones.all_timezones())

    def test_middleware_activates_cookie_zone_and_resets(self):
        seen = {}

        def view(request):
            seen["tz"] = timezone.get_current_timezone_name()
            return None

        mw = timezones.UserTimezoneMiddleware(view)
        request = RequestFactory().get("/")
        request.COOKIES[timezones.COOKIE] = "Asia/Kolkata"
        mw(request)
        self.assertEqual(seen["tz"], "Asia/Kolkata")
        self.assertEqual(timezone.get_current_timezone_name(), "UTC")  # reset after the request

        bad = RequestFactory().get("/")
        bad.COOKIES[timezones.COOKIE] = "Mars/Olympus"
        mw(bad)
        self.assertEqual(seen["tz"], "UTC")  # invalid cookie ignored -> settings.TIME_ZONE


class TimezoneViewTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_superuser("a", "a@example.com", "pw-12345-long")
        self.client.force_login(user)
        self.campaign = Campaign.objects.create(name="C", topic="t", start_date=datetime.date(2026, 12, 1))
        Campaign.objects.filter(pk=self.campaign.pk).update(
            generation_started_at=datetime.datetime(2026, 12, 5, 6, 0, tzinfo=datetime.timezone.utc),
            generation_finished_at=datetime.datetime(2026, 12, 5, 6, 7, 12, tzinfo=datetime.timezone.utc),
        )

    def test_times_follow_the_cookie_zone(self):
        url = f"/campaigns/{self.campaign.pk}/"
        self.assertContains(self.client.get(url), "06:00:00")  # no cookie yet: UTC fallback
        self.client.cookies[timezones.COOKIE] = "Asia/Kolkata"
        resp = self.client.get(url)
        self.assertContains(resp, "11:30:00")  # 06:00 UTC = 11:30 IST
        self.assertContains(resp, "IST")
        self.assertContains(resp, "7m 12s")
        self.assertContains(resp, 'class="tz-link"')
        self.assertContains(resp, ">Asia/Kolkata<")

    def test_pages_load_the_detection_script(self):
        for url in ("/", "/admin/", "/accounts/login/"):
            self.assertContains(self.client.get(url), "studio/timezone.js")

    def test_picker_page_and_manual_choice(self):
        resp = self.client.get("/settings/timezone/?next=/campaigns/1/")
        self.assertContains(resp, "Use my browser")
        self.assertContains(resp, '<option value="Europe/London"')
        resp = self.client.post("/settings/timezone/", {"mode": "manual", "tz": "Europe/London", "next": "/admin/"})
        self.assertRedirects(resp, "/admin/", fetch_redirect_response=False)
        self.assertEqual(resp.cookies[timezones.COOKIE].value, "Europe/London")
        self.assertEqual(resp.cookies[timezones.MODE_COOKIE].value, "manual")

    def test_auto_mode_uses_the_browser_zone(self):
        resp = self.client.post("/settings/timezone/", {"mode": "auto", "browser_tz": "America/New_York", "tz": "UTC"})
        self.assertEqual(resp.cookies[timezones.COOKIE].value, "America/New_York")
        self.assertEqual(resp.cookies[timezones.MODE_COOKIE].value, "auto")

    def test_rejects_bad_zone_and_open_redirect(self):
        resp = self.client.post("/settings/timezone/", {"mode": "manual", "tz": "Mars/Olympus"})
        self.assertNotIn(timezones.COOKIE, resp.cookies)
        resp = self.client.post("/settings/timezone/", {"mode": "manual", "tz": "UTC", "next": "https://evil.example/"})
        self.assertRedirects(resp, "/", fetch_redirect_response=False)
