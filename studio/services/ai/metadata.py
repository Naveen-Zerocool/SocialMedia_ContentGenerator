"""Generate SEO-minded titles, descriptions, tags, hashtags and captions per platform.

Flow for one PlatformOutput:
1. Build a prompt from the campaign, the day, the images and the platform's
   rules (from ``platforms.py``).
2. Ask Claude for a platform-specific pydantic schema (structured output).
3. Check every length/count limit. If something is over, ask once more with
   the problems listed; anything still over is trimmed safely.
"""

from __future__ import annotations

import base64
import io
import re
from dataclasses import dataclass

from pydantic import BaseModel, Field

from studio.languages import language_name
from studio.services import platforms
from studio.services.image_ops import load_rgb

from . import claude

IMAGE_PREVIEW_SIZE = 512
MAX_IMAGES_IN_PROMPT = 5


# --- Output schemas (one per platform) --------------------------------------

class YouTubeMeta(BaseModel):
    title: str = Field(description="Video title")
    description: str = Field(description="Full description, hashtags on the last line")
    tags: list[str] = Field(description="Keyword tags (no # sign)")
    hashtags: list[str] = Field(description="Hashtags without the # sign")
    category: str = Field(description="Best matching YouTube category name, e.g. 'Travel & Events'")


class InstagramMeta(BaseModel):
    caption: str = Field(description="Caption text without the hashtags")
    hashtags: list[str] = Field(description="Hashtags without the # sign")
    alt_text: str = Field(description="Short accessibility description of the first image")


class FacebookMeta(BaseModel):
    title: str = Field(description="Short video/post title")
    caption: str = Field(description="Post text without the hashtags")
    hashtags: list[str] = Field(description="Hashtags without the # sign")


class XMeta(BaseModel):
    post_text: str = Field(description="Post text without the hashtags")
    hashtags: list[str] = Field(description="Hashtags without the # sign")


class ThreadsMeta(BaseModel):
    post_text: str = Field(description="Post text without the topic tag")
    topic_tag: str = Field(description="One topic tag without the # sign")


class RedditMeta(BaseModel):
    title: str = Field(description="Post title")
    body: str = Field(description="Optional body text giving context; may be empty")
    subreddits: list[str] = Field(description="Suggested subreddit names without the r/ prefix")
    flair_suggestion: str = Field(description="Suggested post flair, or empty")


SCHEMAS: dict[str, type[BaseModel]] = {
    platforms.YOUTUBE: YouTubeMeta,
    platforms.INSTAGRAM: InstagramMeta,
    platforms.FACEBOOK: FacebookMeta,
    platforms.X: XMeta,
    platforms.THREADS: ThreadsMeta,
    platforms.REDDIT: RedditMeta,
}


@dataclass
class Metadata:
    """Normalised fields stored on PlatformOutput."""

    title: str = ""
    description: str = ""
    caption: str = ""
    tags: list[str] | None = None
    hashtags: list[str] | None = None
    extra: dict | None = None

    def as_fields(self) -> dict:
        return {
            "title": self.title,
            "description": self.description,
            "caption": self.caption,
            "tags": self.tags or [],
            "hashtags": self.hashtags or [],
            "extra": self.extra or {},
        }


# --- Prompt -----------------------------------------------------------------

def system_prompt() -> str:
    """Static system prompt (identical for every call so it is cached)."""
    sections = []
    for spec in platforms.PLATFORMS.values():
        t = spec.text
        limits = []
        if t.title:
            limits.append(f"title max {t.title} chars (ideal under {t.title_ideal})")
        if t.description:
            limits.append(f"main text max {t.description} chars (ideal under {t.description_ideal})")
        if t.tags_total_chars:
            limits.append(f"tags max {t.max_tags} items and {t.tags_total_chars} chars in total")
        limits.append(f"hashtags {t.min_hashtags}-{t.max_hashtags}" if t.max_hashtags else "no hashtags")
        rules = "\n".join(f"  - {r}" for r in spec.best_practices)
        sections.append(f"## {spec.name}\nLimits: {'; '.join(limits)}.\nBest practices:\n{rules}")
    return (
        "You are an expert social media strategist and SEO copywriter. You write post metadata "
        "(titles, descriptions, captions, keyword tags, hashtags) that helps posts get discovered "
        "and watched, while staying honest, specific and within each platform's rules.\n\n"
        "General rules:\n"
        "- Write in the language the user asks for, naturally (not a literal translation). Keep "
        "hashtags and tags in that language unless an English tag is clearly more searched; a mix is fine.\n"
        "- Describe what is actually in the images. Never invent facts, places, prices or claims.\n"
        "- No clickbait that the content doesn't deliver, no engagement bait like 'tag 10 friends', "
        "no misleading claims, nothing that breaks platform policies.\n"
        "- Hashtags: no '#' sign in the JSON, no spaces, specific over generic, no banned/spammy tags.\n"
        "- Each day must feel fresh: vary hooks, angles and wording from earlier days.\n"
        "- Respect every character limit strictly; count characters carefully.\n\n"
        "# Platform rules\n\n" + "\n\n".join(sections)
    )


