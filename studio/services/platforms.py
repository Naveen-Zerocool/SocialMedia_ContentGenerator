"""Platform and format specifications: the single source of truth.

Every render size, duration cap and text limit used by the renderer, the
metadata prompt and the metadata validator comes from this module.

Values were checked against current (late-2026) platform guidance. Where
sources disagree we pick the safe value that works everywhere (for example a
maximum of 5 Instagram hashtags, which is fine whether the cap is 5 or 30).
Limits change over time; update them here and every part of the app follows.
"""

from __future__ import annotations

from dataclasses import dataclass, field

# --- Identifiers ------------------------------------------------------------

YOUTUBE = "youtube"
INSTAGRAM = "instagram"
FACEBOOK = "facebook"
X = "x"
THREADS = "threads"
REDDIT = "reddit"

PLATFORM_CHOICES = [
    (YOUTUBE, "YouTube"),
    (INSTAGRAM, "Instagram"),
    (FACEBOOK, "Facebook"),
    (X, "X (Twitter)"),
    (THREADS, "Threads"),
    (REDDIT, "Reddit"),
]

LONG_VIDEO = "long_video"
SHORT_VIDEO = "short_video"
IMAGE_POST = "image_post"
CAROUSEL = "carousel"

FORMAT_CHOICES = [
    (LONG_VIDEO, "Landscape video (16:9)"),
    (SHORT_VIDEO, "Vertical short / reel (9:16)"),
    (IMAGE_POST, "Single image post"),
    (CAROUSEL, "Multi-image carousel / gallery"),
]

VIDEO_FORMATS = {LONG_VIDEO, SHORT_VIDEO}
IMAGE_FORMATS = {IMAGE_POST, CAROUSEL}

# Encoding settings shared by every video output.
VIDEO_CODEC = {
    "vcodec": "libx264",
    "profile": "high",
    "pix_fmt": "yuv420p",
    "fps": 30,
    "crf": 20,
    "preset": "medium",
    "acodec": "aac",
    "audio_bitrate": "192k",
    "audio_rate": 48000,
}
IMAGE_JPEG_QUALITY = 90


@dataclass(frozen=True)
class TextLimits:
    """Limits for the generated text fields of a platform."""

    title: int | None = None  # None = platform has no separate title
    title_ideal: int | None = None
    description: int | None = None  # main body / caption / post text
    description_ideal: int | None = None
    tags_total_chars: int | None = None  # YouTube-style keyword tags
    max_tags: int = 0
    max_hashtags: int = 0
    min_hashtags: int = 0
    hashtags_in_body: bool = True  # hashtags count toward the body limit


@dataclass(frozen=True)
class FormatSpec:
    platform: str
    format: str
    label: str
    width: int
    height: int
    max_seconds: int | None = None  # video only
    recommended_seconds: int | None = None
    max_images: int = 1  # image formats only
    thumbnail: tuple[int, int] | None = None
    # Fraction of the frame (top, bottom) covered by platform UI, so captions
    # are kept clear of it.
    safe_top: float = 0.06
    safe_bottom: float = 0.10

    @property
    def is_video(self) -> bool:
        return self.format in VIDEO_FORMATS

    @property
    def aspect(self) -> float:
        return self.width / self.height


@dataclass(frozen=True)
class PlatformSpec:
    key: str
    name: str
    text: TextLimits
    best_practices: list[str] = field(default_factory=list)
    metadata_fields: tuple[str, ...] = ()


_VERTICAL_SAFE = {"safe_top": 0.12, "safe_bottom": 0.25}

