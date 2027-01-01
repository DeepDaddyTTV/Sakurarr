"""Looks for torrents and Usenet releases by itself, and downloads the ones that are certain."""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from datetime import datetime, timedelta, timezone
from time import monotonic
from typing import Any

from .downloader import BULK_THRESHOLD
from .release_clients import ServiceError
from .releases import DISCARDED, MISSING_STATUSES, NOT_KNOWN_YET, Found, Releases, is_alive, test_client
from .scraper import url_site
from .store import FILE_GONE, NOT_IMPORTED, REMOVED_FROM_QUEUE, Store, canonical_chapter_key

SEARCH_AGAIN = timedelta(days=7)
# Pressing a button twice does not ask the indexers twice.
SEARCH_AGAIN_ASKED = timedelta(minutes=10)
NEW_RELEASES_SECONDS = 30 * 60
# How long the sites wait for a search before they start anyway.
MOST_WAIT_SECONDS = 120
# A backlog can be made up of single volumes.
MOST_AT_ONCE = 10
FEWEST_SEEDERS = 2
# Chapters a person took out of the queue, or whose file they deleted, are theirs to ask for again.
LEFT_ALONE = {FILE_GONE, NOT_IMPORTED, REMOVED_FROM_QUEUE, DISCARDED}
OTHER_SERIES = "it may be another series"


