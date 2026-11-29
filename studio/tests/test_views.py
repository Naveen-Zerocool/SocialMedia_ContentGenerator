import datetime

from django.contrib.auth import get_user_model
from django.test import TestCase, override_settings

from studio import tasks
from studio.models import Campaign, CampaignTarget, ImageAsset

from .utils import TempMediaMixin, image_upload


@override_settings(ANTHROPIC_API_KEY="")
class ViewTestBase(TempMediaMixin, TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user("u", password="pw-12345-long", is_staff=True, is_superuser=True)
        self.client.force_login(user)
        for i in range(4):
            ImageAsset.objects.create(image=image_upload(f"{i}.jpg"))
        self.campaign = Campaign.objects.create(
            name="Kerala trip", topic="Backwaters", start_date=datetime.date(2026, 12, 1), days=10,
            images_per_post=3, seconds_per_image=2, music_mode=Campaign.MUSIC_NONE,
        )
        self.campaign.days = 2
        self.campaign.save()
        CampaignTarget.objects.create(campaign=self.campaign, platform="instagram", format="carousel")
        CampaignTarget.objects.create(campaign=self.campaign, platform="x", format="long_video")

    def generate(self):
        with self.captureOnCommitCallbacks(execute=True):
            tasks.generate_campaign(self.campaign.pk)
        self.campaign.refresh_from_db()


class HomeViewTests(ViewTestBase):
    def test_lists_campaigns_with_progress(self):
        self.generate()
        resp = self.client.get("/")
        self.assertContains(resp, "Kerala trip")
        self.assertContains(resp, "width:100%")
        self.assertContains(resp, "No Anthropic API key")

    def test_empty_state(self):
        Campaign.objects.all().delete()
        self.assertContains(self.client.get("/"), "Get started")


class CampaignDetailTests(ViewTestBase):
    def test_before_generation(self):
        resp = self.client.get(f"/campaigns/{self.campaign.pk}/")
        self.assertContains(resp, "Generate content")
        self.assertContains(resp, "No days yet")

    def test_day_grid_after_generation(self):
        self.generate()
        resp = self.client.get(f"/campaigns/{self.campaign.pk}/")
        self.assertContains(resp, "Regenerate all")
        self.assertContains(resp, f"/campaigns/{self.campaign.pk}/day/1/")
        self.assertContains(resp, f"/campaigns/{self.campaign.pk}/day/2/")
        self.assertContains(resp, "background-image")
        self.assertEqual(self.client.get(f"/campaigns/{self.campaign.pk}/day/1/").status_code, 200)
        self.assertEqual(self.client.get(f"/campaigns/{self.campaign.pk}/day/9/").status_code, 404)

    def test_day_page_shows_previews_text_and_downloads(self):
        self.generate()
        resp = self.client.get(f"/campaigns/{self.campaign.pk}/day/1/")
        self.assertContains(resp, "Instagram carousel")
        self.assertContains(resp, "X video")
        self.assertContains(resp, "<video", count=1)
        self.assertContains(resp, "Download video")
        self.assertContains(resp, "Image 3")
        self.assertContains(resp, "Copy full post")
        self.assertContains(resp, "placeholder text")
        self.assertContains(resp, 'data-hashtag-join=" "')  # X appends hashtags with a space
        self.assertContains(resp, "Day 2 →")
        self.assertNotContains(resp, "← Day")
        out = self.campaign.day_posts.get(day_number=1).outputs.get(target__platform="x")
        self.assertContains(resp, out.caption)
        video_url = out.files.get().file.url
        self.assertEqual(self.client.get(video_url).status_code, 200)

    def test_status_json(self):
        self.generate()
        data = self.client.get(f"/campaigns/{self.campaign.pk}/status/").json()
        self.assertEqual(data["status"], Campaign.DONE)
        self.assertFalse(data["busy"])
        self.assertEqual(data["progress"]["percent"], 100)
        self.assertEqual(set(data["outputs"].values()), {"done"})

    def test_output_actions(self):
        from unittest import mock

        self.generate()
        out = self.campaign.day_posts.get(day_number=1).outputs.get(target__platform="instagram")
        base = f"/outputs/{out.pk}/action"
        resp = self.client.post(f"{base}/save/", {"caption": "My own caption", "hashtags": "#kerala travel, india"})
        self.assertRedirects(resp, f"/campaigns/{self.campaign.pk}/day/1/#tab-{out.pk}", fetch_redirect_response=False)
        out.refresh_from_db()
        self.assertEqual(out.caption, "My own caption")
        self.assertEqual(out.hashtags, ["kerala", "travel", "india"])
        self.assertFalse(out.text_is_placeholder)

        self.client.post(f"{base}/toggle-posted/", {"post_url": "https://instagram.com/p/abc"})
        out.refresh_from_db()
        self.assertTrue(out.posted)
        self.assertEqual(out.post_url, "https://instagram.com/p/abc")
        self.client.post(f"{base}/toggle-posted/")
        out.refresh_from_db()
        self.assertFalse(out.posted)

        with mock.patch("studio.tasks.render_output.delay") as render, mock.patch("studio.tasks.generate_text.delay") as text:
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(f"{base}/rerender/")
            render.assert_called_once_with(out.pk)
            text.assert_not_called()
            with self.captureOnCommitCallbacks(execute=True):
                self.client.post(f"{base}/regenerate-text/")
            text.assert_called_once_with(out.pk)
        self.assertEqual(self.client.post(f"{base}/explode/").status_code, 404)

    def test_strategy_card_and_replan(self):
        from unittest import mock

        self.generate()
        out = self.campaign.day_posts.get(day_number=1).outputs.get(target__platform="x")
        resp = self.client.get(f"/campaigns/{self.campaign.pk}/day/1/")
        self.assertContains(resp, "Viral strategy")
        self.assertContains(resp, "No API key: using default pacing")
        self.assertContains(resp, "Best time to post")
        out.plan = {**out.plan, "source": "ai", "hook_text": "You won't believe the colours", "note": "",
                    "thumbnail_text": "WOW"}
        out.save()
        resp = self.client.get(f"/campaigns/{self.campaign.pk}/day/1/")
        self.assertContains(resp, "AI plan")
        self.assertContains(resp, "You won&#x27;t believe the colours")
        self.assertContains(resp, "Download thumbnail")
        with mock.patch("studio.tasks.replan_output.delay") as replan, self.captureOnCommitCallbacks(execute=True):
            self.client.post(f"/outputs/{out.pk}/action/replan/")
        replan.assert_called_once_with(out.pk)

    def test_campaign_actions(self):
        from unittest import mock

        with mock.patch("studio.tasks.generate_campaign.delay") as delay, self.captureOnCommitCallbacks(execute=True):
            resp = self.client.post(f"/campaigns/{self.campaign.pk}/action/generate/", follow=True)
        delay.assert_called_once_with(self.campaign.pk)
        self.assertContains(resp, "Started generating")
        resp = self.client.post(f"/campaigns/{self.campaign.pk}/action/generate/", follow=True)
        self.assertContains(resp, "already being processed")
        self.assertEqual(self.client.post(f"/campaigns/{self.campaign.pk}/action/nope/").status_code, 404)
        self.assertEqual(self.client.get(f"/campaigns/{self.campaign.pk}/action/generate/").status_code, 405)
