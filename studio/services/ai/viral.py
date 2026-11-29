"""AI "viral plan": how to make one post perform as well as possible on its platform.

For each output (one day on one platform/format) Claude looks at the day's
images and decides:
- the hook shown on the first frame and a call to action at the end,
- which image goes first (the strongest hook) and the order of the rest,
- the pacing (seconds per image) within the platform's sensible range,
- 2-4 words for the YouTube thumbnail,
- the angle the title should take, a posting time and a few tips.

Without an API key (or if the request fails) ``fallback_plan`` gives sensible
defaults so rendering never depends on the AI.
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from studio.languages import language_name
from studio.services import platforms

from . import claude
from .metadata import MAX_IMAGES_IN_PROMPT, _image_block

MAX_HOOK_WORDS = 7
MAX_HOOK_CHARS = 45
MAX_CTA_CHARS = 32
MAX_THUMB_WORDS = 4

# General starting points (audience time zone); real analytics should override them.
POSTING_TIMES = {
    platforms.YOUTUBE: "Weekdays 2-4 pm, weekends 9-11 am (your audience's time zone)",
    platforms.INSTAGRAM: "Weekdays 7-9 am or 6-9 pm (your audience's time zone)",
    platforms.FACEBOOK: "Weekdays 9 am-1 pm (your audience's time zone)",
    platforms.X: "Weekdays 8-10 am (your audience's time zone)",
    platforms.THREADS: "Weekdays 7-9 am or 7-9 pm (your audience's time zone)",
    platforms.REDDIT: "Weekdays 6-9 am US Eastern, when most subreddits are waking up",
}

# Platform/format playbooks given to the model (static, so the prompt caches).
PLAYBOOKS = {
    (platforms.YOUTUBE, platforms.SHORT_VIDEO): [
        "Viewers decide in the first second: the first frame needs the most striking image and a bold hook text.",
        "Fast pacing keeps retention high; 15-35 seconds total is the sweet spot for Shorts.",
        "A seamless or satisfying ending encourages replays (replays count as views).",
        "End with a short CTA such as 'Subscribe for more <topic>'.",
        "Tip ideas: pin a comment asking a question, reply to early comments, post consistently at the same time.",
    ],
    (platforms.YOUTUBE, platforms.LONG_VIDEO): [
        "Click-through rate is driven by the thumbnail + title pair: 2-4 big, high-contrast words on the thumbnail that add to (not repeat) the title.",
        "The title should combine the main search keyword with curiosity or a clear benefit.",
        "Retention matters most in the first 15 seconds: open with the best image and state the promise.",
        "Calmer pacing suits 16:9 viewing; end with a subscribe CTA.",
        "Tip ideas: add chapters for longer videos, an end screen, a pinned question comment, and a playlist.",
    ],
    (platforms.INSTAGRAM, platforms.SHORT_VIDEO): [
        "Hook within 1 second; text on screen because many watch muted.",
        "7-15 second Reels get the most replays; shares and saves are the strongest ranking signals.",
        "CTAs that drive shares work best: 'Send this to someone who...'.",
    ],
    (platforms.FACEBOOK, platforms.SHORT_VIDEO): [
        "Facebook Reels: hook in the first second, captions on screen, CTA to share or comment.",
    ],
    (platforms.FACEBOOK, platforms.LONG_VIDEO): [
        "Feed video: strong first frame, text overlay for muted autoplay, ask a question to spark comments.",
    ],
    (platforms.X, platforms.SHORT_VIDEO): ["Native video autoplays muted: the first frame must work as a still image with the hook on it."],
    (platforms.X, platforms.LONG_VIDEO): ["Native video autoplays muted: the first frame must work as a still image with the hook on it."],
    (platforms.THREADS, platforms.SHORT_VIDEO): ["Conversational, authentic hooks beat polished ads; end with a question."],
    (platforms.REDDIT, platforms.SHORT_VIDEO): ["Redditors dislike marketing: no hype hooks or 'subscribe' CTAs; be genuine and descriptive."],
    (platforms.REDDIT, platforms.LONG_VIDEO): ["Redditors dislike marketing: no hype hooks or 'subscribe' CTAs; be genuine and descriptive."],
}
IMAGE_PLAYBOOK = [
    "The first image is the hook: pick the most eye-catching one.",
    "For carousels, the last image can hold the call to action ('Save this for later').",
    "Saves and shares matter more than likes.",
]


class ViralPlan(BaseModel):
    hook_text: str = Field(description="Bold text for the first image/frame, in the post language")
    cta_text: str = Field(description="Short call to action for the last image/frame, or empty")
    image_order: list[int] = Field(description="All image numbers (1-based) in the best order, strongest hook first")
    seconds_per_image: float = Field(description="Seconds each image stays on screen (videos only)")
    thumbnail_text: str = Field(description="2-4 words for the thumbnail (16:9 YouTube videos), or empty")
    title_angle: str = Field(description="The angle/promise the title and caption should use, in English")
    posting_time: str = Field(description="Best day/time window to post, with time zone note")
    tips: list[str] = Field(description="2-4 short, specific actions to boost reach for this post")


SYSTEM = (
    "You are a social media growth strategist who plans posts to get as many views, watch time, "
    "shares and follows as possible, while staying honest and within each platform's rules (no "
    "misleading clickbait, no engagement bait like 'like if you agree', nothing the content can't deliver).\n"
    "You plan short slideshow videos and image posts made from the creator's photos. You decide the "
    "hook text on the first frame, the call to action at the end, the image order, the pacing and "
    "related advice. On-image texts must be short and in the post's language.\n\n"
    "# Platform playbooks\n"
    + "\n".join(
        f"## {platforms.get_format(p, f).label}\n" + "\n".join(f"- {line}" for line in lines)
        for (p, f), lines in PLAYBOOKS.items()
    )
    + "\n## Image posts and carousels (all platforms)\n"
    + "\n".join(f"- {line}" for line in IMAGE_PLAYBOOK)
)


def _short(text: str, max_words: int, max_chars: int) -> str:
    words = " ".join(text.replace('"', "").split()).split()
    return " ".join(words[:max_words])[:max_chars].strip()


def _valid_order(order: list[int], count: int) -> list[int]:
    """1-based order -> 0-based indexes; falls back to the original order if invalid."""
    if sorted(order) == list(range(1, count + 1)):
        return [i - 1 for i in order]
    return list(range(count))


def normalise(plan: ViralPlan, output, image_count: int) -> dict:
    spec = output.target.spec
    campaign = output.day_post.campaign
    data = {
        "hook_text": _short(plan.hook_text, MAX_HOOK_WORDS, MAX_HOOK_CHARS),
        "cta_text": _short(plan.cta_text, 6, MAX_CTA_CHARS),
        "image_order": _valid_order(plan.image_order, image_count),
        "thumbnail_text": _short(plan.thumbnail_text, MAX_THUMB_WORDS, 30) if spec.format == platforms.LONG_VIDEO else "",
        "title_angle": plan.title_angle.strip()[:200],
        "posting_time": plan.posting_time.strip()[:120] or POSTING_TIMES[spec.platform],
        "tips": [t.strip()[:200] for t in plan.tips if t.strip()][:4],
        "source": "ai",
    }
    if spec.is_video:
        data["seconds_per_image"] = campaign.seconds_for(spec.format, plan.seconds_per_image)
    return data


def fallback_plan(output, image_count: int, reason: str = "") -> dict:
    spec = output.target.spec
    campaign = output.day_post.campaign
    data = {
        "hook_text": "",
        "cta_text": "",
        "image_order": list(range(image_count)),
        "thumbnail_text": "",
        "title_angle": "",
        "posting_time": POSTING_TIMES[spec.platform],
        "tips": platforms.get_platform(spec.platform).best_practices[:3],
        "source": "default",
        "note": reason,
    }
    if spec.is_video:
        data["seconds_per_image"] = campaign.seconds_for(spec.format)
    return data


def build_content(output, images, previous_hooks: list[str]) -> list:
    day = output.day_post
    campaign = day.campaign
    spec = output.target.spec
    pacing = platforms.pacing_for(spec.format)
    lines = [
        f"Plan this post for maximum reach on {spec.label}.",
        f"Language of on-image text: {language_name(campaign.language)}",
        f"Topic: {campaign.topic}",
        f"Audience: {campaign.target_audience or 'general'}; tone: {campaign.tone}.",
        f"Day {day.day_number} of {campaign.days}; {len(images)} images (numbered below).",
    ]
    if spec.is_video:
        if campaign.auto_pacing:
            lines.append(
                f"Choose seconds_per_image between {pacing['min']} and {pacing['max']} "
                f"(the video lasts about images x seconds; platform maximum {spec.max_seconds}s)."
            )
        else:
            lines.append(f"Pacing is fixed by the creator at {campaign.seconds_per_image}s per image; return that value.")
        lines.append(f"hook_text: at most {MAX_HOOK_WORDS} words. cta_text: at most 6 words.")
    else:
        lines.append("This is an image post: seconds_per_image is ignored (return 0).")
        lines.append(f"hook_text goes on the first image (at most {MAX_HOOK_WORDS} words); cta_text on the last image, or empty.")
    if spec.format == platforms.LONG_VIDEO and spec.platform == platforms.YOUTUBE:
        lines.append("thumbnail_text: 2-4 punchy words for the thumbnail.")
    else:
        lines.append("thumbnail_text: return an empty string.")
    if spec.platform == platforms.REDDIT:
        lines.append("Reddit: keep hook_text plain and descriptive and leave cta_text empty.")
    if previous_hooks:
        lines.append("Hooks already used on earlier days (use a different one): " + " | ".join(previous_hooks[-10:]))
    content: list = [{"type": "text", "text": "\n".join(lines)}]
    for i, img in enumerate(images[:MAX_IMAGES_IN_PROMPT], start=1):
        content.append({"type": "text", "text": f"Image {i}:"})
        content.append(_image_block(img.image.path))
    return content


def generate(output, images, previous_hooks: list[str]) -> dict:
    """Return the plan dict for ``output``; raises claude.ClaudeError on failure."""
    plan = claude.parse(SYSTEM, build_content(output, images, previous_hooks), ViralPlan, max_tokens=4000)
    return normalise(plan, output, len(images))
