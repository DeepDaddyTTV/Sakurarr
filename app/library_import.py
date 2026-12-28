"""Keeps Library import up to date: folders that are not in the library, their matches, and imports."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from time import monotonic
from typing import Any

from . import catalog, scraper
from .downloader import MangaDownloader
from .library_folders import FolderScan, chapters_in_names, find_comic_folders, is_special_edition, title_from_folder
from .store import Store, canonical_chapter_key

CHECK_HOURS = {"hourly": 1, "6h": 6, "daily": 24}
# Automatic checks search again for folders without a match this often.
SEARCH_AGAIN = timedelta(days=1)
CANDIDATES = 6
# This much of a folder must be on the site's list before a match is certain.
CERTAIN_SHARE = 0.9
FEW_FOLDERS = 5


class LibraryImport:
    def __init__(
        self,
        store: Store,
        downloader: MangaDownloader,
        *,
        roots: list[Path],
        work_dir: Path,
        provider: Callable[[], str],
        on_imported: Callable[[int], None],
        search_delay: float = catalog.TITLE_LOOKUP_DELAY,
    ) -> None:
        self.store = store
        self.downloader = downloader
        self.roots = [path.expanduser().resolve() for path in roots]
        self.work_dir = work_dir
        self.provider = provider
        self.on_imported = on_imported
        self.search_delay = search_delay
        self.checking = False
        self.queue: list[dict[str, Any]] = []
        self.stopping = False
        self._searching = False
        self._importing = False
        # Chapter lists already fetched for a source, so choosing a match is quick.
        self._listed: dict[str, list[str]] = {}

    # ---------- checking the folders ----------

    def is_due(self, now: datetime) -> bool:
        hours = CHECK_HOURS.get(self.store.get_setting("folder_check") or "6h")
        if hours is None or self.checking:
            return False
        try:
            last = datetime.fromisoformat(self.store.get_setting("last_folder_check") or "")
        except ValueError:
            return True
        return now - last >= timedelta(hours=hours)

    async def check(self, *, search_again: bool = False) -> None:
        """Compare the folders on disk with the library. Files are opened only when they are new."""
        if self.checking:
            return
        self.checking = True
        try:
            scan = await asyncio.to_thread(find_comic_folders, self.roots, [self.work_dir])
            offline = await asyncio.to_thread(self._offline_folders, scan)
            self._report_offline(offline)
            await asyncio.to_thread(self._update_found, scan, offline, search_again)
            for series in self.store.list_series():
                series_id = int(series["id"])
                if series_id != self.reading and await asyncio.to_thread(self._has_changed, series, offline):
                    await self.downloader.check_files(series_id)
            self.store.set_setting("last_folder_check", datetime.now(timezone.utc).isoformat(timespec="seconds"))
        finally:
            self.checking = False
        await self.search()

    def _offline_folders(self, scan: FolderScan) -> list[Path]:
        """Folders that could not be read, or are empty although files are known to be in them."""
        known = [Path(str(item["cbz_path"])) for item in self.store.downloaded_files()]
        known += [Path(item["path"]) for item in self.store.list_found_folders()]
        return scan.unreadable + [
            root for root in scan.empty_roots if any(root in path.parents for path in known)
        ]

    def _report_offline(self, offline: list[Path]) -> None:
        before = set((self.store.get_setting("offline_folders") or "").split("\n"))
        for folder in offline:
            if str(folder) not in before:
                self.store.add_event(
                    None,
                    None,
                    "warning",
                    f"{folder} could not be read. The drive may be offline, so nothing was changed.",
                )
        self.store.set_setting("offline_folders", "\n".join(str(folder) for folder in offline))

    def _series_folders(self) -> set[Path]:
        folders: set[Path] = set()
        for series in self.store.list_series():
            try:
                folders.add(self.downloader.series_folder(series))
            except (OSError, ValueError):
                continue
        folders |= {Path(str(item["cbz_path"])).parent for item in self.store.downloaded_files()}
        return folders - set(self.roots)

    def _update_found(self, scan: FolderScan, offline: list[Path], search_again: bool) -> None:
        owned = self._series_folders()
        known = {item["path"]: item for item in self.store.list_found_folders()}
        retry_before = (datetime.now(timezone.utc) - SEARCH_AGAIN).isoformat(timespec="seconds")
        present: set[str] = set()
        added: list[tuple[str, int]] = []
        for folder, names in scan.folders.items():
            # Folders inside a series' folder, such as "Extras", belong to that series.
            if folder in owned or owned & set(folder.parents) & scan.folders.keys():
                continue
            path, title = str(folder), title_from_folder(folder)
            present.add(path)
            numbers = list(chapters_in_names(names, [title, folder.name], []))
            self.store.save_found_folder(path, title, len(names), numbers)
            before = known.get(path)
            if before is None:
                added.append((path, len(names)))
            elif before["state"] == "certain" and is_special_edition(folder):
                self.store.set_found_match(path, "uncertain", None)
            elif before["state"] == "none" and (search_again or str(before["searched_at"] or "") < retry_before):
                self.store.set_found_match(path, "searching", None)
            elif before["match"] and before["file_count"] != len(names):
                self._recount(path, before)
        gone = [
            path
            for path in known
            if path not in present and not any(folder == Path(path) or folder in Path(path).parents for folder in offline)
        ]
        self.store.forget_found_folders(gone)
        if len(added) > FEW_FOLDERS:
            self.store.add_event(
                None, None, "info", f"{len(added):,} new folders found. They are waiting in Library import."
            )
            return
        for path, count in added:
            files = "1 file" if count == 1 else f"{count:,} files"
            self.store.add_event(
                None, None, "info", f"New folder found: {path}, {files}. It is waiting in Library import."
            )

    def _recount(self, path: str, found: dict[str, Any]) -> None:
        match = found["match"]
        listed = self._listed.get(match["source_url"])
        if listed is None:
            self.store.set_found_match(path, "searching", None)
            return
        self.store.set_found_match(path, found["state"], {**match, **self._compare(path, match["title"], listed)})

    def _has_changed(self, series: dict[str, Any], offline: list[Path]) -> bool:
        """Compare file names only, which stays quick on a network drive."""
        series_id = int(series["id"])
        try:
            folder = self.downloader.series_folder(series)
        except (OSError, ValueError):
            return False
        recorded = [Path(str(item["cbz_path"])) for item in self.store.downloaded_files() if item["series_id"] == series_id]
        names: dict[Path, set[str]] = {}
        for place in {folder, *(path.parent for path in recorded)}:
            if any(root == place or root in place.parents for root in offline):
                return False
            try:
                names[place] = {item.name for item in place.iterdir()}
            except (FileNotFoundError, NotADirectoryError):
                names[place] = set()
            except OSError:
                return False
        if any(path.name not in names[path.parent] for path in recorded):
            return True
        if self.downloader.folder_is_shared(series_id, folder):
            return False
        everywhere = self.store.recorded_paths()
        unlinked = {
            str(folder / name)
            for name in names[folder]
            if name.lower().endswith(".cbz")
            and not name.startswith(".")
            and str(folder / name).casefold() not in everywhere
            and not (folder / name).is_symlink()
        }
        return unlinked != {item["path"] for item in self.store.list_loose_files(series_id)}

    # ---------- matching folders to series ----------

    async def search(self) -> None:
        """Search for every folder that has no match yet, slowly enough for the catalogs."""
        if self._searching:
            return
        self._searching = True
        try:
            tried: set[str] = set()
            while True:
                waiting = [
                    item
                    for item in self.store.list_found_folders()
                    if item["state"] == "searching" and not item["hidden"] and item["path"] not in tried
                ]
                if not waiting:
                    break
                if tried:
                    await asyncio.sleep(self.search_delay)
                tried.add(waiting[0]["path"])
                await self._search_folder(waiting[0])
        finally:
            self._searching = False
        if self.store.get_setting("new_folder_action") == "import":
            certain = [
                item["path"]
                for item in self.store.list_found_folders()
                if item["state"] == "certain" and not item["hidden"]
            ]
            self.add_to_queue([{"path": path, "monitor": "all"} for path in certain], download=False)
            await self.run_queue()

    async def _search_folder(self, found: dict[str, Any]) -> None:
        path = found["path"]
        try:
            results = await catalog.discover(found["title"], self.provider(), self.store.list_series())
        except Exception:  # noqa: BLE001 - tried again at a later check
            results = []
        candidates = [candidate_from(result) for result in results if result["sources"]][:CANDIDATES]
        exact = [candidate for candidate in candidates if candidate["exact"]]
        match = None
        state = "uncertain" if candidates else "none"
        if len(exact) == 1 and not exact[0]["library_id"]:
            match = await self.count_chapters(path, exact[0])
            numbers = len(found["numbers"])
            if numbers and match["have"] >= numbers * CERTAIN_SHARE and not is_special_edition(Path(path)):
                state = "certain"
            candidates[candidates.index(exact[0])] = match
        current = self.store.get_found_folder(path)
        # A person may have chosen a match while this search was running.
        if current and current["state"] == "searching":
            self.store.set_found_match(path, state, match if state == "certain" else None, candidates)

    async def count_chapters(self, path: str, candidate: dict[str, Any]) -> dict[str, Any]:
        """Ask a match's sites for their chapters, and count how many the folder has."""
        best = {**candidate, "have": 0, "total": None, "error": "None of its sites answered."}
        for source in candidate["sources"][:3]:
            listed = await self._chapters_of(source["url"])
            if not listed:
                continue
            counted = await asyncio.to_thread(self._compare, path, candidate["title"], listed)
            if best["total"] is None or counted["have"] > best["have"]:
                best = {
                    **candidate,
                    **counted,
                    "source_url": source["url"],
                    "site_name": source["site_name"],
                    "error": "",
                }
            if counted["have"] == counted["numbered"]:
                break
        return best

    async def _chapters_of(self, url: str) -> list[str]:
        if url not in self._listed:
            try:
                _, chapters = await scraper.discover_chapters(url, request_delay=self.downloader.request_delay)
            except Exception:  # noqa: BLE001 - another site may still answer
                return []
            self._listed[url] = [str(chapter["chapter_key"]) for chapter in chapters]
        return self._listed[url]

    def _compare(self, path: str, title: str, listed: list[str]) -> dict[str, Any]:
        folder = Path(path)
        try:
            names = [item.name for item in folder.iterdir() if item.suffix.lower() == ".cbz"]
        except OSError:
            names = []
        numbers = {canonical_chapter_key(key) for key in listed}
        held = chapters_in_names(names, [title, title_from_folder(folder), folder.name], numbers)
        have = len(numbers & set(held))
        return {"have": have, "total": len(numbers), "numbered": len(held), "files": len(names)}

    async def find_candidates(self, query: str) -> list[dict[str, Any]]:
        results = await catalog.discover(query, self.provider(), self.store.list_series())
        return [candidate_from(result) for result in results if result["sources"]][:CANDIDATES]

    async def count_candidate(self, path: str, index: int) -> dict[str, Any]:
        found = self.store.get_found_folder(path)
        if not found or not 0 <= index < len(found["candidates"]):
            raise ValueError("This list has changed. Open the folder again.")
        candidate = found["candidates"][index]
        if candidate["total"] is not None:
            return candidate
        counted = await self.count_chapters(path, candidate)
        current = self.store.get_found_folder(path)
        if current and index < len(current["candidates"]) and current["candidates"][index]["sources"] == candidate["sources"]:
            current["candidates"][index] = counted
            self.store.set_found_candidates(path, current["candidates"])
        return counted

    async def choose(self, path: str, index: int) -> None:
        """Use the match a person picked, even if not all files fit."""
        match = await self.count_candidate(path, index)
        if match["library_id"]:
            raise ValueError(f"{match['title']} is already in your library.")
        self.store.set_found_match(path, "chosen", match)

    # ---------- importing ----------

    def add_to_queue(self, choices: list[dict[str, str]], *, download: bool) -> int:
        """Line up folders. A match without a source only imports the files."""
        if not self._importing:
            self.queue = []
            self.stopping = False
        waiting = {item["path"] for item in self.queue if item["state"] in {"waiting", "reading"}}
        added = 0
        for choice in choices:
            found = self.store.get_found_folder(choice["path"])
            local = choice["monitor"] == "local"
            if not found or found["path"] in waiting or not (found["match"] or local):
                continue
            match = None if local else found["match"]
            self.queue.append(
                {
                    "path": found["path"],
                    "title": match["title"] if match else found["title"],
                    "cover_image_url": match["cover_image_url"] if match else "",
                    "files": found["file_count"],
                    "read": 0,
                    "state": "waiting",
                    "detail": "",
                    "series_id": None,
                    "seconds_left": None,
                    "match": match,
                    "monitor": choice["monitor"],
                    "download": download,
                }
            )
            added += 1
        return added

    async def run_queue(self) -> None:
        if self._importing:
            return
        self._importing = True
        try:
            while not self.stopping:
                item = next((item for item in self.queue if item["state"] == "waiting"), None)
                if not item:
                    break
                try:
                    await self._import_folder(item)
                except Exception as exc:  # noqa: BLE001 - the next folder can still be imported
                    self._undo(item, str(exc) or type(exc).__name__)
        finally:
            for item in self.queue:
                if item["state"] == "waiting":
                    item["state"] = "stopped"
            self._importing = False

    @property
    def reading(self) -> int:
        """The series whose files are being read, or 0."""
        return next((item["series_id"] or 0 for item in self.queue if item["state"] == "reading"), 0)

    @property
    def importing(self) -> bool:
        return self._importing

    def _undo(self, item: dict[str, Any], reason: str) -> None:
        if item["series_id"]:
            self.store.delete_series(item["series_id"])
        item.update(state="failed", detail=reason, series_id=None, seconds_left=None)
        self.store.add_event(None, None, "error", f"{item['title']} was not imported: {reason}")

    async def _import_folder(self, item: dict[str, Any]) -> None:
        folder, match = Path(item["path"]), item["match"]
        if not await asyncio.to_thread(folder.is_dir):
            raise ValueError("The folder is no longer there.")
        if folder in await asyncio.to_thread(self._series_folders):
            raise ValueError("The folder already belongs to a series in your library.")
        item["state"] = "reading"
        metadata = (match or {}).get("metadata") or {}
        series = self.store.create_series(
            {
                "title": item["title"][:120],
                "source_url": match["source_url"] if match else "",
                "backup_source_urls": [
                    source["url"] for source in match["sources"] if source["url"] != match["source_url"]
                ][:8]
                if match
                else [],
                "folder": str(folder),
                "check_interval_minutes": 1440,
                # Monitoring starts once every file is read, so nothing is downloaded twice.
                "enabled": False,
                "backfill_existing": item["monitor"] == "all",
                "metadata_provider": self.provider(),
                "local_only": match is None,
                **metadata,
            }
        )
        series_id = item["series_id"] = int(series["id"])
        started = monotonic()

        def on_read(done: int, total: int) -> None:
            item["read"], item["files"] = done, total
            if done:
                item["seconds_left"] = round((monotonic() - started) / done * (total - done))

        if match:
            await self.downloader.check_series(series_id, force_download=False, queue_found=False, on_read=on_read)
        else:
            await self.downloader.check_files(series_id, on_read=on_read)
        series = self.store.get_series(series_id)
        if not series:
            raise ValueError("The series was deleted while its files were being read.")
        if series["last_error"]:
            raise ValueError(f"Its source could not be read. {series['last_error']}")
        linked = int(series["downloaded_count"])
        if not match and not linked:
            raise ValueError("No file has a clear chapter number in its name.")
        self.store.monitor_downloaded(series_id)
        if item["monitor"] == "all" and not item["download"]:
            self.store.leave_out_missing(series_id)
        if match and item["monitor"] != "none":
            self.store.set_series_enabled(series_id, True)
        if item["download"]:
            self.store.queue_newly_monitored(series_id)
        self.store.forget_found_folders([item["path"]])
        left = int(series["loose_file_count"])
        missing = int(series["chapter_count"]) - linked if match else 0
        item.update(state="imported", seconds_left=None, linked=linked, missing=missing, left=left)
        files = "1 file" if linked == 1 else f"{linked:,} files"
        self.store.add_event(series_id, None, "info", f"Imported {folder}: {files} linked.")
        self.on_imported(series_id)

    def progress(self) -> dict[str, Any] | None:
        if not self.queue:
            return None
        hidden = {"match", "monitor", "download"}
        return {
            "running": self._importing,
            "stopping": self.stopping,
            "items": [{key: value for key, value in item.items() if key not in hidden} for item in self.queue],
        }


def candidate_from(result: dict[str, Any]) -> dict[str, Any]:
    source = result["sources"][0]
    return {
        **{key: result[key] for key in ("title", "type", "status", "cover_image_url", "sources", "metadata", "exact")},
        "library_id": result["library_id"],
        "source_url": source["url"],
        "site_name": source["site_name"],
        "have": None,
        "total": None,
    }