PLATFORMS: dict[str, PlatformSpec] = {
    YOUTUBE: PlatformSpec(
        key=YOUTUBE,
        name="YouTube",
        text=TextLimits(
            title=100,
            title_ideal=70,
            description=5000,
            description_ideal=1500,
            tags_total_chars=500,
            max_tags=15,
            max_hashtags=5,
            min_hashtags=3,
            hashtags_in_body=True,
        ),
        best_practices=[
            "Put the main keyword in the first 40-60 characters of the title; keep it under 70 characters so it is not cut off.",
            "The first 2 lines (about 150 characters) of the description show in search: summarise the video with the main keyword.",
            "Add 3-5 relevant hashtags at the end of the description; the first 3 appear above the title. More than 60 makes YouTube ignore them all; 3-5 is the sweet spot.",
            "Tags: mix broad and specific keyword phrases, total under 500 characters. Misspellings and synonyms are fine.",
            "For Shorts, include #Shorts in the description and keep the title punchy.",
            "Add a clear call to action (like, subscribe, comment a question).",
        ],
        metadata_fields=("title", "description", "tags", "hashtags"),
    ),
    INSTAGRAM: PlatformSpec(
        key=INSTAGRAM,
        name="Instagram",
        text=TextLimits(
            description=2200,
            description_ideal=300,
            max_hashtags=5,
            min_hashtags=3,
            hashtags_in_body=True,
        ),
        best_practices=[
            "Only the first ~125 characters show before 'more': open with a hook.",
            "Use 3-5 specific, relevant hashtags. Instagram favours fewer, targeted tags over long lists.",
            "Write keyword-rich captions; Instagram search indexes caption text.",
            "End with a question or call to action to drive comments and saves.",
            "Use line breaks and 1-3 emoji for readability, not walls of emoji.",
        ],
        metadata_fields=("caption", "hashtags"),
    ),
    FACEBOOK: PlatformSpec(
        key=FACEBOOK,
        name="Facebook",
        text=TextLimits(
            title=255,
            title_ideal=60,
            description=63206,
            description_ideal=250,
            max_hashtags=3,
            min_hashtags=1,
            hashtags_in_body=True,
        ),
        best_practices=[
            "Short posts (under ~80-250 characters) get the most engagement; the first line must work alone.",
            "Use 1-3 hashtags at most.",
            "Ask a question or invite a share to encourage interaction.",
            "Facebook treats new videos as Reels: lead with the hook in the first seconds and first line.",
        ],
        metadata_fields=("title", "caption", "hashtags"),
    ),
    X: PlatformSpec(
        key=X,
        name="X (Twitter)",
        text=TextLimits(
            description=280,
            description_ideal=200,
            max_hashtags=2,
            min_hashtags=1,
            hashtags_in_body=True,
        ),
        best_practices=[
            "Hard limit 280 characters for standard accounts, including hashtags; aim for ~200 so it reads cleanly.",
            "1-2 hashtags at most; more reduces engagement.",
            "Lead with a strong hook or a surprising statement; no filler.",
        ],
        metadata_fields=("caption", "hashtags"),
    ),
    THREADS: PlatformSpec(
        key=THREADS,
        name="Threads",
        text=TextLimits(
            description=500,
            description_ideal=300,
            max_hashtags=1,
            min_hashtags=1,
            hashtags_in_body=True,
        ),
        best_practices=[
            "500 character limit. Conversational, authentic tone works best.",
            "Threads supports one topic tag per post: choose the single most relevant topic.",
            "End with a question to start a conversation.",
        ],
        metadata_fields=("caption", "hashtags"),
    ),
    REDDIT: PlatformSpec(
        key=REDDIT,
        name="Reddit",
        text=TextLimits(
            title=300,
            title_ideal=120,
            description=40000,
            description_ideal=500,
            max_hashtags=0,
            hashtags_in_body=False,
        ),
        best_practices=[
            "No hashtags: Reddit does not use them and they look spammy.",
            "Write a descriptive, honest title; clickbait and self-promotion get removed or downvoted.",
            "Suggest 3-5 relevant subreddits; each has its own rules (flair, self-promotion limits) that the user must check before posting.",
            "The body text should add context or a story, not marketing copy.",
        ],
        metadata_fields=("title", "description", "subreddits"),
    ),
}

