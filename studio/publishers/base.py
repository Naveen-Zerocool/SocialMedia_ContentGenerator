"""Publishing interface.

Phase 1 only has ``ManualPublisher``: you download the file, paste the text on
the platform yourself, then mark the output as posted.

Phase 2 adds one class per platform (YouTube Data API, Meta Graph API for
Instagram/Facebook/Threads, X API, Reddit API). Each implements ``publish``
with OAuth credentials, and is registered in ``PUBLISHERS``; the views and
tasks only talk to ``get_publisher(platform)``.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass

from django.utils import timezone


@dataclass
class PublishResult:
    ok: bool
    url: str = ""
    message: str = ""


class Publisher(ABC):
    key = "base"
    automatic = False  # True when it posts through the platform's API

    def can_publish(self, output) -> bool:
        return output.media_status == output.DONE

    @abstractmethod
    def publish(self, output, **options) -> PublishResult: ...

    def unpublish(self, output) -> PublishResult:
        """Undo the 'posted' mark (does not delete anything on the platform)."""
        type(output).objects.filter(pk=output.pk).update(posted=False, posted_at=None, post_url="")
        return PublishResult(ok=True, message="Marked as not posted.")


class ManualPublisher(Publisher):
    """Records that the user posted the content themselves."""

    key = "manual"

    def can_publish(self, output) -> bool:
        return True

    def publish(self, output, url: str = "", **options) -> PublishResult:
        type(output).objects.filter(pk=output.pk).update(
            posted=True, posted_at=timezone.now(), post_url=url.strip()
        )
        return PublishResult(ok=True, url=url, message="Marked as posted.")


# platform key -> Publisher class. Phase 2 replaces entries with API publishers.
PUBLISHERS: dict[str, type[Publisher]] = {}


def get_publisher(platform: str) -> Publisher:
    return PUBLISHERS.get(platform, ManualPublisher)()
