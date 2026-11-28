from io import StringIO

from django.core.management import call_command
from django.test import TestCase

from studio.models import Campaign, ImageAsset

from .utils import TempMediaMixin


class SeedDemoTests(TempMediaMixin, TestCase):
    def test_seed_demo_creates_images_and_campaign(self):
        call_command("seed_demo", "--images", "4", "--campaign", stdout=StringIO())
        self.assertEqual(ImageAsset.objects.count(), 4)
        c = Campaign.objects.get()
        self.assertEqual(c.targets.count(), 3)
        self.assertEqual(c.images.count(), 4)
