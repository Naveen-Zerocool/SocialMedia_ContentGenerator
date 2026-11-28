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
