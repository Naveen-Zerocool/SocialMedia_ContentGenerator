"""Per-viewer time zone.

The browser's time zone is detected by ``static/studio/timezone.js`` and stored in a
cookie; the middleware activates it so every displayed time (campaign start/finish,
posted times, admin dates) is in the viewer's zone. People can also pick a zone on the
time zone page, which switches automatic detection off for that browser.
"""

from __future__ import annotations

import functools
import zoneinfo

from django.conf import settings
from django.utils import timezone

COOKIE = "tz"  # IANA name, e.g. "Asia/Kolkata"
MODE_COOKIE = "tz_mode"  # "auto" (follow the browser) or "manual"
AUTO, MANUAL = "auto", "manual"
COOKIE_MAX_AGE = 365 * 24 * 3600


@functools.lru_cache(maxsize=1)
def all_timezones() -> list[str]:
    return sorted(zoneinfo.available_timezones())


def is_valid(name: str | None) -> bool:
    if not name or len(name) > 64:
        return False
    try:
        zoneinfo.ZoneInfo(name)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError):
        return False
    return True


def from_request(request) -> str | None:
    name = request.COOKIES.get(COOKIE)
    return name if is_valid(name) else None


def mode_from_request(request) -> str:
    return MANUAL if request.COOKIES.get(MODE_COOKIE) == MANUAL else AUTO


def set_cookies(response, name: str, mode: str) -> None:
    for key, value in ((COOKIE, name), (MODE_COOKIE, mode)):
        response.set_cookie(key, value, max_age=COOKIE_MAX_AGE, samesite="Lax", secure=False, httponly=False)


class UserTimezoneMiddleware:
    """Activate the viewer's time zone (from the cookie) for this request."""

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        name = from_request(request)
        if name:
            timezone.activate(zoneinfo.ZoneInfo(name))
        else:
            timezone.deactivate()  # fall back to settings.TIME_ZONE
        try:
            return self.get_response(request)
        finally:
            timezone.deactivate()


def context(request):
    """Template context: the time zone in use and whether it follows the browser."""
    name = from_request(request)
    return {
        "current_timezone": name or settings.TIME_ZONE,
        "timezone_mode": mode_from_request(request),
        "timezone_known": bool(name),
    }
