import datetime
from types import SimpleNamespace
from unittest import mock

import anthropic
import httpx2 as httpx
from django.test import TestCase, override_settings

from studio.models import Campaign, CampaignTarget, DayPostImage, ImageAsset, PlatformOutput
from studio.services import platforms
from studio.services.ai import captions, claude, metadata, placeholder
from studio.services.planner import build_day_posts

from .utils import TempMediaMixin, image_upload


def response(parsed, stop_reason="end_turn", content=None):
    return SimpleNamespace(
        parsed_output=parsed,
        stop_reason=stop_reason,
        stop_details=None,
        content=content or [],
        model="claude-opus-5-5",
        usage=SimpleNamespace(input_tokens=10, output_tokens=5, cache_read_input_tokens=0),
    )


class FakeClient:
    def __init__(self, responses):
        self.calls = []
        self._responses = list(responses)
        self.beta = SimpleNamespace(messages=SimpleNamespace(parse=self._parse))

    def _parse(self, **kwargs):
        self.calls.append(kwargs)
        item = self._responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item


def api_error(cls, status):
    req = httpx.Request("POST", "https://api.anthropic.com/v1/messages")
    return cls("boom", response=httpx.Response(status, request=req), body=None)


@override_settings(ANTHROPIC_API_KEY="test-key", CLAUDE_MODEL="claude-opus-5-5", CLAUDE_EFFORT="medium")
class AITestBase(TempMediaMixin, TestCase):
    def setUp(self):
        claude.get_client.cache_clear()
        for i in range(6):
            ImageAsset.objects.create(image=image_upload(f"{i}.jpg"), description=f"photo {i}")
        self.campaign = Campaign.objects.create(
            name="Kerala", topic="Travel photos of Kerala backwaters", language="hi",
            start_date=datetime.date(2026, 12, 1), days=10, images_per_post=3, music_mode=Campaign.MUSIC_NONE,
        )
        for p, f in [("youtube", "short_video"), ("x", "long_video"), ("reddit", "image_post"),
                     ("instagram", "carousel"), ("threads", "carousel"), ("facebook", "short_video")]:
            CampaignTarget.objects.create(campaign=self.campaign, platform=p, format=f)
        build_day_posts(self.campaign)
        self.day = self.campaign.day_posts.first()

    def output(self, platform):
        return PlatformOutput.objects.get(day_post=self.day, target__platform=platform)

    def use(self, responses):
        fake = FakeClient(responses)
        patcher = mock.patch.object(claude, "get_client", return_value=fake)
        patcher.start()
        self.addCleanup(patcher.stop)
        return fake


class ClaudeWrapperTests(AITestBase):
    def test_request_shape(self):
        fake = self.use([response(metadata.XMeta(post_text="Hi", hashtags=["a"]))])
        claude.parse("sys", "hello", metadata.XMeta)
        call = fake.calls[0]
        self.assertEqual(call["model"], "claude-opus-5-5")
        self.assertEqual(call["fallbacks"], "default")
        self.assertIn(claude.FALLBACK_BETA, call["betas"])
        self.assertEqual(call["output_config"], {"effort": "medium"})
        self.assertEqual(call["system"][0]["cache_control"], {"type": "ephemeral"})
        self.assertNotIn("tools", call)

    def test_refusal_and_truncation_raise(self):
        self.use([response(None, "refusal"), response(None, "max_tokens")])
        with self.assertRaises(claude.ClaudeError):
            claude.parse("s", "u", metadata.XMeta)
        with self.assertRaises(claude.ClaudeError):
            claude.parse("s", "u", metadata.XMeta)

    def test_pause_turn_is_continued(self):
        fake = self.use([
            response(None, "pause_turn", content=[{"type": "text", "text": "searching"}]),
            response(metadata.XMeta(post_text="ok", hashtags=[])),
        ])
        result = claude.parse("s", "u", metadata.XMeta, use_web_search=True)
        self.assertEqual(result.post_text, "ok")
        self.assertEqual(len(fake.calls), 2)
        self.assertEqual(fake.calls[1]["messages"][-1]["role"], "assistant")
        self.assertEqual(fake.calls[0]["tools"][0]["type"], "web_search_20260209")

    def test_error_mapping(self):
        self.use([
            api_error(anthropic.RateLimitError, 429),
            api_error(anthropic.InternalServerError, 500),
            api_error(anthropic.AuthenticationError, 401),
        ])
        with self.assertRaises(claude.ClaudeRetryable):
            claude.parse("s", "u", metadata.XMeta)
        with self.assertRaises(claude.ClaudeRetryable):
            claude.parse("s", "u", metadata.XMeta)
        with self.assertRaises(claude.ClaudeError) as ctx:
            claude.parse("s", "u", metadata.XMeta)
        self.assertNotIsInstance(ctx.exception, claude.ClaudeRetryable)

    @override_settings(ANTHROPIC_API_KEY="")
    def test_not_configured(self):
        claude.get_client.cache_clear()
        self.assertFalse(claude.is_configured())
        with self.assertRaises(claude.ClaudeNotConfigured):
            claude.get_client()