FORMATS: dict[tuple[str, str], FormatSpec] = {
    # YouTube
    (YOUTUBE, LONG_VIDEO): FormatSpec(
        YOUTUBE, LONG_VIDEO, "YouTube video (16:9)", 1920, 1080,
        max_seconds=12 * 3600, recommended_seconds=None, thumbnail=(1280, 720),
    ),
    (YOUTUBE, SHORT_VIDEO): FormatSpec(
        YOUTUBE, SHORT_VIDEO, "YouTube Short (9:16)", 1080, 1920,
        max_seconds=180, recommended_seconds=60, thumbnail=(1080, 1920), **_VERTICAL_SAFE,
    ),
    # Instagram
    (INSTAGRAM, SHORT_VIDEO): FormatSpec(
        INSTAGRAM, SHORT_VIDEO, "Instagram Reel (9:16)", 1080, 1920,
        max_seconds=180, recommended_seconds=60, thumbnail=(1080, 1920), **_VERTICAL_SAFE,
    ),
    (INSTAGRAM, IMAGE_POST): FormatSpec(
        INSTAGRAM, IMAGE_POST, "Instagram feed photo (4:5)", 1080, 1350, max_images=1,
    ),
    (INSTAGRAM, CAROUSEL): FormatSpec(
        INSTAGRAM, CAROUSEL, "Instagram carousel (4:5)", 1080, 1350, max_images=20,
    ),
    # Facebook
    (FACEBOOK, LONG_VIDEO): FormatSpec(
        FACEBOOK, LONG_VIDEO, "Facebook video (16:9)", 1920, 1080,
        max_seconds=4 * 3600, thumbnail=(1280, 720),
    ),
    (FACEBOOK, SHORT_VIDEO): FormatSpec(
        FACEBOOK, SHORT_VIDEO, "Facebook Reel (9:16)", 1080, 1920,
        max_seconds=90, recommended_seconds=60, thumbnail=(1080, 1920), **_VERTICAL_SAFE,
    ),
    (FACEBOOK, IMAGE_POST): FormatSpec(
        FACEBOOK, IMAGE_POST, "Facebook photo (4:5)", 1080, 1350, max_images=1,
    ),
    (FACEBOOK, CAROUSEL): FormatSpec(
        FACEBOOK, CAROUSEL, "Facebook multi-photo post (4:5)", 1080, 1350, max_images=10,
    ),
    # X
    (X, LONG_VIDEO): FormatSpec(
        X, LONG_VIDEO, "X video (16:9)", 1920, 1080, max_seconds=140, thumbnail=(1280, 720),
    ),
    (X, SHORT_VIDEO): FormatSpec(
        X, SHORT_VIDEO, "X vertical video (9:16)", 1080, 1920,
        max_seconds=140, thumbnail=(1080, 1920), **_VERTICAL_SAFE,
    ),
    (X, IMAGE_POST): FormatSpec(X, IMAGE_POST, "X image (16:9)", 1600, 900, max_images=1),
    (X, CAROUSEL): FormatSpec(X, CAROUSEL, "X multi-image post (4:5)", 1080, 1350, max_images=4),
    # Threads
    (THREADS, SHORT_VIDEO): FormatSpec(
        THREADS, SHORT_VIDEO, "Threads video (9:16)", 1080, 1920,
        max_seconds=300, recommended_seconds=60, **_VERTICAL_SAFE,
    ),
    (THREADS, IMAGE_POST): FormatSpec(THREADS, IMAGE_POST, "Threads image (4:5)", 1080, 1350, max_images=1),
    (THREADS, CAROUSEL): FormatSpec(THREADS, CAROUSEL, "Threads carousel (4:5)", 1080, 1350, max_images=20),
    # Reddit
    (REDDIT, LONG_VIDEO): FormatSpec(
        REDDIT, LONG_VIDEO, "Reddit video (16:9)", 1920, 1080, max_seconds=15 * 60,
    ),
    (REDDIT, SHORT_VIDEO): FormatSpec(
        REDDIT, SHORT_VIDEO, "Reddit vertical video (9:16)", 1080, 1920,
        max_seconds=15 * 60, **_VERTICAL_SAFE,
    ),
    (REDDIT, IMAGE_POST): FormatSpec(REDDIT, IMAGE_POST, "Reddit image (4:3)", 1600, 1200, max_images=1),
    (REDDIT, CAROUSEL): FormatSpec(REDDIT, CAROUSEL, "Reddit gallery (4:3)", 1600, 1200, max_images=20),
}


# Pacing (seconds per image) used when the campaign is set to "Auto".
# The AI viral plan picks a value inside the range; without AI the default is used.
PACING = {
    SHORT_VIDEO: {"default": 2.5, "min": 1.5, "max": 4.0},  # vertical: fast cuts keep viewers watching
    LONG_VIDEO: {"default": 5.0, "min": 3.0, "max": 10.0},  # 16:9: calmer, more time per image
}


def pacing_for(fmt: str) -> dict:
    return PACING.get(fmt, PACING[LONG_VIDEO])


def clamp_seconds(fmt: str, seconds: float) -> float:
    p = pacing_for(fmt)
    return round(min(max(float(seconds), p["min"]), p["max"]), 2)


class UnsupportedFormat(ValueError):
    pass


def get_platform(platform: str) -> PlatformSpec:
    try:
        return PLATFORMS[platform]
    except KeyError as exc:
        raise UnsupportedFormat(f"Unknown platform: {platform}") from exc


def get_format(platform: str, fmt: str) -> FormatSpec:
    try:
        return FORMATS[(platform, fmt)]
    except KeyError as exc:
        raise UnsupportedFormat(f"{platform} does not support format {fmt}") from exc


def formats_for(platform: str) -> list[FormatSpec]:
    return [spec for (p, _), spec in FORMATS.items() if p == platform]


def target_choices() -> list[tuple[str, str]]:
    """Choices like ('youtube:short_video', 'YouTube Short (9:16)')."""
    return [(f"{p}:{f}", spec.label) for (p, f), spec in FORMATS.items()]
