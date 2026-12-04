"""Image shapes: portrait images for vertical formats, landscape for 16:9, or every image everywhere."""

import datetime

from django.test import SimpleTestCase, TestCase

from studio.models import Campaign, CampaignTarget, DayPostImage, ImageAsset, PlatformOutput
from studio.services.planner import build_day_posts, pool_for_group

from .utils import TempMediaMixin, image_upload

P, L, S = "portrait", "landscape", "square"


class PoolForGroupTests(SimpleTestCase):
    images = [(1, P), (2, P), (3, L), (4, L), (5, L), (6, S), (7, S)]

    def test_match_picks_the_right_orientation(self):
        self.assertEqual(pool_for_group(self.images, "vertical", 2, 1)[0], [1, 2])
        self.assertEqual(pool_for_group(self.images, "horizontal", 3, 1)[0], [3, 4, 5])

    def test_squares_fill_in_then_everything(self):
        pool, notes = pool_for_group(self.images, "vertical", 4, 1)
        self.assertEqual(pool, [1, 2, 6, 7])
        self.assertIn("square images were added", notes[0])
        pool, notes = pool_for_group(self.images, "vertical", 5, 1)
        self.assertEqual(len(pool), 7)
        self.assertIn("blurred background", notes[0])

    def test_repeat_note_when_pool_is_smaller_than_needed(self):
        _, notes = pool_for_group(self.images, "horizontal", 3, 2)  # 3 landscape images, 6 slots
        self.assertTrue(any("repeat" in n for n in notes))
        _, notes = pool_for_group(self.images, "horizontal", 3, 1)
        self.assertEqual(notes, [])

    def test_all_group_uses_every_image(self):
        self.assertEqual(pool_for_group(self.images, "all", 5, 10), ([i for i, _ in self.images], []))


class BuildWithImageFitTests(TempMediaMixin, TestCase):
    def setUp(self):
        self.portrait = [ImageAsset.objects.create(image=image_upload(f"p{i}.jpg", 600, 1000)).pk for i in range(25)]
        self.landscape = [ImageAsset.objects.create(image=image_upload(f"l{i}.jpg", 1000, 600)).pk for i in range(25)]
        self.campaign = Campaign.objects.create(
            name="Shapes", topic="t", start_date=datetime.date(2026, 12, 1), days=5, images_per_post=5,
            music_mode=Campaign.MUSIC_NONE,  # image_fit defaults to "match"
        )
        self.short = CampaignTarget.objects.create(campaign=self.campaign, platform="youtube", format="short_video")
        self.long = CampaignTarget.objects.create(campaign=self.campaign, platform="youtube", format="long_video")
        self.carousel = CampaignTarget.objects.create(campaign=self.campaign, platform="instagram", format="carousel")

    def used(self, target):
        return [img.pk for o in PlatformOutput.objects.filter(target=target).order_by("day_post__day_number")
                for img in o.images()]

    def test_match_25_images_5_videos_5_each_no_duplicates(self):
        self.assertEqual(self.campaign.image_fit, Campaign.IMAGE_FIT_MATCH)
        notes = []
        build_day_posts(self.campaign, notes=notes)
        self.assertEqual(notes, [])
        short, long = self.used(self.short), self.used(self.long)
        # Shorts use only portrait images, each exactly once across the 5 videos.
        self.assertEqual(sorted(short), sorted(self.portrait))
        # 16:9 videos use only landscape images, each exactly once.
        self.assertEqual(sorted(long), sorted(self.landscape))
        # The 4:5 carousel is vertical too, so it shares the Shorts' portrait set.
        self.assertEqual(self.used(self.carousel), short)

    def test_every_image_mode_shares_one_set(self):
        self.campaign.image_fit = Campaign.IMAGE_FIT_ANY
        self.campaign.days = 10
        self.campaign.save()
        build_day_posts(self.campaign)
        self.assertEqual(set(DayPostImage.objects.values_list("group", flat=True)), {DayPostImage.ALL})
        short = self.used(self.short)
        self.assertEqual(short, self.used(self.long))
        self.assertEqual(sorted(short), sorted(self.portrait + self.landscape))  # 50 slots, 50 images, no repeats

    def test_not_enough_portraits_falls_back_with_a_note(self):
        ImageAsset.objects.filter(pk__in=self.portrait[2:]).update(is_active=False)
        notes = []
        build_day_posts(self.campaign, notes=notes)
        self.assertTrue(any("Only 2 portrait image(s)" in n for n in notes))
        self.assertEqual(len(self.used(self.short)), 25)

    def test_planning_notes_are_kept_and_shown(self):
        from django.contrib.auth import get_user_model
        from django.test import override_settings

        from studio import tasks

        ImageAsset.objects.filter(pk__in=self.portrait[2:]).update(is_active=False)
        self.campaign.targets.exclude(pk=self.short.pk).delete()
        self.campaign.days = 1
        self.campaign.images_per_post = 3
        self.campaign.save()
        with override_settings(ANTHROPIC_API_KEY=""), self.captureOnCommitCallbacks(execute=True):
            tasks.generate_campaign(self.campaign.pk)
        self.campaign.refresh_from_db()
        self.assertEqual(self.campaign.status, Campaign.DONE, self.campaign.status_message)
        self.assertIn("Only 2 portrait image(s)", self.campaign.plan_notes)  # survives the final "Ready" message
        self.client.force_login(get_user_model().objects.create_superuser("a", "a@example.com", "pw-12345-long"))
        self.assertContains(self.client.get(f"/campaigns/{self.campaign.pk}/"), "Planning notes")

    def test_changed_setting_falls_back_to_existing_set(self):
        """If image shapes change after planning, outputs still find images until regenerated."""
        self.campaign.image_fit = Campaign.IMAGE_FIT_ANY
        self.campaign.save()
        build_day_posts(self.campaign)
        self.campaign.image_fit = Campaign.IMAGE_FIT_MATCH
        self.campaign.save()
        out = PlatformOutput.objects.select_related("day_post__campaign", "target").filter(target=self.short).first()
        self.assertEqual(len(out.images()), 5)
