"""Create sample images (and optionally a demo campaign) for trying the app."""

import datetime
import io
import random

from django.core.files.base import ContentFile
from django.core.management.base import BaseCommand
from PIL import Image, ImageDraw, ImageFilter

from studio.models import Campaign, CampaignTarget, ImageAsset

PALETTES = [
    ((255, 94, 77), (255, 195, 113)),
    ((58, 123, 213), (0, 210, 255)),
    ((17, 153, 142), (56, 239, 125)),
    ((142, 45, 226), (74, 0, 224)),
    ((252, 70, 107), (63, 94, 251)),
    ((247, 151, 30), (255, 210, 0)),
]


def _demo_image(seed: int, w: int, h: int) -> bytes:
    rng = random.Random(seed)
    top, bottom = rng.choice(PALETTES)
    img = Image.new("RGB", (w, h))
    draw = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(h - 1, 1)
        draw.line([(0, y), (w, y)], fill=tuple(int(a + (b - a) * t) for a, b in zip(top, bottom)))
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    for _ in range(rng.randint(4, 9)):
        r = rng.randint(min(w, h) // 12, min(w, h) // 3)
        x, y = rng.randint(0, w), rng.randint(0, h)
        od.ellipse([x - r, y - r, x + r, y + r], fill=(255, 255, 255, rng.randint(30, 90)))
    overlay = overlay.filter(ImageFilter.GaussianBlur(radius=min(w, h) // 60))
    img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=90)
    return buf.getvalue()


class Command(BaseCommand):
    help = "Create sample images (and optionally a demo campaign) so you can try the app."

    def add_arguments(self, parser):
        parser.add_argument("--images", type=int, default=12)
        parser.add_argument("--campaign", action="store_true", help="Also create a 10-day demo campaign.")

    def handle(self, *args, **opts):
        sizes = [(1600, 1067), (1080, 1440), (1200, 1200), (1920, 1080)]
        created = []
        for i in range(opts["images"]):
            w, h = sizes[i % len(sizes)]
            asset = ImageAsset(
                image=ContentFile(_demo_image(i, w, h), name=f"demo_{i + 1:02d}.jpg"),
                description=f"Abstract colourful demo image {i + 1}",
                uploaded_batch="demo",
            )
            asset.save()
            created.append(asset)
        self.stdout.write(self.style.SUCCESS(f"Created {len(created)} demo images."))

        if opts["campaign"]:
            campaign = Campaign.objects.create(
                name="Demo campaign",
                topic="Calming abstract colour art for relaxation and focus",
                target_audience="People looking for calm, aesthetic visuals",
                start_date=datetime.date.today(),
                days=10,
                images_per_post=4,
                music_mode=Campaign.MUSIC_GENERATED,
            )
            campaign.images.set(created)
            for platform, fmt in [("youtube", "short_video"), ("instagram", "carousel"), ("x", "long_video")]:
                CampaignTarget.objects.create(campaign=campaign, platform=platform, format=fmt)
            self.stdout.write(self.style.SUCCESS(f"Created campaign #{campaign.pk}: {campaign.name}"))
