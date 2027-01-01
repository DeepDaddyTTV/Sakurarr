"""Torrents and Usenet downloads: finds releases, follows their downloads and imports the files."""

from __future__ import annotations

import asyncio
import os
import shutil
from collections.abc import Callable, Coroutine, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from typing import Any
from uuid import uuid4

from . import scraper
from .canonical_identity import canonical_chapter, comic_info
from .downloader import MangaDownloader, describe_link, package_cbz, prepare_staging_dir, safe_component
from .library_folders import UNFINISHED, extra_name
from .missing_files import is_on_disk
from .release_clients import (
    CATEGORY,
    ClientDownload,
    Prowlarr,
    QBittorrent,
    ReleaseFile,
    Sabnzbd,
    ServiceError,
    can_open,
    is_absolute,
    local_folder,
    size_label,
    torrent_files,
)
from .release_files import (
    ARCHIVES,
    Comic,
    FilePlan,
    UnreadableComic,
    apply_choice,
    describe_plan,
    find_comics,
    has_seasons,
    is_page,
    plan_file,
)
from .release_names import ReleaseContents, VolumeMap, chapters_by_page, complete_volumes, describe_range, read_release
from .store import Store, canonical_chapter_key
from .volume_lists import VolumeLists

POLL_SECONDS = 5
SLOWEST_POLL_SECONDS = 60
# A download that was just handed over, or moves to the history, can be out of sight briefly.
LOOKS_BEFORE_GONE = 4
KEEP_SEARCHES = 20
KEEP_SEARCH_SECONDS = 3600
KINDS = {"torrent": "Torrent", "usenet": "Usenet"}
# Files that come with a Usenet download and are worth nothing without it.
LEFTOVERS = {".nfo", ".sfv", ".par2", ".srr", ".txt", ".url", ".nzb", ".jpg", ".jpeg", ".png"}
DISCARDED = "Its download was removed from the queue."
# An automatic download that gets nowhere for this long makes room for another way.
STALLED_SECONDS = 24 * 3600
# Time in which Sakurarr was not looking does not count.
LONGEST_LOOK_SECONDS = 2 * SLOWEST_POLL_SECONDS
NOT_KNOWN_YET = "the chapters in these volumes are not known yet"
MISSING_STATUSES = {"pending", "failed", "skipped"}


@dataclass
class Found:
    """One search result. Its download address holds an API key, so it stays on the server."""

    release: dict[str, Any]
    contents: ReleaseContents
    file: ReleaseFile | None = None


@dataclass
class Search:
    series_id: int
    found: list[Found]
    made_at: float = field(default_factory=monotonic)


@dataclass
class Known:
    """What the names and files of a series are compared with."""

    titles: list[str]
    chapters: list[str]
    volumes: VolumeMap


