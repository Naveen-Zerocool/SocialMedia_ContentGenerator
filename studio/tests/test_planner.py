import datetime
from math import comb

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import SimpleTestCase, TestCase

from studio.models import Campaign, CampaignTarget, ImageAsset, MusicTrack, PlatformOutput
from studio.services.planner import PlanningError, build_day_posts, plan_image_sets, plan_music

from .utils import TempMediaMixin, image_upload, make_tone_bytes


class PlanImageSetsTests(SimpleTestCase):
    def test_correct_day_count_and_set_size(self):
        for days in (10, 20, 30):
            plan = plan_image_sets(range(40), days, 5, seed=3)
            self.assertEqual(len(plan), days)
            for day in plan:
                self.assertEqual(len(day), 5)
                self.assertEqual(len(set(day)), 5, "no image twice in one day")

    def test_every_image_used_before_any_repeat(self):
        for n, k in [(12, 5), (23, 4), (9, 5), (150, 5)]:
            plan = plan_image_sets(range(n), 30, k, seed=7)
            flat = [i for day in plan for i in day]
            first_cycle = flat[: (n // k) * k]
            self.assertEqual(len(first_cycle), len(set(first_cycle)), f"repeat too early n={n} k={k}")
            if len(flat) >= n:
                self.assertEqual(set(flat), set(range(n)), "every image used")

    def test_no_duplicate_sets_when_combinations_allow(self):
        for n, k, days in [(12, 5, 30), (7, 4, 30), (8, 5, 30)]:
            plan = plan_image_sets(range(n), days, k, seed=11)
            expected = min(days, comb(n, k))
            self.assertEqual(len({frozenset(d) for d in plan}), expected, f"n={n} k={k}")

    def test_small_pool_uses_whole_pool(self):
        plan = plan_image_sets([1, 2, 3], 10, 5, seed=1)
        self.assertTrue(all(sorted(day) == [1, 2, 3] for day in plan))

    def test_deterministic_with_seed(self):
        self.assertEqual(plan_image_sets(range(20), 10, 5, seed=5), plan_image_sets(range(20), 10, 5, seed=5))

    def test_empty_pool_raises(self):
        with self.assertRaises(PlanningError):
            plan_image_sets([], 10, 5)


class PlanMusicTests(SimpleTestCase):
    def test_no_back_to_back_repeats(self):
        picks = plan_music([1, 2, 3], 30, seed=2)
        self.assertEqual(len(picks), 30)
        self.assertTrue(all(a != b for a, b in zip(picks, picks[1:])))

    def test_single_track_and_none(self):
        self.assertEqual(plan_music([9], 3), [9, 9, 9])
        self.assertEqual(plan_music([], 3), [None, None, None])


class BuildDayPostsTests(TempMediaMixin, TestCase):
    def setUp(self):
        for i in range(12):
            ImageAsset.objects.create(image=image_upload(f"{i}.jpg"))
        self.campaign = Campaign.objects.create(
            name="C", topic="t", start_date=datetime.date(2026, 12, 1), days=10, images_per_post=5,
            music_mode=Campaign.MUSIC_NONE,
        )
        CampaignTarget.objects.create(campaign=self.campaign, platform="youtube", format="short_video")
        CampaignTarget.objects.create(campaign=self.campaign, platform="x", format="long_video")

    def test_creates_days_images_and_outputs(self):
        days = build_day_posts(self.campaign)
        self.assertEqual(len(days), 10)
        self.assertEqual(days[0].date, datetime.date(2026, 12, 1))
        self.assertEqual(days[-1].date, datetime.date(2026, 12, 10))
        self.assertTrue(all(len(d.ordered_images()) == 5 for d in days))
        self.assertEqual(PlatformOutput.objects.count(), 20)

    def test_rebuild_replaces_previous_plan(self):
        build_day_posts(self.campaign)
        build_day_posts(self.campaign)
        self.assertEqual(self.campaign.day_posts.count(), 10)
        self.assertEqual(PlatformOutput.objects.count(), 20)

    def test_library_music_required_and_assigned(self):
        self.campaign.music_mode = Campaign.MUSIC_LIBRARY
        self.campaign.save()
        with self.assertRaises(PlanningError):
            build_day_posts(self.campaign)
        for name in ("a.mp3", "b.mp3"):
            MusicTrack.objects.create(file=SimpleUploadedFile(name, make_tone_bytes(1)))
        days = build_day_posts(self.campaign)
        self.assertTrue(all(d.music_id for d in days))

    def test_requires_targets(self):
        self.campaign.targets.all().delete()
        with self.assertRaises(PlanningError):
            build_day_posts(self.campaign)