class AutoReleases:
    def __init__(
        self,
        store: Store,
        releases: Releases,
        *,
        setting: Callable[[str], str],
        run_in_background: Callable[[Coroutine[Any, Any, None]], None],
    ) -> None:
        self.store, self.releases = store, releases
        self.setting, self.run_in_background = setting, run_in_background
        # One search at a time, because every search goes to all indexers.
        self._lock = asyncio.Lock()
        self._new_releases_at = monotonic()

    # ---------- what to look for ----------

    @property
    def mode(self) -> str:
        """never, backlogs or failed."""
        return self.setting("release_search") if self.releases.is_ready() else "never"

    @property
    def fewest(self) -> int:
        """How many missing chapters are worth a search, and a release."""
        return BULK_THRESHOLD + 1 if self.mode == "backlogs" else 1

    def wanted(self, series_id: int) -> set[str]:
        """Missing chapters that a release may bring without asking."""
        statuses = MISSING_STATUSES if self.mode == "backlogs" else {"failed"}
        reserved = self.store.reserved_chapters().get(series_id, set())
        return {
            canonical_chapter_key(item["chapter_key"])
            for item in self.store.list_chapters(series_id)
            if item["monitored"] and item["status"] in statuses and item["error"] not in LEFT_ALONE
        } - reserved

    def _allows(self, series: dict[str, Any] | None) -> bool:
        return bool(series and series["enabled"] and not series["local_only"] and series["release_search"] != "never")

    def _is_due(self, series: dict[str, Any], pause: timedelta = SEARCH_AGAIN) -> bool:
        searched_at = series["releases_searched_at"]
        return not searched_at or datetime.fromisoformat(searched_at) <= datetime.now(timezone.utc) - pause

    def _needs_search(self, series_id: int, *, asked: bool) -> bool:
        series = self.store.get_series(series_id)
        if self.mode == "never" or not self._allows(series):
            return False
        if len(self.wanted(series_id)) < self.fewest:
            if series["releases_to_check"]:
                self.store.save_release_search(series_id, None)
            return False
        return self._is_due(series, SEARCH_AGAIN_ASKED if asked else SEARCH_AGAIN)

    # ---------- when to look ----------

    async def before_downloads(self, series_id: int, *, asked: bool = False) -> None:
        """Let releases go first when a series has a big backlog. Returns once its sites may start."""
        if self.mode != "backlogs" or not self._needs_search(series_id, asked=asked):
            return
        done = asyncio.Event()

        async def work() -> None:
            try:
                await self.look_for(series_id, asked=asked)
            finally:
                done.set()

        self.run_in_background(work())
        try:
            await asyncio.wait_for(done.wait(), MOST_WAIT_SECONDS)
        except TimeoutError:
            # The search goes on, and can still take over chapters that are waiting by then.
            pass

    async def after_downloads(self, series_id: int) -> None:
        """Look for what the sites could not deliver, once they have tried everything."""
        if self.mode == "failed" and not self.store.pending_chapters(series_id):
            await self.look_for(series_id)

    async def look_for_all(self) -> None:
        """Start with the backlogs there are, after this was turned on."""
        for series in self.store.list_series():
            await self.look_for(int(series["id"]))

    def new_releases_due(self) -> bool:
        if monotonic() - self._new_releases_at < NEW_RELEASES_SECONDS:
            return False
        self._new_releases_at = monotonic()
        return self.mode != "never"

    # ---------- looking ----------

    async def look_for(self, series_id: int, *, asked: bool = False) -> None:
        """Search for one series, and download what is certain."""
        async with self._lock:
            series = self.store.get_series(series_id)
            if not series or not self._needs_search(series_id, asked=asked):
                return
            wanted = self.wanted(series_id)
            found: list[Found] = []
            try:
                titles = [str(series["title"]), str(series.get("metadata_title") or "")]
                for query in dict.fromkeys(title for title in titles if title):
                    found = await self.releases.find(series, query)
                    if found:
                        break
                taken = await self._take(series, found)
            except ServiceError as exc:
                self._could_not(series_id, exc)
                return
            waiting = [] if taken else self._left_for_the_person(series_id, found)
            self.store.save_release_search(series_id, {"count": len(waiting), "chapters": len(wanted)} if waiting else None, searched=True)
            if not taken:
                self._tell(series, len(waiting))

    async def look_at_new(self) -> None:
        """Ask once for the newest releases of all indexers, and compare them with every series."""
        async with self._lock:
            waiting = [
                series
                for series in self.store.list_series()
                if self._allows(series) and len(self.wanted(int(series["id"]))) >= self.fewest
            ]
            prowlarr = self.releases.prowlarr()
            if self.mode == "never" or not waiting or not prowlarr:
                return
            try:
                answers = await prowlarr.search("")
            except ServiceError as exc:
                self._could_not(None, exc)
                return
            for series in waiting:
                try:
                    await self._take(series, await self.releases.match(series, str(series["title"]), answers))
                except ServiceError as exc:
                    self._could_not(int(series["id"]), exc)

    def _could_not(self, series_id: int | None, exc: ServiceError) -> None:
        self.store.add_event_once(series_id, "warning", f"Could not look for releases: {exc}")

    def _tell(self, series: dict[str, Any], waiting: int) -> None:
        if waiting:
            count = "1 release, but it is not certain" if waiting == 1 else f"{waiting} releases, but none is certain"
            message = f"Found {count}."
            if self.mode == "backlogs":
                message += f" The chapters come from {url_site(series['source_url'])}."
        else:
            message = "No fitting releases found. Sakurarr looks again in a week."
        self.store.add_event(int(series["id"]), None, "info", message)

    # ---------- choosing ----------

    def _is_certain(self, found: Found) -> bool:
        """Whether its name is certain and it can be expected to finish."""
        release = found.release
        most = self.setting("release_most_gb")
        size = int(release.get("size") or 0)
        fits = most == "none" or 0 < size <= int(most) * 1024**3
        has_seeders = release.get("protocol") != "torrent" or int(release.get("seeders") or 0) >= FEWEST_SEEDERS
        return found.contents.state == "sure" and fits and has_seeders

    def _is_worth_it(self, found: Found, wanted: set[str]) -> bool:
        brings = len(wanted & set(found.contents.chapters))
        # In a big backlog, a release that is mostly chapters you have is a waste.
        return brings >= self.fewest and (self.mode != "backlogs" or 2 * brings >= len(found.contents.chapters))

    def _candidates(self, series_id: int, found: list[Found]) -> list[Found]:
        refused = self.store.refused_releases(series_id)
        return [item for item in found if str(item.release["title"]).casefold() not in refused]

    def _left_for_the_person(self, series_id: int, found: list[Found]) -> list[Found]:
        """Releases that could help, but not without somebody looking at them."""
        wanted = self.wanted(series_id)
        return [
            item
            for item in self._candidates(series_id, found)
            if is_alive(item.release)
            and (
                item.contents.state == "unsure" and item.contents.reason != OTHER_SERIES and self._may_help(item, wanted)
                or item.contents.state == "sure" and not self._is_certain(item) and self._is_worth_it(item, wanted)
            )
        ]

    def _may_help(self, found: Found, wanted: set[str]) -> bool:
        """Without known chapters anything is possible. With some, one of them has to be missing."""
        known = set(found.contents.chapters)
        return not known or found.contents.reason == NOT_KNOWN_YET or bool(known & wanted)

    async def _take(self, series: dict[str, Any], found: list[Found]) -> int:
        """Download the best certain releases until the rest is not worth another one."""
        series_id = int(series["id"])
        candidates = [item for item in self._candidates(series_id, found) if self._is_certain(item)]
        taken = 0
        while taken < MOST_AT_ONCE:
            wanted = self.wanted(series_id)
            fitting = [item for item in candidates if self._is_worth_it(item, wanted)]
            if not fitting:
                break
            best = max(fitting, key=lambda item: self._order(item, wanted))
            candidates.remove(best)
            if any(item["automatic"] and item["state"] == "failed" for item in self.store.list_releases()):
                raise ServiceError("a download that could not be imported is still in the queue. Try it again or remove it first.")
            client = self.releases.client(str(best.release["protocol"]))
            if client:
                # Nothing may be downloaded that cannot be imported afterwards.
                await test_client(client, self.releases.folder_map)
            brings = len(wanted & set(best.contents.chapters))
            try:
                await self.releases.start(series, best, fill_rest=False, automatic=True)
            except ServiceError as exc:
                # This release does not work, but another one may.
                self.store.refuse_release(series_id, str(best.release["title"]))
                self.store.add_event(series_id, None, "warning", f"Could not download {best.release['title']}: {exc}")
                continue
            taken += 1
            self.store.add_event(
                series_id, None, "info", f"Downloaded by itself: {best.release['title']}. It fills {brings} of {len(wanted)} missing chapters."
            )
        return taken

    def _order(self, found: Found, wanted: set[str]) -> tuple[int, int, int]:
        release = found.release
        return len(wanted & set(found.contents.chapters)), int(release.get("seeders") or 0), -int(release.get("size") or 0)
