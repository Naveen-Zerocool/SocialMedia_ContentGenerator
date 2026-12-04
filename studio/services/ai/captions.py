"""AI captions to draw on the images of a day (vision), plus a theme for the day."""

from __future__ import annotations

from pydantic import BaseModel, Field

from studio.languages import language_name

from . import claude
from .metadata import _image_block

MAX_CAPTION_WORDS = 8
MAX_CAPTION_CHARS = 70


class ImageCaption(BaseModel):
    index: int = Field(description="1-based position of the image")
    caption: str = Field(description="Short on-image text")


class DayCaptions(BaseModel):
    theme: str = Field(description="One short line describing today's angle / story")
    captions: list[ImageCaption]


SYSTEM = (
    "You write short, punchy text overlays for social media images and videos. "
    "Each overlay is read in about two seconds, so it must be short. Describe or react to what is "
    "really in the image; never invent facts. No hashtags, no emoji-only lines, no quotation marks. "
    "Captions for one post should read as a small story from first image to last."
)


def generate_for_day(day_post, previous_themes: list[str], group: str | None = None) -> tuple[str, list[str]]:
    """Return (theme, captions in image order) for a DayPost."""
    campaign = day_post.campaign
    images = day_post.ordered_images(group)
    text = "\n".join(
        [
            f"Write one on-image caption for each of the {len(images)} images below, in "
            f"{language_name(campaign.language)}.",
            f"Each caption: at most {MAX_CAPTION_WORDS} words and {MAX_CAPTION_CHARS} characters.",
            f"Topic: {campaign.topic}",
            f"Audience: {campaign.target_audience or 'general'}; tone: {campaign.tone}.",
            f"Day {day_post.day_number} of {campaign.days}.",
            "Also give a one-line theme for today that is different from earlier days."
            + (f" Earlier themes: {' | '.join(previous_themes[-10:])}" if previous_themes else ""),
        ]
    )
    content: list = [{"type": "text", "text": text}]
    for i, img in enumerate(images, start=1):
        content.append({"type": "text", "text": f"Image {i}:"})
        content.append(_image_block(img.image.path))

    result = claude.parse(SYSTEM, content, DayCaptions, max_tokens=4000)
    by_index = {c.index: c.caption for c in result.captions}
    captions = [_shorten(by_index.get(i, "")) for i in range(1, len(images) + 1)]
    return result.theme.strip()[:255], captions


def _shorten(text: str) -> str:
    text = " ".join(text.replace('"', "").split())
    words = text.split()
    if len(words) > MAX_CAPTION_WORDS:
        text = " ".join(words[:MAX_CAPTION_WORDS])
    return text[:MAX_CAPTION_CHARS]