class Releases:
    def __init__(
        self,
        store: Store,
        downloader: MangaDownloader,
        *,
        run_in_background: Callable[[Coroutine[Any, Any, None]], None],
        schedule_download: Callable[[int], None],
        folder_map: list[tuple[str, str]] | None = None,
    ) -> None:
        self.store, self.downloader = store, downloader
        self.run_in_background, self.schedule_download = run_in_background, schedule_download
        self.folder_map = folder_map or []
        self.volume_lists = VolumeLists()
        self._searches: dict[str, Search] = {}
        self._clients: dict[tuple[str, ...], Any] = {}
        self._importing: set[int] = set()
        self._import_lock = asyncio.Lock()
        self._following = False
        self._look_again = asyncio.Event()
        self._out_of_sight: dict[int, int] = {}
        self._looked_at: dict[int, float] = {}

    # ---------- the services ----------

    def _settings(self, *names: str) -> tuple[str, ...]:
        return tuple(self.store.get_setting(name) or "" for name in names)

    def prowlarr(self) -> Prowlarr | None:
        url, key = self._settings("prowlarr_url", "prowlarr_key")
        return Prowlarr(url, key) if url else None

    def client(self, protocol: str) -> QBittorrent | Sabnzbd | None:
        if protocol == "torrent":
            names = ("qbittorrent_url", "qbittorrent_username", "qbittorrent_password")
        else:
            names = ("sabnzbd_url", "sabnzbd_key")
        values = self._settings(*names)
        if not values[0]:
            return None
        # Kept, so that qBittorrent is not asked to sign in every few seconds.
        client = QBittorrent(*values, self.folder_map) if protocol == "torrent" else Sabnzbd(*values)
        return self._clients.setdefault((protocol, *values), client)

    def is_ready(self) -> bool:
        return bool(self.prowlarr() and (self.client("torrent") or self.client("usenet")))

    # ---------- searching ----------

    async def _know(self, series: dict[str, Any]) -> Known:
        chapters = [canonical_chapter_key(item["chapter_key"]) for item in self.store.list_chapters(int(series["id"]))]
        listed = await self.volume_lists.get(series)
        titles = [str(series["title"]), str(series.get("metadata_title") or ""), *listed.titles]
        # Volumes count on where a series that starts over every season does not.
        volumes = {} if has_seasons(chapters) else complete_volumes(listed.volumes, chapters)
        return Known(list(dict.fromkeys(filter(None, titles))), chapters, volumes)

    def _missing(self, series_id: int) -> set[str]:
        """Chapters the person wants and has no file for, unless another release brings them."""
        reserved = self.store.reserved_chapters().get(series_id, set())
        return {
            canonical_chapter_key(item["chapter_key"])
            for item in self.store.list_chapters(series_id)
            if item["monitored"] and item["status"] in MISSING_STATUSES
        } - reserved

    async def search(self, series: dict[str, Any], query: str) -> dict[str, Any]:
        prowlarr = self.prowlarr()
        if not prowlarr:
            raise ServiceError("Add Prowlarr in Settings first.")
        query = " ".join(query.split()) or str(series["title"])
        known, answers = await asyncio.gather(self._know(series), prowlarr.search(query))
        missing = self._missing(int(series["id"]))
        ranked = sorted(self._read(answers, known, query), key=lambda item: by_use(item, missing))
        # The person is looking now, so the series page need not ask them to.
        self.store.save_release_search(int(series["id"]), None)
        search_id = uuid4().hex
        self._forget_old_searches()
        self._searches[search_id] = Search(int(series["id"]), ranked)
        results = [describe_found(index, item, missing) for index, item in enumerate(ranked)]
        if results and results[0]["action"] == "download" and results[0]["fills"]:
            results[0]["best"] = True
        return {
            "id": search_id,
            "query": query,
            "missing": len(missing),
            "results": results,
            "other_results": len(answers) - len(results),
        }

    async def find(self, series: dict[str, Any], query: str) -> list[Found]:
        """Search without a person who looks at the results."""
        prowlarr = self.prowlarr()
        if not prowlarr:
            raise ServiceError("Add Prowlarr in Settings first.")
        return await self.match(series, query, await prowlarr.search(query))

    async def match(self, series: dict[str, Any], query: str, answers: list[dict[str, Any]]) -> list[Found]:
        """The releases that are about a series."""
        return self._read(answers, await self._know(series), query)

    def _read(self, answers: list[dict[str, Any]], known: Known, query: str) -> list[Found]:
        found: dict[tuple[str, str, int], Found] = {}
        for release in answers:
            protocol, title = str(release.get("protocol") or ""), str(release.get("title") or "")
            if protocol not in KINDS or not title or not self.client(protocol):
                continue
            contents = read_name(title, known, query)
            if contents:
                key = (title.casefold(), str(release.get("indexer")), int(release.get("size") or 0))
                found.setdefault(key, Found(release, contents))
        return list(found.values())

    def _forget_old_searches(self) -> None:
        fresh = [(key, item) for key, item in self._searches.items() if monotonic() - item.made_at < KEEP_SEARCH_SECONDS]
        self._searches = dict(fresh[-(KEEP_SEARCHES - 1) :])

    def _result(self, series_id: int, search_id: str, index: int) -> Found:
        search = self._searches.get(search_id)
        if not search or search.series_id != series_id or not 0 <= index < len(search.found):
            raise ServiceError("This search is too old. Search again.")
        return search.found[index]

    async def _fetch(self, found: Found) -> ReleaseFile:
        prowlarr = self.prowlarr()
        if not prowlarr:
            raise ServiceError("Add Prowlarr in Settings first.")
        if found.file is None:
            found.file = await prowlarr.fetch(found.release)
        return found.file

    async def check_files(self, series: dict[str, Any], search_id: str, index: int) -> dict[str, Any]:
        """List the files of a torrent before anything is downloaded."""
        found = self._result(int(series["id"]), search_id, index)
        file = await self._fetch(found)
        if file.magnet:
            return {"files": [], "note": "This torrent gives its file list only once the download has started."}
        known = await self._know(series)
        files = []
        for name in torrent_files(file.content):
            path = Path(name)
            if path.suffix.lower() not in ARCHIVES:
                continue
            contents = read_name(path.stem, known, str(found.release.get("title") or ""))
            chapters = describe_range("Chapter", contents.chapters) if contents else ""
            files.append({"name": path.name, "holds": chapters or (contents.label if contents else "") or "Not known"})
        return {"files": files, "note": "" if files else "This torrent has no CBZ, ZIP or CBR files."}

    async def grab(self, series: dict[str, Any], search_id: str, index: int, fill_rest: bool) -> dict[str, Any]:
        """Download the release a person chose."""
        found = self._result(int(series["id"]), search_id, index)
        if found.contents.state == "unusable":
            raise ServiceError("This release cannot be used.")
        return await self.start(series, found, fill_rest=fill_rest)

    async def start(self, series: dict[str, Any], found: Found, *, fill_rest: bool, automatic: bool = False) -> dict[str, Any]:
        """Hand a release to its download client, and leave its chapters to it."""
        series_id = int(series["id"])
        title, protocol = str(found.release["title"]), str(found.release["protocol"])
        client = self.client(protocol)
        if not client:
            raise ServiceError("Add a download client for this release in Settings first.")
        file = await self._fetch(found)
        client_id = await client.add(file, title)
        if any(item["client_id"] == client_id for item in self.store.list_releases()):
            raise ServiceError("This release is already in the queue.")
        listed = {canonical_chapter_key(item["chapter_key"]) for item in self.store.list_chapters(series_id)}
        contents = found.contents
        if not self.store.get_series(series_id):
            raise ServiceError("This series was deleted meanwhile.")
        release = self.store.add_release(
            series_id,
            {
                "title": title,
                "label": contents.label or "Chapters not known yet",
                "protocol": protocol,
                "indexer": str(found.release.get("indexer") or ""),
                "client_id": client_id,
                "size": int(found.release.get("size") or 0),
                "chapters": [key for key in contents.chapters if key in listed],
                "fill_rest": fill_rest and not series.get("local_only"),
                "confirm": contents.state == "unsure" and contents.reason != NOT_KNOWN_YET,
                "automatic": automatic,
            },
        )
        self.store.reserve_chapters(series_id, release["chapters"])
        if not automatic:
            self.store.add_event(series_id, None, "info", f"Sent {title} to {client.name}.")
        # Without a known content, the rest is only known after the import.
        if release["fill_rest"] and contents.state == "sure":
            self._queue_rest(series_id)
        self.wake()
        return release

    def _queue_rest(self, series_id: int) -> None:
        queued = self.store.mark_missing_pending(series_id)
        if queued:
            self.store.add_event(series_id, None, "info", f"Queued {queued} missing chapter(s).")
            self.schedule_download(series_id)

    # ---------- the queue ----------

    def queue(self, *, without: Iterable[int] = ()) -> list[dict[str, Any]]:
        rows = []
        for release in self.store.list_releases(without=without):
            client = QBittorrent if release["protocol"] == "torrent" else Sabnzbd
            count = len(release["chapters"])
            rows.append(
                {
                    **{name: release[name] for name in ("id", "series_id", "series_title", "title", "label", "state", "progress", "note", "indexer", "created_at")},
                    "count": "" if not count else "1 chapter" if count == 1 else f"{count} chapters",
                    "client": client.name,
                }
            )
        return rows

    async def discard(self, release_id: int) -> str:
        """Take a release out of the queue and delete its download. Returns a warning, or nothing."""
        release = self.store.get_release(release_id)
        if not release:
            return ""
        if release_id in self._importing:
            raise ServiceError("This download is being imported. Try again when it is done.")
        self.store.delete_release(release_id)
        if release["automatic"]:
            self.store.refuse_release(int(release["series_id"]), release["title"])
        self._give_back(release, DISCARDED, to_sites=False)
        self.store.add_event(int(release["series_id"]), None, "info", f"Removed {release['title']} from the queue.")
        return await self._delete_download(release)

    async def _delete_download(self, release: dict[str, Any]) -> str:
        client = self.client(release["protocol"])
        try:
            if client:
                await client.remove(release["client_id"])
                return ""
            reason = "Its download client is no longer in Settings."
        except ServiceError as exc:
            reason = str(exc)
        warning = f"The files of {release['title']} are still there. {reason}"
        self.store.add_event(int(release["series_id"]), None, "warning", warning)
        return warning

    async def series_deleted(self, releases: list[dict[str, Any]]) -> None:
        for release in releases:
            await self._delete_download(release)

    def _give_back(self, release: dict[str, Any], reason: str, *, to_sites: bool = True) -> None:
        """List a release's chapters as missing again, except those another release brings.

        Nobody chose an automatic release, so its chapters go on to the sites they came from.
        """
        others = {
            key
            for item in self.store.list_releases()
            if item["series_id"] == release["series_id"] and item["id"] != release["id"] and item["state"] != "failed"
            for key in item["chapters"]
        }
        series_id = int(release["series_id"])
        to_sites = to_sites and bool(release["automatic"])
        if self.store.give_back_chapters(series_id, set(release["chapters"]) - others, reason, queue=to_sites) and to_sites:
            self.schedule_download(series_id)

    def _fail(self, release: dict[str, Any], reason: str) -> None:
        if not self.store.get_release(int(release["id"])):
            return
        self.store.update_release(int(release["id"]), state="failed", note=reason)
        if release["automatic"]:
            self.store.refuse_release(int(release["series_id"]), release["title"])
        self._give_back(release, f"The download failed: {reason}")
        self.store.add_event(int(release["series_id"]), None, "error", f"{release['title']} failed: {reason}")

    async def _give_up(self, release: dict[str, Any], reason: str) -> None:
        """A download did not work out. One that Sakurarr started itself leaves the queue by itself as well."""
        if not release["automatic"]:
            self._fail(release, reason)
            return
        if self.store.delete_release(int(release["id"])):
            series_id = int(release["series_id"])
            self.store.refuse_release(series_id, release["title"])
            self.store.add_event(series_id, None, "warning", f"{release['title']} failed: {reason} Its chapters come from the sites again.")
            self._give_back(release, f"The download failed: {reason}")
            await self._delete_download(release)

    async def try_again(self, release_id: int) -> None:
        release = self.store.get_release(release_id)
        if not release or release["state"] != "failed":
            return
        client = self.client(release["protocol"])
        if not client:
            raise ServiceError("Its download client is no longer in Settings.")
        look = await client.look(release["client_id"])
        if look.state == "gone":
            raise ServiceError(f"{client.name} no longer has this download. Remove it here, then search again.")
        client_id = release["client_id"]
        if look.state == "failed":
            client_id = await client.try_again(client_id)
        self.store.update_release(release_id, state="downloading", note="", client_id=client_id)
        self.store.reserve_chapters(int(release["series_id"]), release["chapters"])
        self.wake()

    # ---------- following ----------

    def wake(self) -> None:
        """Look at the downloads now, and keep looking while there are any."""
        self._look_again.set()
        if not self._following:
            self._following = True
            self.run_in_background(self._follow())

    def recover(self) -> None:
        """Pick up after a restart, or after a backup replaced the library."""
        claimed: dict[int, set[str]] = {}
        for release in self.store.list_releases():
            if release["state"] != "failed":
                claimed.setdefault(int(release["series_id"]), set()).update(release["chapters"])
        for series_id, keys in self.store.reserved_chapters().items():
            self.store.give_back_chapters(series_id, keys - claimed.get(series_id, set()), "Its download is no longer in the queue.")
        self.wake()

    async def _follow(self) -> None:
        pause = POLL_SECONDS
        try:
            while True:
                self._look_again.clear()
                active = [
                    item
                    for item in self.store.list_releases()
                    if item["state"] in {"downloading", "importing"} and item["id"] not in self._importing
                ]
                if not active:
                    return
                answered = [await self._look(release) for release in active]
                pause = POLL_SECONDS if any(answered) else min(pause * 2, SLOWEST_POLL_SECONDS)
                try:
                    await asyncio.wait_for(self._look_again.wait(), pause)
                    pause = POLL_SECONDS
                except TimeoutError:
                    pass
        finally:
            self._following = False

    async def _look(self, release: dict[str, Any]) -> bool:
        """See how a download is doing. Returns False when its client gave no answer."""
        release_id = int(release["id"])
        client = self.client(release["protocol"])
        try:
            if not client:
                raise ServiceError("Waiting: its download client is no longer in Settings.")
            look = await client.look(release["client_id"])
            if look.state == "downloading" and release["protocol"] == "torrent" and not release["files_chosen"]:
                await self._skip_known_files(client, release)
        except ServiceError as exc:
            self.store.update_release(release_id, note=str(exc))
            return False
        if look.state == "gone":
            self._out_of_sight[release_id] = self._out_of_sight.get(release_id, 0) + 1
            if self._out_of_sight[release_id] >= LOOKS_BEFORE_GONE:
                self._out_of_sight.pop(release_id)
                await self._give_up(release, f"It was removed from {client.name}.")
            return True
        self._out_of_sight.pop(release_id, None)
        if look.state == "failed":
            await self._give_up(release, look.note)
        elif look.state == "downloading":
            if release["automatic"] and self._stands_still(release, look):
                await self._give_up(release, "It made no progress for 24 hours.")
                return True
            self.store.update_release(release_id, state="downloading", progress=look.progress, note=look.note)
        elif self.store.get_release(release_id):
            self.store.update_release(release_id, state="importing", progress=1, note="Reading the files")
            self._start(release_id, self._import(release_id, look))
        return True

    def _stands_still(self, release: dict[str, Any], look: ClientDownload) -> bool:
        """Add up the time without progress, over restarts, and say whether it is enough."""
        release_id, now = int(release["id"]), monotonic()
        passed = min(now - self._looked_at.get(release_id, now), LONGEST_LOOK_SECONDS)
        self._looked_at[release_id] = now
        # A person who paused it has a reason.
        is_moving = look.progress > release["progress"] or look.note.startswith("Paused")
        idle = 0 if is_moving else release["idle_seconds"] + passed
        self.store.update_release(release_id, idle_seconds=idle)
        return idle >= STALLED_SECONDS

    async def _skip_known_files(self, client: QBittorrent, release: dict[str, Any]) -> None:
        """Leave out files of a torrent whose chapters are all in the library already."""
        files = await client.files(release["client_id"])
        series = self.store.get_series(int(release["series_id"]))
        if not files or not series:
            # A magnet link has to find its file list first.
            return
        self.store.update_release(int(release["id"]), files_chosen=1)
        known = await self._know(series)
        have = self._on_disk(int(series["id"]))
        skip = []
        for position, item in enumerate(files):
            contents = read_name(Path(str(item["name"])).stem, known, release["title"])
            if contents and contents.state == "sure" and contents.chapters and set(contents.chapters) <= have:
                skip.append(int(item.get("index", position)))
        if skip and len(skip) < len(files):
            await client.leave_out(release["client_id"], skip)

    def _on_disk(self, series_id: int) -> set[str]:
        return {
            canonical_chapter_key(item["chapter_key"])
            for item in self.store.list_chapters(series_id)
            if item["status"] == "downloaded" and item["cbz_path"] and is_on_disk(Path(str(item["cbz_path"]))) is not False
        }

    # ---------- importing ----------

    def _start(self, release_id: int, work: Coroutine[Any, Any, None]) -> None:
        self._importing.add(release_id)

        async def run() -> None:
            release = self.store.get_release(release_id)
            try:
                async with self._import_lock:
                    await work
            except (ServiceError, UnreadableComic, ValueError) as exc:
                self._fail(release or {"id": release_id}, str(exc))
            except OSError as exc:
                self._fail(release or {"id": release_id}, f"The files could not be copied: {exc.strerror or exc}.")
            finally:
                self._importing.discard(release_id)

        self.run_in_background(run())

    def _scratch(self, release_id: int) -> Path:
        return self.downloader.work_dir / f"release-{release_id}"

    async def _import(self, release_id: int, look: ClientDownload) -> None:
        release = self.store.get_release(release_id)
        series = self.store.get_series(int(release["series_id"])) if release else None
        if not release or not series:
            return
        root = Path(local_folder(look.folder, self.folder_map))
        client = "qBittorrent" if release["protocol"] == "torrent" else "SABnzbd"
        if not look.folder or not await asyncio.to_thread(root.exists):
            raise ServiceError(
                f"Sakurarr cannot open {look.folder or 'the download'}. "
                f"{folder_advice(look.folder, client)} Then try again."
            )
        names = look.files if release["protocol"] == "torrent" else None
        known = await self._know(series)
        scratch = self._scratch(release_id)

        def read() -> list[FilePlan]:
            return [
                plan_file(path, scratch / "read", known.titles, known.chapters, known.volumes)
                for path in find_comics(root, names)
            ]

        plans = await asyncio.to_thread(read)
        if not any(plan.pages for plan in plans):
            raise ServiceError("There are no readable CBZ, ZIP or CBR files in this download.")
        unclear = sum(plan.action == "chapters" and not plan.sure for plan in plans)
        if unclear or release["confirm"]:
            files = "1 file" if len(plans) == 1 else f"{len(plans)} files"
            note = f"{unclear} of {files} not known" if unclear else "Check the chapters first"
            self.store.update_release(release_id, state="needs_you", note=note, files=[plan.as_dict() for plan in plans])
            return
        await self._import_files(release_id, plans)

    def files_to_choose(self, release_id: int) -> dict[str, Any]:
        release = self.store.get_release(release_id)
        if not release or release["state"] != "needs_you":
            raise ServiceError("This download no longer waits for you.")
        plans = [FilePlan(**item) for item in release["files"]]
        return {
            "id": release_id,
            "series_title": release["series_title"],
            "title": release["title"],
            "unclear": sum(plan.action == "chapters" and not plan.sure for plan in plans),
            "files": [
                {
                    "name": plan.name,
                    "pages": plan.pages,
                    "size_label": size_label(plan.size),
                    "action": plan.action,
                    "sure": plan.sure,
                    "note": plan.note,
                    "first": plan.chapters[0] if plan.chapters else "",
                    "last": plan.chapters[-1] if plan.chapters else "",
                }
                for plan in plans
            ],
        }

    def choose(self, release_id: int, choices: list[tuple[str, str, str]]) -> None:
        """Import a download with the chapters the person entered: (action, first, last) per file."""
        release = self.store.get_release(release_id)
        if not release or release["state"] != "needs_you":
            raise ServiceError("This download no longer waits for you.")
        plans = [FilePlan(**item) for item in release["files"]]
        if len(choices) != len(plans):
            raise ValueError("The files have changed. Open this list again.")
        known = [canonical_chapter_key(item["chapter_key"]) for item in self.store.list_chapters(int(release["series_id"]))]
        for plan, (action, first, last) in zip(plans, choices):
            if plan.pages:
                apply_choice(plan, action, first.strip(), last.strip(), known)
        taken: set[str] = set()
        for plan in plans:
            if taken & set(plan.chapters):
                raise ValueError(f"{describe_plan(plan)} overlap with another file. Give each chapter to one file.")
            taken.update(plan.chapters)
        self.store.update_release(release_id, state="importing", note="Reading the files")
        self._start(release_id, self._import_files(release_id, plans))

    async def _import_files(self, release_id: int, plans: list[FilePlan]) -> None:
        release = self.store.get_release(release_id)
        if not release:
            return
        series_id = int(release["series_id"])
        added: set[str] = set()
        extras = 0
        handled: list[Path] = []
        problems: list[str] = []
        try:
            for done, plan in enumerate(plans):
                if not self.store.get_release(release_id):
                    return
                self.store.update_release(release_id, note=f"File {done + 1} of {len(plans)}")
                if plan.action == "leave":
                    if plan.note and not plan.pages:
                        problems.append(f"{plan.name}: {plan.note}")
                    continue
                try:
                    if plan.action == "extra":
                        extras += await self._import_extra(release_id, series_id, plan)
                    elif plan.split or len(plan.chapters) == 1:
                        added |= await self._import_chapters(release_id, series_id, plan)
                    else:
                        added |= await self._import_whole(release_id, series_id, plan)
                    handled.append(Path(plan.path))
                except UnreadableComic as exc:
                    problems.append(f"{plan.name}: {exc}")
        finally:
            await asyncio.to_thread(shutil.rmtree, self._scratch(release_id), True)
        if not self.store.get_release(release_id):
            return
        if problems and not handled:
            raise ServiceError(problems[0])
        self.store.delete_release(release_id)
        self._give_back(release, "It was not in the release that was downloaded.")
        what = [f"{len(added)} chapter(s)"] if added or not extras else []
        what += [f"{extras} extra(s)"] if extras else []
        self.store.add_event(series_id, None, "info", f"Packaged {' and '.join(what)} from {release['title']}.")
        for problem in problems:
            self.store.add_event(series_id, None, "warning", f"Left out {problem}")
        await self._clean_up(release, handled, everything=len(handled) == len(plans))
        if release["fill_rest"]:
            self._queue_rest(series_id)

    def _still_wanted(self, release_id: int, series_id: int, key: str) -> dict[str, Any] | None:
        """The chapter as it is now, if this release may still give it a file."""
        if not self.store.get_release(release_id):
            return None
        for chapter in self.store.list_chapters(series_id):
            if canonical_chapter_key(chapter["chapter_key"]) == key:
                has_file = chapter["status"] == "downloaded" and is_on_disk(Path(str(chapter["cbz_path"]))) is not False
                return None if has_file or chapter["status"] == "downloading" else chapter
        return None

    def _list_new(self, series_id: int, key: str, title: str) -> None:
        """Add a chapter that is in the release and on no source's list."""
        known = {canonical_chapter_key(item["chapter_key"]) for item in self.store.list_chapters(series_id)}
        if key not in known:
            number = float(key) if key.replace(".", "", 1).isdigit() else 0.0
            chapter = {"url": f"local://{title}.cbz", "chapter_key": key, "sort_key": number, "title": title}
            self.store.upsert_chapters(series_id, [chapter], "skipped", monitor_new=True)

    async def _import_chapters(self, release_id: int, series_id: int, plan: FilePlan) -> set[str]:
        """Save each chapter in a file as a CBZ of its own."""
        added: set[str] = set()
        known = [canonical_chapter_key(item["chapter_key"]) for item in self.store.list_chapters(series_id)]
        scratch = self._scratch(release_id)

        def open_comic() -> Comic:
            return Comic(Path(plan.path), scratch / "read")

        comic = await asyncio.to_thread(open_comic)
        with comic:
            pages = chapters_by_page(comic.pages, known) if plan.split else {plan.chapters[0]: comic.pages}
            if not pages:
                raise UnreadableComic("The file changed after it was read.")
            for key, names in pages.items():
                self._list_new(series_id, key, f"Chapter {key}")
                chapter = self._still_wanted(release_id, series_id, key)
                series = self.store.get_series(series_id)
                if chapter and series and await self._save_chapter(release_id, series, chapter, key, comic, names, plan.volume):
                    added.add(key)
        return added

    async def _save_chapter(
        self, release_id: int, series: dict[str, Any], chapter: dict[str, Any], key: str, comic: Comic, names: list[str], volume: str
    ) -> bool:
        named_series = self.downloader.identities.resolve(series, self.downloader.library_roots)
        named_chapter = canonical_chapter(named_series, chapter)
        staging = self._scratch(release_id) / "pages"

        def package() -> tuple[Path, Path, int, int]:
            prepare_staging_dir(staging)
            images: list[Path] = []
            width = max(3, len(str(len(names))))
            for name in names:
                content = comic.read(name)
                extension = scraper.image_extension(content)
                if not extension:
                    raise UnreadableComic(f"{Path(name).name} is not a picture.")
                images.append(staging / f"{len(images) + 1:0{width}d}.{extension}{UNFINISHED}")
                images[-1].write_bytes(content)
            target = self.downloader._chapter_cbz_path(named_series, named_chapter, page_count=len(images))
            temporary = target.with_suffix(".cbz.tmp")
            try:
                size = package_cbz(temporary, images, comic_info(named_series, named_chapter, len(images)))
            except OSError:
                temporary.unlink(missing_ok=True)
                raise
            return target, temporary, size, len(images)

        # Downloads choose their file names under the same lock.
        async with self.downloader.save_lock:
            target, temporary, size, count = await asyncio.to_thread(package)
            # Nothing may be awaited from here on, so a delete or a download cannot slip in between.
            current = self._still_wanted(release_id, int(series["id"]), key)
            if not current or current["id"] != chapter["id"]:
                temporary.unlink(missing_ok=True)
                return False
            temporary.replace(target)
            return bool(self.store.link_files(int(series["id"]), [{**link_to(target, size, count, current), "volume": volume or None}]))

    async def _import_whole(self, release_id: int, series_id: int, plan: FilePlan) -> set[str]:
        """Put a file that cannot be split in the series folder, for all of its chapters."""
        title = str((self.store.get_series(series_id) or {}).get("title") or "Manga")
        for key in plan.chapters:
            self._list_new(series_id, key, f"Chapter {key}")
        if not any(self._still_wanted(release_id, series_id, key) for key in plan.chapters):
            return set()
        label = f"v{int(plan.volume):02d}" if plan.volume else f"{plan.chapters[0]}-{plan.chapters[-1]}"
        async with self.downloader.save_lock:
            target, size = await self._place(release_id, series_id, plan, f"{title} {label}")
            chapters = [item for key in plan.chapters if (item := self._still_wanted(release_id, series_id, key))]
            if not chapters:
                target.unlink(missing_ok=True)
                return set()
            # The size is shared out, so that the series' total stays right.
            share = max(1, size // len(chapters))
            links = [{**link_to(target, share, 0, item), "volume": plan.volume or None, "whole_volume": 1} for item in chapters]
            self.store.link_files(series_id, links)
        return {canonical_chapter_key(item["chapter_key"]) for item in chapters}

    async def _import_extra(self, release_id: int, series_id: int, plan: FilePlan) -> int:
        series = self.store.get_series(series_id) or {}
        name = extra_name(plan.name if Path(plan.path).is_file() else f"{plan.name}.cbz", [str(series.get("title") or "")])
        key = "extra-" + safe_component(name, "extra").casefold().replace(" ", "-")
        self._list_new(series_id, key, name)
        if not self._still_wanted(release_id, series_id, canonical_chapter_key(key)):
            return 0
        async with self.downloader.save_lock:
            target, size = await self._place(release_id, series_id, plan, f"{series.get('title')} {name}")
            chapter = self._still_wanted(release_id, series_id, canonical_chapter_key(key))
            if not chapter:
                target.unlink(missing_ok=True)
                return 0
            return self.store.link_files(series_id, [link_to(target, size, plan.pages, chapter)])

    async def _place(self, release_id: int, series_id: int, plan: FilePlan, name: str) -> tuple[Path, int]:
        """Bring a whole file into the series folder under a name that is still free."""
        series = self.store.get_series(series_id)
        if not series:
            raise ServiceError("The series was deleted.")
        folder = self.downloader.series_folder(self.downloader.identities.resolve(series, self.downloader.library_roots))
        source = Path(plan.path)

        def place() -> tuple[Path, int]:
            folder.mkdir(parents=True, exist_ok=True)
            stem = safe_component(name, "Volume")
            target = folder / f"{stem}.cbz"
            number = 2
            while target.exists() or self.store.chapter_file_owners(str(target)):
                target = folder / f"{stem} ({number}).cbz"
                number += 1
            temporary = target.with_suffix(".cbz.tmp")
            temporary.unlink(missing_ok=True)
            try:
                if source.suffix.lower() in {".cbz", ".zip"} and source.is_file():
                    try:
                        # The same file under a second name takes no extra space while the torrent seeds.
                        os.link(source, temporary)
                    except OSError:
                        shutil.copyfile(source, temporary)
                else:
                    self._repack(release_id, source, temporary)
                temporary.replace(target)
            finally:
                temporary.unlink(missing_ok=True)
            return target, target.stat().st_size

        return await asyncio.to_thread(place)

    def _repack(self, release_id: int, source: Path, target: Path) -> None:
        staging = self._scratch(release_id) / "pages"
        prepare_staging_dir(staging)
        with Comic(source, self._scratch(release_id) / "read") as comic:
            images = []
            for position, name in enumerate(comic.pages, start=1):
                images.append(staging / f"{position:04d}{Path(name).suffix.lower()}{UNFINISHED}")
                images[-1].write_bytes(comic.read(name))
            package_cbz(target, images, b'<?xml version="1.0" encoding="utf-8"?><ComicInfo />')

    async def _clean_up(self, release: dict[str, Any], handled: list[Path], *, everything: bool) -> None:
        client = self.client(release["protocol"])
        if not client or not everything:
            return
        try:
            if release["protocol"] == "torrent":
                if self.store.get_setting("release_after") == "remove":
                    await client.remove(release["client_id"])
                return
            look = await client.look(release["client_id"])
            await client.remove(release["client_id"])
            if look.folder:
                await asyncio.to_thread(clear_download, Path(local_folder(look.folder, self.folder_map)), handled)
        except (ServiceError, OSError) as exc:
            self.store.add_event(int(release["series_id"]), None, "warning", f"Could not clear {release['title']}: {exc}")


def read_name(name: str, known: Known, query: str) -> ReleaseContents | None:
    contents = read_release(name, known.titles, known.volumes, known.chapters)
    if contents:
        return contents
    contents = read_release(name, [query], known.volumes, known.chapters)
    if contents and contents.state != "unusable":
        # Only the words that were typed match, and they can be the start of another title.
        contents.state, contents.reason = "unsure", "it may be another series"
    return contents


def is_alive(release: dict[str, Any]) -> bool:
    return release.get("protocol") != "torrent" or release.get("seeders") is None or int(release["seeders"]) > 0


def by_use(found: Found, missing: set[str]) -> tuple[Any, ...]:
    """Sort order: certain releases that fill the most, and what cannot be used last."""
    contents, release = found.contents, found.release
    order = {"sure": 0, "unsure": 1, "unusable": 3}[contents.state]
    if not is_alive(release):
        order = max(order, 2)
    fills = len(missing & set(contents.chapters))
    return order, -fills, -int(release.get("seeders") or 0), int(release.get("age") or 0), int(release.get("size") or 0)


def describe_found(index: int, found: Found, missing: set[str]) -> dict[str, Any]:
    contents, release = found.contents, found.release
    protocol = str(release["protocol"])
    if protocol == "torrent":
        seeders = release.get("seeders")
        age = "" if seeders is None else "1 seeder" if int(seeders) == 1 else f"{int(seeders)} seeders"
    else:
        days = int(release.get("age") or 0)
        age = "today" if not days else "1 day old" if days == 1 else f"{days:,} days old"
    can_download = contents.state == "sure" or contents.reason == NOT_KNOWN_YET or protocol == "usenet"
    holds = contents.label or "Not certain"
    more = describe_range("chapter", contents.chapters) if contents.volumes and contents.chapters else ""
    if contents.state != "sure":
        more = contents.reason
        if contents.state == "unusable":
            holds, _, more = contents.reason.partition(". ")
        elif contents.reason != NOT_KNOWN_YET:
            holds = "Not certain"
    return {
        "index": index,
        "title": str(release["title"]),
        "kind": KINDS[protocol],
        "indexer": str(release.get("indexer") or "an indexer"),
        "size_label": size_label(int(release.get("size") or 0)),
        "age": age,
        "holds": holds,
        "more": more,
        "fills": len(missing & set(contents.chapters)),
        "is_known": bool(contents.chapters),
        "action": "none" if contents.state == "unusable" else "download" if can_download else "check",
        "best": False,
    }


def link_to(path: Path, size: int, pages: int, chapter: dict[str, Any]) -> dict[str, Any]:
    now = datetime.now(timezone.utc).timestamp()
    return describe_link({"path": str(path), "size": size, "page_count": pages, "modified_at": now}, chapter)


def clear_download(storage: Path, handled: list[Path]) -> None:
    """Delete the imported files of a Usenet download, and its folder once nothing else is left."""
    if storage.is_file():
        # SABnzbd names the file itself when the job's folder holds only one.
        if storage.name.startswith(".") or storage.parent.name == CATEGORY:
            if storage.resolve() in handled:
                storage.unlink(missing_ok=True)
            return
        storage = storage.parent
    if not storage.is_dir() or storage.name == CATEGORY:
        return
    root = storage.resolve()
    for path in handled:
        if not path.is_relative_to(root):
            continue
        if path.is_dir():
            for item in path.iterdir():
                if item.is_file() and is_page(item.name):
                    item.unlink(missing_ok=True)
        else:
            path.unlink(missing_ok=True)
    left = list(root.rglob("*"))
    if any(not path.is_dir() and path.suffix.lower() not in LEFTOVERS for path in left):
        # Something that was not imported is still here, so the rest stays with it.
        return
    for path in sorted(left, key=lambda item: len(item.parts), reverse=True):
        if path.is_dir() and not path.is_symlink():
            path.rmdir()
        else:
            path.unlink(missing_ok=True)
    root.rmdir()


async def test_service(work: Callable[[], Coroutine[Any, Any, str]]) -> dict[str, Any]:
    """Run a connection test, and turn whatever goes wrong into a sentence."""
    try:
        return {"ok": True, "message": await work()}
    except ServiceError as exc:
        return {"ok": False, "message": str(exc)}


async def test_prowlarr(url: str, key: str) -> str:
    count = await Prowlarr(url, key).count_indexers()
    if not count:
        raise ServiceError("Connected, but no indexer has books or comics. Add one in Prowlarr.")
    return f"Connected. {'1 indexer has' if count == 1 else f'{count} indexers have'} books or comics."


def folder_advice(folder: str, client: str) -> str:
    if folder.startswith("/") or not is_absolute(folder):
        return f"Give the Sakurarr container the same downloads folder as {client} in Docker."
    return "Add the folder to the Sakurarr container in Docker, and set SAKURARR_DOWNLOAD_FOLDERS so that it knows this Windows path."


async def test_client(client: QBittorrent | Sabnzbd, folder_map: list[tuple[str, str]]) -> str:
    folder = await client.save_folder()
    here = local_folder(folder, folder_map)
    if not await asyncio.to_thread(can_open, here):
        if here != folder:
            raise ServiceError(f"Connected, but Sakurarr cannot open {here}, which stands for {folder}. Check the folder in Docker.")
        if not folder.startswith("/"):
            raise ServiceError(f"Connected, but Sakurarr cannot open {folder}. {folder_advice(folder, client.name)}")
        top = "/" + folder.strip("/").split("/")[0]
        raise ServiceError(
            f"Connected, but Sakurarr cannot open {folder}, where {client.name} saves its files. "
            f"Give the Sakurarr container the same {top} folder in Docker."
        )
    return f"Connected. Sakurarr can open {folder}{f', as {here}' if here != folder else ''}."