def _image_block(path: str) -> dict:
    img = load_rgb(path)
    img.thumbnail((IMAGE_PREVIEW_SIZE, IMAGE_PREVIEW_SIZE))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=80)
    data = base64.b64encode(buf.getvalue()).decode("ascii")
    return {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": data}}


def build_user_content(output, previous_titles: list[str], feedback: list[str] | None = None) -> list:
    day = output.day_post
    campaign = day.campaign
    spec = output.target.spec
    pspec = platforms.get_platform(spec.platform)
    images = day.ordered_images()
    captions = [c for c in day.captions() if c]
    descriptions = [img.description for img in images if img.description]

    lines = [
        f"Write the {pspec.name} metadata for this post.",
        "",
        f"Language: {language_name(campaign.language)}",
        f"Format: {spec.label}" + (" (video)" if spec.is_video else " (images)"),
        f"Campaign topic: {campaign.topic}",
        f"Target audience: {campaign.target_audience or 'general'}",
        f"Tone: {campaign.tone}",
        f"This is day {day.day_number} of {campaign.days} (posting date {day.date:%Y-%m-%d}).",
    ]
    if day.theme:
        lines.append(f"Angle for today: {day.theme}")
    if descriptions:
        lines.append("Image notes from the creator: " + " | ".join(descriptions))
    if captions:
        lines.append("Text shown on the images: " + " | ".join(captions))
    if spec.format == platforms.SHORT_VIDEO and spec.platform == platforms.YOUTUBE:
        lines.append("This is a YouTube Short: include 'Shorts' as one of the hashtags.")
    plan = output.plan or {}
    if plan.get("source") == "ai":
        strategy = []
        if plan.get("title_angle"):
            strategy.append(f"angle: {plan['title_angle']}")
        if plan.get("hook_text"):
            strategy.append(f"hook shown on the first frame: \"{plan['hook_text']}\"")
        if plan.get("thumbnail_text"):
            strategy.append(f"thumbnail text: \"{plan['thumbnail_text']}\" (the title should complement it, not repeat it)")
        if strategy:
            lines.append(
                "Viral strategy for this post (make the title, opening line and caption reinforce it): "
                + "; ".join(strategy)
            )
    if previous_titles:
        lines.append("Titles/openings already used on earlier days (do not repeat them): " + " | ".join(previous_titles[-12:]))
    if campaign.use_web_search_for_trends:
        lines.append(
            "Use web search (at most 3 searches) to check which keywords and hashtags are currently popular "
            f"for this topic on {pspec.name}, and use the relevant ones."
        )
    if feedback:
        lines.append("")
        lines.append("Your previous answer broke these limits. Fix them:")
        lines.extend(f"- {f}" for f in feedback)
    lines.append("")
    lines.append(f"The {len(images[:MAX_IMAGES_IN_PROMPT])} image(s) used in this post follow.")

    content: list = [{"type": "text", "text": "\n".join(lines)}]
    for img in images[:MAX_IMAGES_IN_PROMPT]:
        content.append(_image_block(img.image.path))
    return content


# --- Normalising and validating ---------------------------------------------

_HASHTAG_CLEAN = re.compile(r"[^\w]", re.UNICODE)


def clean_hashtag(tag: str) -> str:
    return _HASHTAG_CLEAN.sub("", tag.strip().lstrip("#"))


def _dedupe(items: list[str]) -> list[str]:
    seen, out = set(), []
    for item in items:
        key = item.lower()
        if item and key not in seen:
            seen.add(key)
            out.append(item)
    return out


def normalise(platform: str, parsed: BaseModel) -> Metadata:
    if platform == platforms.YOUTUBE:
        return Metadata(
            title=parsed.title.strip(),
            description=parsed.description.strip(),
            tags=_dedupe([t.strip().lstrip("#") for t in parsed.tags]),
            hashtags=_dedupe([clean_hashtag(h) for h in parsed.hashtags]),
            extra={"category": parsed.category},
        )
    if platform == platforms.INSTAGRAM:
        return Metadata(
            caption=parsed.caption.strip(),
            hashtags=_dedupe([clean_hashtag(h) for h in parsed.hashtags]),
            extra={"alt_text": parsed.alt_text},
        )
    if platform == platforms.FACEBOOK:
        return Metadata(
            title=parsed.title.strip(),
            caption=parsed.caption.strip(),
            hashtags=_dedupe([clean_hashtag(h) for h in parsed.hashtags]),
        )
    if platform == platforms.X:
        return Metadata(caption=parsed.post_text.strip(), hashtags=_dedupe([clean_hashtag(h) for h in parsed.hashtags]))
    if platform == platforms.THREADS:
        tag = clean_hashtag(parsed.topic_tag)
        return Metadata(caption=parsed.post_text.strip(), hashtags=[tag] if tag else [])
    if platform == platforms.REDDIT:
        subs = _dedupe([s.strip().removeprefix("r/").removeprefix("/r/") for s in parsed.subreddits])
        return Metadata(
            title=parsed.title.strip(),
            description=parsed.body.strip(),
            extra={"subreddits": subs[:5], "flair": parsed.flair_suggestion},
        )
    raise platforms.UnsupportedFormat(platform)


def body_with_hashtags(platform: str, meta: Metadata) -> str:
    """The text the user will actually paste as the post body."""
    tags = " ".join(f"#{h}" for h in (meta.hashtags or []))
    body = meta.description if platform in (platforms.YOUTUBE, platforms.REDDIT) else meta.caption
    if platform == platforms.YOUTUBE:
        # Hashtags go on the last line of a YouTube description.
        missing = [f"#{h}" for h in (meta.hashtags or []) if f"#{h}".lower() not in body.lower()]
        return f"{body}\n\n{' '.join(missing)}".strip() if missing else body
    if not tags or platform == platforms.REDDIT:
        return body
    separator = " " if platform == platforms.X else "\n\n"
    return f"{body}{separator}{tags}"


def check_limits(platform: str, meta: Metadata) -> list[str]:
    t = platforms.get_platform(platform).text
    problems = []
    if t.title and len(meta.title) > t.title:
        problems.append(f"title is {len(meta.title)} characters; the limit is {t.title}")
    if t.title and not meta.title:
        problems.append("title is empty")
    full = body_with_hashtags(platform, meta)
    if t.description and len(full) > t.description:
        problems.append(f"main text including hashtags is {len(full)} characters; the limit is {t.description}")
    n_tags = len(meta.hashtags or [])
    if n_tags > t.max_hashtags:
        problems.append(f"{n_tags} hashtags; use at most {t.max_hashtags}")
    if meta.tags:
        if len(meta.tags) > t.max_tags:
            problems.append(f"{len(meta.tags)} tags; use at most {t.max_tags}")
        total = len(",".join(meta.tags))
        if t.tags_total_chars and total > t.tags_total_chars:
            problems.append(f"tags total {total} characters; the limit is {t.tags_total_chars}")
    return problems


def _trim(text: str, limit: int) -> str:
    if len(text) <= limit:
        return text
    cut = text[: max(limit - 1, 0)]
    space = cut.rfind(" ")
    if space > limit * 0.6:
        cut = cut[:space]
    return cut.rstrip(" ,.;:-") + "…"


def enforce_limits(platform: str, meta: Metadata) -> Metadata:
    """Trim anything still over the limits (last resort after a retry)."""
    t = platforms.get_platform(platform).text
    meta.hashtags = (meta.hashtags or [])[: t.max_hashtags]
    if t.title:
        meta.title = _trim(meta.title, t.title)
    if meta.tags:
        meta.tags = meta.tags[: t.max_tags]
        while t.tags_total_chars and len(",".join(meta.tags)) > t.tags_total_chars:
            meta.tags.pop()
    if t.description:
        overflow = len(body_with_hashtags(platform, meta)) - t.description
        if overflow > 0:
            if platform in (platforms.YOUTUBE, platforms.REDDIT):
                meta.description = _trim(meta.description, len(meta.description) - overflow)
            else:
                meta.caption = _trim(meta.caption, len(meta.caption) - overflow)
    return meta


def generate(output, previous_titles: list[str]) -> Metadata:
    """Call Claude for one output, retrying once if limits are broken."""
    platform = output.target.platform
    schema = SCHEMAS[platform]
    use_search = output.day_post.campaign.use_web_search_for_trends
    feedback: list[str] | None = None
    meta = Metadata()
    for _attempt in range(2):
        parsed = claude.parse(
            system_prompt(),
            build_user_content(output, previous_titles, feedback),
            schema,
            use_web_search=use_search,
        )
        meta = normalise(platform, parsed)
        feedback = check_limits(platform, meta)
        if not feedback:
            return meta
    return enforce_limits(platform, meta)