class MetadataTests(AITestBase):
    def test_youtube_short_normalised(self):
        parsed = metadata.YouTubeMeta(
            title="केरल बैकवाटर्स", description="सुंदर दृश्य", tags=["kerala", "Kerala", "#travel"],
            hashtags=["#Shorts", "kerala travel", "backwaters"], category="Travel & Events",
        )
        fake = self.use([response(parsed)])
        meta = metadata.generate(self.output("youtube"), [])
        self.assertEqual(meta.tags, ["kerala", "travel"])
        self.assertEqual(meta.hashtags, ["Shorts", "keralatravel", "backwaters"])
        self.assertEqual(meta.extra["category"], "Travel & Events")
        text = fake.calls[0]["messages"][0]["content"][0]["text"]
        self.assertIn("Hindi", text)
        self.assertIn("YouTube Short", text)
        images = [b for b in fake.calls[0]["messages"][0]["content"] if b["type"] == "image"]
        self.assertEqual(len(images), 3)

    def test_retry_with_feedback_then_success(self):
        too_long = metadata.XMeta(post_text="x" * 300, hashtags=["a"])
        ok = metadata.XMeta(post_text="Short and sweet", hashtags=["kerala"])
        fake = self.use([response(too_long), response(ok)])
        meta = metadata.generate(self.output("x"), [])
        self.assertEqual(meta.caption, "Short and sweet")
        self.assertIn("limit is 280", fake.calls[1]["messages"][0]["content"][0]["text"])

    def test_still_too_long_is_trimmed(self):
        long = metadata.XMeta(post_text="word " * 100, hashtags=["a", "b", "c", "d"])
        self.use([response(long), response(long)])
        meta = metadata.generate(self.output("x"), [])
        self.assertEqual(metadata.check_limits(platforms.X, meta), [])
        self.assertEqual(len(meta.hashtags), 2)

    def test_reddit_and_threads(self):
        self.use([
            response(metadata.RedditMeta(title="Backwaters at dawn", body="", subreddits=["r/travel", "/r/india", "travel"], flair_suggestion="Photo")),
            response(metadata.ThreadsMeta(post_text="Calm water", topic_tag="#Kerala Travel")),
        ])
        r = metadata.generate(self.output("reddit"), [])
        self.assertEqual(r.extra["subreddits"], ["travel", "india"])
        self.assertEqual(r.hashtags or [], [])
        t = metadata.generate(self.output("threads"), [])
        self.assertEqual(t.hashtags, ["KeralaTravel"])

    def test_previous_titles_and_web_search_in_prompt(self):
        self.campaign.use_web_search_for_trends = True
        self.campaign.save()
        fake = self.use([response(metadata.InstagramMeta(caption="c", hashtags=["a"], alt_text="alt"))])
        metadata.generate(self.output("instagram"), ["Old title 1"])
        text = fake.calls[0]["messages"][0]["content"][0]["text"]
        self.assertIn("Old title 1", text)
        self.assertIn("web search", text)
        self.assertIn("tools", fake.calls[0])

    def test_body_with_hashtags(self):
        m = metadata.Metadata(caption="Hello", hashtags=["a", "b"])
        self.assertEqual(metadata.body_with_hashtags(platforms.X, m), "Hello #a #b")
        self.assertEqual(metadata.body_with_hashtags(platforms.INSTAGRAM, m), "Hello\n\n#a #b")
        yt = metadata.Metadata(description="Desc #a", hashtags=["a", "b"])
        self.assertEqual(metadata.body_with_hashtags(platforms.YOUTUBE, yt), "Desc #a\n\n#b")


class PlaceholderTests(AITestBase):
    def test_placeholder_respects_limits_for_all_platforms(self):
        self.campaign.topic = "A very long topic " * 30
        self.campaign.save()
        for out in PlatformOutput.objects.filter(day_post=self.day):
            meta = placeholder.generate(out)
            self.assertEqual(metadata.check_limits(out.target.platform, meta), [], out.target.platform)
        yt = placeholder.generate(self.output("youtube"))
        self.assertIn("Shorts", yt.hashtags)
        self.assertIn("Day 1", yt.title)


class CaptionTests(AITestBase):
    def test_captions_in_order_and_shortened(self):
        result = captions.DayCaptions(
            theme="Morning calm",
            captions=[
                captions.ImageCaption(index=2, caption="Second"),
                captions.ImageCaption(index=1, caption='"One two three four five six seven eight nine ten"'),
            ],
        )
        self.use([response(result)])
        theme, caps = captions.generate_for_day(self.day, [])
        self.assertEqual(theme, "Morning calm")
        self.assertEqual(caps[0], "One two three four five six seven eight")
        self.assertEqual(caps[1], "Second")
        self.assertEqual(caps[2], "")
        # Captions are written per image set; this day has a vertical and a horizontal set.
        self.assertEqual(len(caps), len(self.day.ordered_images()))
        self.assertEqual(set(self.day.groups()), {DayPostImage.VERTICAL, DayPostImage.HORIZONTAL})
