"""Keeps downloads within what each site allows, one site at a time."""

from __future__ import annotations

from collections import deque
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from time import monotonic

FIRST_PAUSE = 15 * 60
LONGEST_PAUSE = 6 * 60 * 60
SHORTEST_PAUSE = 30
# A longer wait than this is more likely a mistake in the site's answer.
LONGEST_REQUESTED_PAUSE = 7 * 24 * 60 * 60

DAY = 24 * 60 * 60
# Sites known to refuse a long backlog: chapters a day at full speed, then seconds between chapters.
# Atsumaru gives no limit for apps, only that its premium accounts get 500 chapters a day.
BACKLOG_PACE = {"atsu.moe": (15, 15 * 60)}


class SiteLimits:
    """Remembers which sites asked for a break and when they may be tried again."""

    def __init__(self, pace: dict[str, tuple[int, float]] | None = None) -> None:
        self._pace = BACKLOG_PACE if pace is None else pace
        self._paused_until: dict[str, float] = {}
        self._refusals: dict[str, int] = {}
        self._started: dict[str, deque[float]] = {}

    def refused(self, site: str, retry_after: float | None) -> float:
        """Pause a site that answered 429, longer after each refusal in a row. Returns the seconds."""
        refusals = self._refusals.get(site, 0) + 1
        self._refusals[site] = refusals
        pause = min(FIRST_PAUSE * 2 ** min(refusals - 1, 10), LONGEST_PAUSE)
        if retry_after is not None:
            asked = min(max(retry_after, SHORTEST_PAUSE), LONGEST_REQUESTED_PAUSE)
            # Do what the site asks the first time. If that was not enough, never wait less than our own pause.
            pause = asked if refusals == 1 else max(asked, pause)
        self._paused_until[site] = monotonic() + pause
        return pause

    def answered(self, site: str) -> None:
        self._paused_until.pop(site, None)
        self._refusals.pop(site, None)

    def chapter_started(self, site: str) -> bool:
        """Count a chapter. Returns whether the site's slower pace starts with this one."""
        if site not in self._pace:
            return False
        self._started.setdefault(site, deque()).append(monotonic())
        return self._recent(site) == self._pace[site][0]

    def wait_for(self, site: str) -> float:
        """Seconds until the next chapter may be requested from a site."""
        ready_at = self._paused_until.get(site, 0.0)
        if site in self._pace:
            full_speed, gap = self._pace[site]
            if self._recent(site) >= full_speed:
                ready_at = max(ready_at, self._started[site][-1] + gap)
        return max(0.0, ready_at - monotonic())

    def paused(self) -> dict[str, float]:
        """Seconds left for each site that refused requests."""
        now = monotonic()
        return {site: until - now for site, until in self._paused_until.items() if until > now}

    def _recent(self, site: str) -> int:
        started = self._started.get(site)
        while started and started[0] <= monotonic() - DAY:
            started.popleft()
        return len(started or ())


def is_refusal(error: Exception) -> bool:
    """Tell whether a site answered 429 Too Many Requests. Works for httpx and requests errors."""
    return getattr(getattr(error, "response", None), "status_code", None) == 429


def requested_wait(error: Exception) -> float | None:
    """The seconds a site asks for in Retry-After, which is a number or a date."""
    value = str(error.response.headers.get("Retry-After") or "").strip()  # type: ignore[attr-defined]
    if value.isascii() and value.isdigit():
        return float(value[:12])
    try:
        moment = parsedate_to_datetime(value)
    except ValueError:
        return None
    if moment.tzinfo is None:
        moment = moment.replace(tzinfo=timezone.utc)
    return max(0.0, (moment - datetime.now(timezone.utc)).total_seconds())


def plain_duration(seconds: float) -> str:
    minutes = max(1, round(seconds / 60))
    if minutes < 90:
        return "1 minute" if minutes == 1 else f"{minutes} minutes"
    hours = round(minutes / 60)
    return f"{hours} hours" if hours < 48 else f"{round(hours / 24)} days"
