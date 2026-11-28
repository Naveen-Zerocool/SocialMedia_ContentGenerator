import datetime

from django.test import TestCase

from studio.models import Campaign, CampaignTarget, DayPost, PlatformOutput
from studio.publishers.base import PUBLISHERS, ManualPublisher, Publisher, PublishResult, get_publisher


class PublisherTests(TestCase):
    def setUp(self):
        c = Campaign.objects.create(name="C", topic="t", start_date=datetime.date(2026, 12, 1))
        t = CampaignTarget.objects.create(campaign=c, platform="youtube", format="short_video")
        d = DayPost.objects.create(campaign=c, day_number=1, date=c.start_date)
        self.output = PlatformOutput.objects.create(day_post=d, target=t)

    def test_manual_is_default_for_every_platform(self):
        for platform in ["youtube", "instagram", "facebook", "x", "threads", "reddit"]:
            self.assertIsInstance(get_publisher(platform), ManualPublisher)

    def test_manual_publish_and_unpublish(self):
        p = get_publisher("youtube")
        result = p.publish(self.output, url=" https://youtu.be/x ")
        self.assertTrue(result.ok)
        self.output.refresh_from_db()
        self.assertTrue(self.output.posted)
        self.assertEqual(self.output.post_url, "https://youtu.be/x")
        self.assertIsNotNone(self.output.posted_at)
        p.unpublish(self.output)
        self.output.refresh_from_db()
        self.assertFalse(self.output.posted)

    def test_registry_allows_api_publishers(self):
        class FakeYouTube(Publisher):
            key = "youtube-api"
            automatic = True

            def publish(self, output, **options):
                return PublishResult(ok=True, url="https://youtu.be/new")

        PUBLISHERS["youtube"] = FakeYouTube
        self.addCleanup(PUBLISHERS.pop, "youtube")
        publisher = get_publisher("youtube")
        self.assertTrue(publisher.automatic)
        self.assertFalse(publisher.can_publish(self.output))  # media not rendered yet
