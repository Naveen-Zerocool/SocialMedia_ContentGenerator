"""Template-based metadata used when no Anthropic API key is configured.

The text is deliberately plain and marked as a placeholder in the UI, so it is
clear it should be edited (or regenerated once a key is added) before posting.
"""

from __future__ import annotations

import re

from studio.services import platforms

from .metadata import Metadata, clean_hashtag, enforce_limits

STOPWORDS = {
    "the", "a", "an", "and", "or", "of", "for", "to", "in", "on", "with", "at", "by", "from", "about",
    "is", "are", "my", "our", "your", "this", "that", "these", "those", "it", "its", "be", "as", "page",
}


def keywords(text: str, limit: int = 8) -> list[str]:
    words = re.findall(r"\w+", text.lower(), flags=re.UNICODE)
    seen, out = set(), []
    for w in words:
        if len(w) > 2 and w not in STOPWORDS and not w.isdigit() and w not in seen:
            seen.add(w)
            out.append(w)
    return out[:limit]


def generate(output) -> Metadata:
    day = output.day_post
    campaign = day.campaign
    platform = output.target.platform
    limits = platforms.get_platform(platform).text
    kws = keywords(f"{campaign.topic} {campaign.name}")
    topic = campaign.topic.strip().rstrip(".")
    short_topic = topic if len(topic) <= 60 else topic[:57].rsplit(" ", 1)[0] + "…"
    title = f"{short_topic} | Day {day.day_number}"
    body = (
        f"{topic}.\n\nDay {day.day_number} of {campaign.days}. "
        "What do you think? Let us know in the comments!"
    )
    hashtags = [clean_hashtag(k) for k in kws][: max(limits.max_hashtags, 0)]
    if platform == platforms.YOUTUBE and output.target.format == platforms.SHORT_VIDEO and limits.max_hashtags:
        hashtags = (["Shorts"] + hashtags)[: limits.max_hashtags]

    meta = Metadata(hashtags=hashtags)
    if platform == platforms.YOUTUBE:
        meta.title, meta.description, meta.tags = title, body, kws
    elif platform == platforms.REDDIT:
        meta.title, meta.description = title, ""
        meta.extra = {"subreddits": [], "flair": ""}
    elif platform == platforms.FACEBOOK:
        meta.title, meta.caption = title, body
    else:
        meta.caption = f"{short_topic} - day {day.day_number}. What do you think?"
    return enforce_limits(platform, meta)
