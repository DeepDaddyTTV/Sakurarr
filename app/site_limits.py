"""Keeps downloads within what each site allows, one site at a time."""

from __future__ import annotations

import json
from collections import deque
from collections.abc import Callable
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from time import monotonic, time

FIRST_PAUSE = 15 * 60
LONGEST_PAUSE = 6 * 60 * 60
SHORTEST_PAUSE = 30
# A longer wait than this is more likely a mistake in the site's answer.
LONGEST_REQUESTED_PAUSE = 7 * 24 * 60 * 60

DAY = 24 * 60 * 60
# Sites known to refuse a long backlog: chapters a day at full speed, then seconds between chapters.
# Atsumaru gives no limit for apps, only that its premium accounts get 500 chapters a day.
BACKLOG_PACE = {"atsu.moe": (15, 15 * 60)}
# Chapters a day from any other site before rate-limited downloads space out the rest.
FULL_SPEED = 15


class SiteLimits:
    """Remembers which sites asked for a break and when they may be tried again.

    ``save`` is given all of it as text after every change, and ``saved`` brings it back
    after a restart.
    """

    def __init__(
        self,
        pace: dict[str, tuple[int, float]] | None = None,
        *,
        saved: str | None = None,
        save: Callable[[str], None] | None = None,
    ) -> None:
        self._pace = BACKLOG_PACE if pace is None else pace
        # Seconds between chapters on every site, while rate-limited downloads are on.
        self.gap_everywhere: float | None = None
        self._paused_until: dict[str, float] = {}
        self._refusals: dict[str, int] = {}
        self._started: dict[str, deque[float]] = {}
        self._save = save
        if saved:
            self._restore(saved)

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
        self._changed()
        return pause

    def answered(self, site: str) -> None:
        was_refused = self._refusals.pop(site, None)
        self._paused_until.pop(site, None)
        if was_refused:
            self._changed()

    def pace_for(self, site: str, *, bulk: bool = False) -> tuple[int, float] | None:
        """Chapters a day at full speed, then seconds between chapters.

        ``bulk`` is for a site the person chose for big downloads. Only sites known to
        refuse those are still spaced out then.
        """
        known = self._pace.get(site)
        if self.gap_everywhere is None or bulk:
            return known
        return (known[0], max(known[1], self.gap_everywhere)) if known else (FULL_SPEED, self.gap_everywhere)

    def chapter_started(self, site: str, *, bulk: bool = False) -> bool:
        """Count a chapter. Returns whether the site's slower pace starts with this one."""
        self._started.setdefault(site, deque()).append(monotonic())
        self._changed()
        pace = self.pace_for(site, bulk=bulk)
        return pace is not None and self._recent(site) == pace[0]

    def wait_for(self, site: str, *, bulk: bool = False) -> float:
        """Seconds until the next chapter may be requested from a site."""
        return self.start_times(site, 1, bulk=bulk)[0]

    def start_times(self, site: str, count: int, *, bulk: bool = False) -> list[float]:
        """Seconds until each of the next ``count`` chapters of a site may start at the earliest."""
        now = monotonic()
        ready = max(0.0, self._paused_until.get(site, 0.0) - now)
        pace = self.pace_for(site, bulk=bulk)
        if pace is None:
            return [ready] * count
        full_speed, gap = pace
        free = max(0, full_speed - self._recent(site))
        first_spaced = ready + gap if free else max(ready, self._started[site][-1] + gap - now)
        return [ready if index < free else first_spaced + (index - free) * gap for index in range(count)]

    def known_sites(self) -> set[str]:
        """Sites known to refuse a big download."""
        return set(self._pace)

    def paused(self) -> dict[str, float]:
        """Seconds left for each site that refused requests."""
        now = monotonic()
        return {site: until - now for site, until in self._paused_until.items() if until > now}

    def refusals(self, site: str) -> int:
        """How often a site has refused in a row."""
        return self._refusals.get(site, 0)

    def _changed(self) -> None:
        if self._save is None:
            return
        # The monotonic clock starts over with the computer, so times are saved as dates.
        shift = time() - monotonic()
        self._save(json.dumps({
            "paused_until": {site: until + shift for site, until in self._paused_until.items()},
            "refusals": self._refusals,
            "started": {
                site: [moment + shift for moment in started]
                for site, started in self._started.items() if self._recent(site)
            },
        }))

    def _restore(self, saved: str) -> None:
        now, today = monotonic(), time()
        try:
            data = json.loads(saved)
            paused = {
                str(site): now + min(float(until) - today, LONGEST_REQUESTED_PAUSE)
                for site, until in data["paused_until"].items()
            }
            refusals = {str(site): int(count) for site, count in data["refusals"].items()}
            started = {
                str(site): deque(now - (today - float(moment)) for moment in moments if float(moment) <= today)
                for site, moments in data["started"].items()
            }
        except (AttributeError, KeyError, TypeError, ValueError):
            return
        self._paused_until, self._refusals, self._started = paused, refusals, started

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
