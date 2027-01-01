from __future__ import annotations

import asyncio
import re
import shutil
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from time import monotonic
from typing import Any
from urllib.parse import urlparse

from . import scraper
from .canonical_identity import (
    CanonicalIdentities,
    canonical_chapter,
    comic_info,
    comic_volume_and_number,
)
from .library_folders import (
    PAGE_SUFFIXES,
    UNFINISHED,
    FileInfo,
    chapters_in_names,
    local_chapters,
    name_chapters,
    number_disagrees,
    read_comic,
)
from .missing_files import find_missing, is_on_disk
from .site_limits import SiteLimits, is_refusal, plain_duration, requested_wait
from .store import FILE_GONE, Store, canonical_chapter_key

ReadProgress = Callable[[int, int], None]
# How often a waiting queue looks for changes, such as a new source.
QUEUE_WAIT_SECONDS = 30


@dataclass
class FolderFiles:
    """What the files in a series folder that no chapter points at turned out to be."""

    links: list[dict[str, Any]] = field(default_factory=list)
    new_chapters: list[dict[str, Any]] = field(default_factory=list)
    # Nothing when the folder could not be read, so that earlier findings stay.
    loose: list[dict[str, Any]] | None = None


@dataclass
class QueueLook:
    """A series' waiting chapters, and the seconds until each site may be asked for one."""

    series: dict[str, Any]
    bulk: BulkDownload | None
    waiting: list[dict[str, Any]]
    # The site of each chapter by id, and whether the person chose it for big downloads or moved the chapter there.
    sites: dict[int, tuple[str, bool]]
    waits: dict[tuple[str, bool], float]

    def ready(self) -> list[dict[str, Any]]:
        return [chapter for chapter in self.waiting if not self.waits[self.sites[int(chapter["id"])]]]

    def site_of(self, chapter: dict[str, Any]) -> str:
        return self.sites[int(chapter["id"])][0]


class DownloadCancelled(Exception):
    pass


class ChapterRemoved(DownloadCancelled):
    pass


class RemovedFromQueue(DownloadCancelled):
    pass


# A person looks at what a site has before moving chapters to it, so its list is read once for both.
LIST_REMEMBERED_SECONDS = 10 * 60
# More chapters than this waiting for one series is a big download, which its bulk source takes.
BULK_THRESHOLD = 5


@dataclass
class BulkDownload:
    """A big download of one series, and what its bulk source has of it."""

    source_url: str
    chapter_ids: set[int] = field(default_factory=set)
    # Chapter number -> address, once the bulk source's list has been read.
    addresses: dict[str, str] | None = None
    # Chapters the bulk source could not deliver. They come from the series' own source.
    failed_ids: set[int] = field(default_factory=set)

    @property
    def site(self) -> str:
        return site_host(self.source_url)

    def takes(self, chapter: dict[str, Any]) -> bool:
        chapter_id = int(chapter["id"])
        return (
            not chapter.get("moved_url")
            and chapter_id in self.chapter_ids
            and chapter_id not in self.failed_ids
            and (self.addresses is None or canonical_chapter_key(chapter["chapter_key"]) in self.addresses)
        )


class MangaDownloader:
    def __init__(
        self,
        store: Store,
        *,
        library_roots: list[Path],
        work_dir: Path,
        request_delay: float,
        identities: CanonicalIdentities | None = None,
    ) -> None:
        self.store = store
        self.library_roots = [path.resolve() for path in library_roots if str(path).strip()]
        self.primary_library_dir = self.library_roots[0] if self.library_roots else Path("/library").resolve()
        self.work_dir = work_dir
        self.request_delay = request_delay
        self.identities = identities or CanonicalIdentities()
        # Each site has one chapter downloading at a time. Different sites do not wait for each other.
        self._site_locks: dict[str, asyncio.Lock] = {}
        # Held from choosing a file name until the file has it, so that no two chapters get the same one.
        self.save_lock = asyncio.Lock()
        self.site_limits = SiteLimits()
        # Series whose queue is waiting for a site to allow requests again.
        self._waiting_series: set[int] = set()
        # The one queue that takes turns for each series, and series asked for again meanwhile.
        self._running_queues: dict[tuple[int, int], object] = {}
        self._asked_again: set[int] = set()
        self._bulk_downloads: dict[int, BulkDownload] = {}
        self._source_lists: dict[tuple[int, str], tuple[float, dict[str, str]]] = {}
        self._cancelled_series: set[int] = set()
        # Old files last shown to the person, by series: only these may be deleted.
        self._old_files: dict[int, set[Path]] = {}
        self._removed_chapters: set[int] = set()
        # Pages saved so far for the chapter being downloaded: id -> (done, total).
        self.page_progress: dict[int, tuple[int, int]] = {}
        # Changes when a library import replaces every record, including reused ids.
        self._library_generation = 0
        for library_root in self.library_roots or [self.primary_library_dir]:
            library_root.mkdir(parents=True, exist_ok=True)
        self.work_dir.mkdir(parents=True, exist_ok=True)

    async def check_series(
        self,
        series_id: int,
        *,
        force_download: bool = True,
        requeue_keys: set[str] | None = None,
        queue_found: bool | None = None,
        on_read: ReadProgress | None = None,
    ) -> None:
        """Scan a series and queue the monitored chapters it is missing.

        ``requeue_keys`` are chapters to download again after a reset. ``queue_found``
        decides whether chapters are queued; by default only a monitored series does.
        """
        series = self.store.get_series(series_id)
        if not series:
            return
        if series.get("local_only") or not str(series.get("source_url") or "").strip():
            await self.check_files(series_id, on_read=on_read)
            self.store.add_event(series_id, None, "warning", "Scan skipped: this series has no source URL configured.")
            return
        self.store.record_check_start(series_id)
        generation = self._library_generation
        try:
            source_url, chapters, source_index, complete = await self._discover_series_chapters(series)
            if not self._is_current(series_id, generation):
                return
            if source_index == 0 and source_url != series["source_url"]:
                self.store.update_series_source(series_id, source_url)
                self.store.add_event(series_id, None, "info", "Resolved chapter URL to series page.")

            initial = not series["initialized"]
            should_queue = bool(series["enabled"]) if queue_found is None else queue_found
            # Older chapters stay unmonitored when only new ones were asked for.
            monitor_new = not initial or bool(series["backfill_existing"])
            status_for_new = "pending" if monitor_new and should_queue else "skipped"

            created = self.store.upsert_chapters(
                series_id,
                chapters,
                status_for_new,
                monitor_new=monitor_new,
                retry_failed=queue_found is not False,
            )
            await self.check_files(series_id, chapters if complete else None, on_read=on_read)
            if not self._is_current(series_id, generation):
                return
            if should_queue:
                self.store.queue_newly_monitored(series_id)
            if requeue_keys:
                requeued = [
                    item for item in created
                    if item["status"] == "skipped" and item["chapter_key"] in requeue_keys
                ]
                self.store.mark_selected_pending(series_id, [int(item["id"]) for item in requeued])
                for item in requeued:
                    item["status"] = "pending"
            if created:
                # Some new chapters may have been linked to files that were already there.
                status_now = {int(item["id"]): item["status"] for item in self.store.list_chapters(series_id)}
                statuses = [status_now.get(int(item["id"])) for item in created]
                pending_count = statuses.count("pending")
                skipped_count = statuses.count("skipped")
                on_disk = statuses.count("downloaded")
                bits = []
                if on_disk:
                    bits.append(f"{on_disk} already on disk")
                if pending_count:
                    bits.append(f"{pending_count} queued")
                if skipped_count:
                    bits.append(f"{skipped_count} indexed")
                self.store.add_event(
                    series_id,
                    None,
                    "info",
                    f"Discovered {len(created)} new chapter(s): {', '.join(bits)}.",
                )
            else:
                self.store.add_event(series_id, None, "info", "No new chapters found.")

            if initial:
                self.store.set_initialized(series_id)

            self.store.record_check_finish(series_id)
            if force_download:
                await self.download_pending(series_id)
        except Exception as exc:  # noqa: BLE001 - surfaced to the UI event log
            if not self._is_current(series_id, generation):
                return
            message = str(exc) or type(exc).__name__
            self.store.record_check_finish(series_id, message)
            self.store.add_event(series_id, None, "error", f"Check failed: {message}")
            if self.store.list_chapters(series_id):
                await self.check_files(series_id)

    async def check_files(
        self,
        series_id: int,
        listed: list[dict[str, object]] | None = None,
        *,
        on_read: ReadProgress | None = None,
    ) -> None:
        """Make a series' chapters match the files on disk and, if given, its sources' list.

        ``listed`` is the complete chapter list of the sources. Wanted chapters that are
        not on it and have no file are forgotten. Files are never deleted here.
        """
        generation = self._library_generation
        files = self.store.downloaded_files()
        gone, unsure = await asyncio.to_thread(find_missing, series_id, files)
        not_found_ids = {int(item["id"]) for item in (*gone, *unsure)}
        numbers = None if listed is None else {canonical_chapter_key(item["chapter_key"]) for item in listed}

        def is_listed(chapter: dict[str, Any]) -> bool:
            return numbers is None or canonical_chapter_key(chapter["chapter_key"]) in numbers

        without_file = [
            chapter
            for chapter in self.store.list_chapters(series_id)
            if is_listed(chapter)
            and (
                int(chapter["id"]) in not_found_ids
                or (chapter["status"] in {"pending", "failed", "skipped"} and not chapter["cbz_path"])
            )
        ]
        # During an import every file is linked, whatever the setting says about later ones.
        by_number = on_read is not None or self.store.get_setting("new_file_action") != "list"
        found = await asyncio.to_thread(self._read_folder, series_id, without_file, by_number, on_read)
        if generation != self._library_generation:
            return
        if found.new_chapters:
            found.links += self._add_local_chapters(series_id, found.new_chapters)
        self.store.link_files(series_id, found.links)
        before = {int(chapter["id"]): chapter for chapter in without_file}
        renamed = [item for item in found.links if int(item["id"]) in not_found_ids]
        linked = [item for item in found.links if int(item["id"]) not in not_found_ids]
        if renamed:
            files_renamed = "1 file was" if len(renamed) == 1 else f"{len(renamed):,} files were"
            names = name_chapters(before[item["id"]]["chapter_key"] for item in renamed)
            still = "still has its file" if len(renamed) == 1 else "still have their files"
            self.store.add_event(
                series_id, None, "info", f"{files_renamed} renamed. {names[0].upper()}{names[1:]} {still}."
            )
        if linked and on_read is None:
            new_files = "1 new file" if len(linked) == 1 else f"{len(linked):,} new files"
            self.store.add_event(
                series_id, None, "info", f"Linked {new_files}: {name_chapters(item['chapter_key'] for item in linked)}."
            )
        if found.loose is not None:
            known = {item["path"] for item in self.store.list_loose_files(series_id)}
            self.store.save_loose_files(series_id, found.loose)
            fresh = [item for item in found.loose if item["path"] not in known]
            if fresh:
                files_left = "1 new file is" if len(fresh) == 1 else f"{len(fresh):,} new files are"
                self.store.add_event(series_id, None, "info", f"{files_left} not linked to a chapter.")
        found_ids = {item["id"] for item in found.links}
        gone = [item for item in gone if int(item["id"]) not in found_ids]
        unsure = [item for item in unsure if int(item["id"]) not in found_ids]
        stop_monitoring = self.store.get_setting("missing_file_action") == "unmonitor"
        if gone:
            self.store.mark_files_gone(series_id, gone, stop_monitoring=stop_monitoring)

        removed = 0
        if numbers is not None:
            unlisted = [
                chapter
                for chapter in self.store.list_chapters(series_id)
                if not is_listed(chapter)
                and chapter["status"] in {"pending", "failed", "skipped"}
                and (chapter["monitored"] or chapter["error"] == FILE_GONE)
            ]
            unlisted = await asyncio.to_thread(chapters_without_file, unlisted)
            if generation != self._library_generation:
                return
            removed = self.store.remove_unlisted(series_id, unlisted)
            removed_ids = {int(chapter["id"]) for chapter in unlisted}
            gone = [item for item in gone if int(item["id"]) not in removed_ids]
        if gone:
            files_gone, it_is = ("1 file is", "It is") if len(gone) == 1 else (f"{len(gone):,} files are", "They are")
            outcome = "no longer monitored" if stop_monitoring else "now listed as missing"
            names = name_chapters(item["chapter_key"] for item in gone)
            self.store.add_event(series_id, None, "warning", f"{files_gone} gone: {names}. {it_is} {outcome}.")
        if removed:
            chapters = "1 chapter" if removed == 1 else f"{removed:,} chapters"
            self.store.add_event(
                series_id,
                None,
                "info",
                f"Removed {chapters} from the list: no file, and not on the sources' own list.",
            )
        if unsure:
            not_found = "1 file was" if len(unsure) == 1 else f"{len(unsure):,} files were"
            self.store.add_event_once(
                series_id,
                "warning",
                f"{not_found} not found, but the drive may be offline, so nothing was changed. "
                f"Check {Path(str(unsure[0]['cbz_path'])).parent}.",
            )

    def _read_folder(
        self,
        series_id: int,
        chapters: list[dict[str, Any]],
        by_number: bool,
        on_read: ReadProgress | None = None,
    ) -> FolderFiles:
        """Find files for chapters that have none, and note the files that belong to no chapter.

        A file is known by the name a download would get now, or else by the chapter
        number in its name. Each file is opened once and remembered until it changes.
        """
        series = self.store.get_series(series_id)
        if not series:
            return FolderFiles()
        try:
            named_series = self.identities.resolve(series, self.library_roots)
            folder = self.series_folder(series)
            recorded = self.store.recorded_paths()
            files = {
                item.name: item
                for item in folder.iterdir()
                if item.suffix.lower() == ".cbz"
                and not item.name.startswith(".")
                and str(item).casefold() not in recorded
                and not item.is_symlink()
            }
        except (OSError, ValueError):
            return FolderFiles()
        # Files of several series are mixed in a shared folder, so a number alone proves nothing.
        shared = self.folder_is_shared(series_id, folder)
        template = str(series.get("naming_format") or self.store.get_default_naming_format())
        titles = [series["title"], named_series["title"], folder.name]
        renames = {
            render_naming_template(named_series, canonical_chapter(named_series, chapter), template, 0): chapter
            for chapter in reversed(chapters)
        }

        result = FolderFiles()
        remembered = {item["path"]: item for item in self.store.list_loose_files(series_id)}
        to_read = set(files) if not shared else set(files) & set(renames)
        contents: dict[str, dict[str, Any]] = {}
        for done, name in enumerate(sorted(to_read, key=str.casefold)):
            if on_read:
                on_read(done, len(to_read))
            try:
                details = files[name].stat()
            except OSError:
                continue
            known = remembered.get(str(files[name]))
            if known and (known["size"], known["modified_at"]) == (details.st_size, details.st_mtime):
                info = FileInfo(**known["info"])
            else:
                info = read_comic(files[name])
            contents[name] = {
                "path": str(files[name]),
                "size": details.st_size,
                "modified_at": details.st_mtime,
                "page_count": info.pages,
                "info": vars(info),
            }
        if on_read:
            on_read(len(to_read), len(to_read))

        def link(name: str, chapter: dict[str, Any]) -> None:
            file = contents.pop(name)
            result.links.append(describe_link(file, chapter))

        waiting = {int(chapter["id"]): chapter for chapter in chapters}
        for name, chapter in renames.items():
            if name not in contents or not contents[name]["page_count"]:
                continue
            if not names_another_chapter(
                FileInfo(**contents[name]["info"]), named_series, canonical_chapter(named_series, chapter)
            ):
                link(name, waiting.pop(int(chapter["id"])))
        if shared:
            return result

        if by_number:
            known_keys = [chapter["chapter_key"] for chapter in self.store.list_chapters(series_id)]
            by_chapter = chapters_in_names(contents, titles, known_keys)
            for chapter in waiting.values():
                key = canonical_chapter_key(chapter["chapter_key"])
                for name in by_chapter.get(key, []):
                    if fits_chapter(contents[name], key):
                        link(name, chapter)
                        break
            if series.get("local_only"):
                readable = [name for name, file in contents.items() if file["page_count"]]
                for chapter in local_chapters(readable, titles, known_keys):
                    if fits_chapter(contents[chapter["name"]], chapter["chapter_key"]):
                        result.new_chapters.append({**chapter, "file": contents.pop(chapter["name"])})
        result.loose = list(contents.values())
        return result

    def folder_is_shared(self, series_id: int, folder: Path) -> bool:
        if folder in self.library_roots:
            return True
        for other in self.store.list_series():
            if int(other["id"]) == series_id:
                continue
            try:
                if self.series_folder(other) == folder:
                    return True
            except (OSError, ValueError):
                continue
        return False

    def _add_local_chapters(self, series_id: int, chapters: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """List the files of a series without a source as its chapters."""
        created = self.store.upsert_chapters(series_id, chapters, "skipped", monitor_new=True)
        files = {chapter["url"]: chapter["file"] for chapter in chapters}
        return [
            describe_link(files[chapter["source_url"]], chapter) for chapter in created if chapter["source_url"] in files
        ]

    def match_files(self, series_id: int, choices: list[tuple[str, list[int], str]]) -> int:
        """Link files to the chapters a person chose: (path, chapter ids, name of a new chapter)."""
        loose = {item["path"]: item for item in self.store.list_loose_files(series_id)}
        chapters = {int(chapter["id"]): chapter for chapter in self.store.list_chapters(series_id)}
        picked: set[int] = set()
        for path, chapter_ids, _ in choices:
            if path not in loose or not loose[path]["page_count"] or not set(chapter_ids) <= set(chapters):
                raise ValueError("The files in this folder have changed. Look at the list again first.")
            if picked & set(chapter_ids):
                raise ValueError("Two files are set to the same chapter. Choose one file for each chapter.")
            if any(chapters[chapter_id]["status"] == "downloading" for chapter_id in chapter_ids):
                raise ValueError("One of these chapters is being downloaded. Try again when it is done.")
            picked.update(chapter_ids)
        links: list[dict[str, Any]] = []
        added: list[dict[str, Any]] = []
        for path, chapter_ids, new_name in choices:
            links += [describe_link(loose[path], chapters[chapter_id]) for chapter_id in chapter_ids]
            if not chapter_ids:
                name = " ".join(new_name.split()) or Path(path).stem
                key, sort_key = scraper.parse_chapter_key(name, name)
                chapter = {"url": f"local://{Path(path).name}", "chapter_key": key, "sort_key": sort_key, "title": name}
                created = self.store.upsert_chapters(series_id, [chapter], "skipped", monitor_new=True)
                if not created:
                    self.store.remove_unlisted(series_id, added)
                    raise ValueError(f"This series already has a chapter called {name}. Choose that one instead.")
                added += created
                links.append(describe_link(loose[path], created[0]))
        linked = self.store.link_files(series_id, links)
        self.store.save_loose_files(series_id, list(loose.values()))
        if linked:
            count = len({item["path"] for item in links})
            files = "1 file" if count == 1 else f"{count:,} files"
            names = name_chapters(item["chapter_key"] for item in links)
            self.store.add_event(series_id, None, "info", f"Linked {files} by hand: {names}.")
        return linked

    async def find_old_files(self, series_id: int) -> list[Path]:
        """List comics in the series folder whose chapter is not on the sources' own list."""
        series = self.store.get_series(series_id)
        if not series or not str(series.get("source_url") or "").strip():
            raise ValueError("Add a source first.")
        _, chapters, _, complete = await self._discover_series_chapters(series)
        if not complete:
            raise ValueError("Not every source answered, so the old files are not known. Try again later.")
        folder = self.series_folder(self.identities.resolve(series, self.library_roots))
        found = await asyncio.to_thread(self._old_files_in, folder, series, chapters)
        self._old_files[series_id] = found
        return sorted(found)

    def _old_files_in(
        self, folder: Path, series: dict[str, Any], chapters: list[dict[str, object]]
    ) -> set[Path]:
        if folder in self.library_roots:
            raise ValueError("This series shares its folder with the whole library.")
        numbers = {canonical_chapter_key(chapter["chapter_key"]) for chapter in chapters}
        resolved = self.identities.resolve(series, self.library_roots)
        template = str(series.get("naming_format") or self.store.get_default_naming_format())
        names = {
            render_naming_template(
                resolved,
                canonical_chapter(resolved, {**chapter, "display_title": chapter["title"]}),
                template,
                0,
            ).casefold()
            for chapter in chapters
        }
        records: dict[str, list[dict[str, Any]]] = {}
        for item in self.store.downloaded_files():
            records.setdefault(str(item["cbz_path"]), []).append(item)
        found: set[Path] = set()
        for path in folder.iterdir():
            if path.suffix.lower() != ".cbz" or path.is_symlink() or not path.is_file():
                continue
            held = records.get(str(path))
            if held:
                # One file can hold two chapters. It is old only when neither is listed.
                if all(
                    int(record["series_id"]) == int(series["id"])
                    and canonical_chapter_key(record["chapter_key"]) not in numbers
                    for record in held
                ):
                    found.add(path)
                continue
            number, _ = scraper.parse_chapter_key(path.stem, path.stem)
            # A name without a clear number may be anything, so it is left alone.
            if (
                path.name.casefold() not in names
                and number[:1].isdigit()
                and canonical_chapter_key(number) not in numbers
            ):
                found.add(path)
        return found

    async def delete_old_files(self, series_id: int, names: list[str]) -> int:
        """Delete files a person has just been shown by find_old_files, and nothing else."""
        shown = {path.name: path for path in self._old_files.pop(series_id, set())}
        if not names or not set(names) <= set(shown):
            raise ValueError("The list of old files has changed. Look at it again first.")
        files = {str(item["cbz_path"]): item for item in self.store.downloaded_files()}
        deleted = 0
        for name in names:
            path = shown[name]
            try:
                await asyncio.to_thread(path.unlink, missing_ok=True)
            except OSError as exc:
                self.store.add_event(series_id, None, "error", f"Could not delete {name}: {exc}")
                continue
            deleted += 1
            record = files.get(str(path))
            if record:
                self.store.mark_files_gone(series_id, [record])
                self.store.remove_unlisted(series_id, [{"id": record["id"], "status": "skipped"}])
        files_deleted = "1 old file" if deleted == 1 else f"{deleted:,} old files"
        self.store.add_event(series_id, None, "info", f"Deleted {files_deleted} not on the sources' own list.")
        return deleted

    async def download_pending(self, series_id: int) -> None:
        """Download a series' queue, taking turns with other series on the same site after each chapter.

        Each series has one queue, so asking again does not give it more turns than others.
        """
        generation = self._library_generation
        key = (series_id, generation)
        if key in self._running_queues:
            self._asked_again.add(series_id)
            return
        queue = self._running_queues[key] = object()
        try:
            await self._run_queue(series_id, generation, queue)
        finally:
            # While it waited for a site, a newer request may have taken its place.
            if self._running_queues.get(key) is queue:
                del self._running_queues[key]

    async def _run_queue(self, series_id: int, generation: int, queue: object) -> None:
        key = (series_id, generation)
        attempted: set[int] = set()
        listing: list[dict[str, object]] | None = None
        while True:
            if series_id in self._asked_again:
                self._asked_again.discard(series_id)
                attempted.clear()
                listing = None
            look = self._look_at_queue(series_id, generation, attempted)
            if look is None:
                return
            ready = list(dict.fromkeys(look.site_of(chapter) for chapter in look.ready()))
            if ready:
                # Rather a site that is free now than standing in line for another.
                site = next((name for name in ready if not self._site_lock(name).locked()), ready[0])
                async with self._site_lock(site):
                    # Other series had their turns meanwhile, so look again.
                    look = self._look_at_queue(series_id, generation, attempted)
                    chapter = next((item for item in look.ready() if look.site_of(item) == site), None) if look else None
                    if chapter is None:
                        continue
                    series, bulk = look.series, look.bulk
                    chosen_site = look.sites[int(chapter["id"])][1]
                    from_bulk = bool(bulk and bulk.takes(chapter))
                    if from_bulk and bulk.addresses is None:
                        await self._read_bulk_source(series, bulk)
                        continue
                    attempted.add(int(chapter["id"]))
                    note = ""
                    if chapter["moved_url"]:
                        chapter = {**chapter, "source_url": chapter["moved_url"]}
                    elif from_bulk:
                        address = bulk.addresses[canonical_chapter_key(chapter["chapter_key"])]
                        chapter = {**chapter, "source_url": address}
                    elif is_from_former_source(series, chapter):
                        if listing is None:
                            listing = await self._list_current_chapters(series)
                        if generation != self._library_generation:
                            return
                        chapter, note = self._with_current_address(series, chapter, listing)
                        if chapter is None:
                            continue
                        if chapter_site(chapter) != site:
                            # It moved to another site, which has a line of its own.
                            attempted.discard(int(chapter["id"]))
                            continue
                    if not await self._download_chapter(
                        series, chapter, note, bulk if from_bulk else None, chosen_site=chosen_site
                    ):
                        # Its site wants a break or could not deliver it, so this chapter gets another turn.
                        attempted.discard(int(chapter["id"]))
                continue
            if series_id in self._waiting_series:
                return
            self._waiting_series.add(series_id)
            # A new request may start at once, for example from a site that is not paused.
            del self._running_queues[key]
            try:
                await asyncio.sleep(min(*look.waits.values(), QUEUE_WAIT_SECONDS))
            finally:
                self._waiting_series.discard(series_id)
            if key in self._running_queues:
                self._asked_again.add(series_id)
                return
            self._running_queues[key] = queue
            # Chapters queued again meanwhile rely on this queue to pick them up.
            attempted.clear()

    def _site_lock(self, site: str) -> asyncio.Lock:
        return self._site_locks.setdefault(site, asyncio.Lock())

    def _look_at_queue(self, series_id: int, generation: int, attempted: set[int]) -> QueueLook | None:
        """What a series still has to download, or None when its queue ends here."""
        if series_id in self._cancelled_series or generation != self._library_generation:
            return None
        series = self.store.get_series(series_id)
        if not series:
            return None
        waiting = [
            chapter for chapter in self.store.pending_chapters(series_id)
            if int(chapter["id"]) not in attempted
        ]
        if not waiting:
            if series_id not in self._asked_again:
                self._bulk_downloads.pop(series_id, None)
            return None
        bulk = self._plan_bulk_download(series, waiting)
        sites = {int(chapter["id"]): self.download_site(chapter) for chapter in waiting}
        waits = {
            (site, from_bulk): self.site_limits.wait_for(site, bulk=from_bulk)
            for site, from_bulk in set(sites.values())
        }
        return QueueLook(series, bulk, waiting, sites, waits)

    def _plan_bulk_download(self, series: dict[str, Any], waiting: list[dict[str, Any]]) -> BulkDownload | None:
        """Give a series' waiting chapters to its bulk source when there are many of them.

        They stay there until the queue is empty. Later chapters are only added when they
        are many as well, so a new chapter still comes from the series' own source.
        """
        series_id = int(series["id"])
        source_url = str(series.get("bulk_source_url") or "")
        if not source_url:
            self._bulk_downloads.pop(series_id, None)
            return None
        bulk = self._bulk_downloads.get(series_id)
        if bulk is None or bulk.source_url != source_url:
            bulk = self._bulk_downloads[series_id] = BulkDownload(source_url)
        new_ids = {int(item["id"]) for item in waiting if not item["moved_url"]} - bulk.chapter_ids
        if len(new_ids) > BULK_THRESHOLD:
            bulk.chapter_ids |= new_ids
            # Its list may be older than these chapters.
            bulk.addresses = None
        return bulk

    async def _read_bulk_source(self, series: dict[str, Any], bulk: BulkDownload) -> None:
        series_id = int(series["id"])
        try:
            bulk.addresses = await self.bulk_addresses(series, bulk.source_url)
        except Exception as exc:  # noqa: BLE001 - the series' own source still has the chapters
            if is_refusal(exc):
                pause = self.site_limits.refused(bulk.site, requested_wait(exc))
                self._report_refusal(series_id, bulk.site, pause)
                return
            bulk.addresses = {}
            self.store.add_event(
                series_id, None, "warning", f"Bulk source {bulk.site} could not be read, so it is not used: {exc}"
            )
            return
        chapters = [
            item for item in self.store.pending_chapters(series_id)
            if int(item["id"]) in bulk.chapter_ids and not item["moved_url"]
        ]
        found = sum(bulk.takes(item) for item in chapters)
        rest = " The others come from the usual source." if found < len(chapters) else ""
        self.store.add_event(
            series_id, None, "info", f"Bulk source {bulk.site} has {found} of the {len(chapters)} waiting chapters.{rest}"
        )

    async def bulk_addresses(self, series: dict[str, Any], source_url: str) -> dict[str, str]:
        """The address of each chapter number on a source."""
        _, chapters = await self._discover_chapters(
            source_url, preferred_translator=str(series.get("preferred_translator") or "auto")
        )
        addresses: dict[str, str] = {}
        for item in chapters:
            addresses.setdefault(canonical_chapter_key(item["chapter_key"]), str(item["url"]))
        return addresses

    def download_site(self, chapter: dict[str, Any]) -> tuple[str, bool]:
        """The site a queued chapter comes from, and whether a person chose that site for big downloads."""
        if chapter.get("moved_url"):
            site = site_host(chapter["moved_url"])
            return site, site != chapter_site(chapter)
        bulk = self._bulk_downloads.get(int(chapter["series_id"]))
        if bulk and bulk.takes(chapter):
            return bulk.site, True
        return chapter_site(chapter), False

    def source_kind(self, chapter: dict[str, Any], series: dict[str, Any]) -> str:
        """What the site a queued chapter comes from is to its series."""
        site, chosen = self.download_site(chapter)
        if chosen and not chapter.get("moved_url"):
            return "bulk"
        if site == site_host(series.get("source_url")):
            return "main"
        return "backup" if site in {site_host(url) for url in series.get("backup_source_urls") or []} else ""

    async def addresses_on(self, series: dict[str, Any], source_url: str) -> dict[str, str]:
        """The address of each chapter number on a source, remembered for a few minutes."""
        now = monotonic()
        self._source_lists = {
            key: item for key, item in self._source_lists.items() if item[0] > now - LIST_REMEMBERED_SECONDS
        }
        key = (int(series["id"]), source_url)
        if key not in self._source_lists:
            site = site_host(source_url)
            if site in self.site_limits.paused():
                raise ValueError("It is refusing requests at the moment. Try again later.")
            try:
                addresses = await self.bulk_addresses(series, source_url)
            except Exception as exc:  # noqa: BLE001 - sites fail in many ways
                if is_refusal(exc):
                    self._report_refusal(key[0], site, self.site_limits.refused(site, requested_wait(exc)))
                    raise ValueError("It is refusing requests at the moment. Try again later.") from exc
                raise ValueError("Its chapter list could not be read.") from exc
            self._source_lists[key] = (now, addresses)
        return self._source_lists[key][1]

    def not_yet_on(self, source_url: str, chapters: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """The waiting chapters that would come from another site."""
        site = site_host(source_url)
        return [item for item in chapters if item["status"] == "pending" and self.download_site(item)[0] != site]

    async def move_chapters(
        self, series: dict[str, Any], source_url: str, chapters: list[dict[str, Any]], *, remove_rest: bool = False
    ) -> tuple[int, int]:
        """Download waiting chapters from another source, for equal numbers only.

        Returns how many were moved, and how many it lacks that were taken out of the queue.
        """
        addresses = await self.addresses_on(series, source_url)
        moves: dict[int, str] = {}
        names, rest = [], []
        for item in self.not_yet_on(source_url, chapters):
            address = addresses.get(canonical_chapter_key(item["chapter_key"]))
            if address:
                moves[int(item["id"])] = address
                names.append(item["chapter_key"])
            else:
                rest.append(item)
        moved = self.store.move_chapters(moves)
        removed = sum(self.store.remove_from_queue(int(item["id"])) for item in rest) if remove_rest else 0
        site = site_host(source_url)
        if moved:
            self.store.add_event(int(series["id"]), None, "info", f"Moved to {site}: {name_chapters(names)}.")
        if removed:
            lacking = name_chapters(item["chapter_key"] for item in rest)
            self.store.add_event(
                int(series["id"]), None, "info", f"Removed from the queue, because {site} does not have them: {lacking}."
            )
        return moved, removed

    async def _list_current_chapters(self, series: dict[str, Any]) -> list[dict[str, object]]:
        try:
            _, chapters, _, _ = await self._discover_series_chapters(series)
        except Exception as exc:  # noqa: BLE001 - the old address may still work
            self.store.add_event(
                int(series["id"]), None, "warning", f"Could not look up current chapter addresses: {exc}"
            )
            return []
        return chapters

    def _with_current_address(
        self,
        series: dict[str, Any],
        chapter: dict[str, Any],
        listing: list[dict[str, object]],
    ) -> tuple[dict[str, Any] | None, str]:
        """Move a queued chapter to the address its series' sources list for it now.

        Returns the chapter, or None if it was removed meanwhile, and a note for the
        error message when only the old address is left to try.
        """
        chapter_id = int(chapter["id"])
        number = canonical_chapter_key(chapter["chapter_key"])
        found = next(
            (item for item in listing if canonical_chapter_key(item["chapter_key"]) == number),
            None,
        )
        current = self.store.get_chapter(chapter_id)
        if current is None or current["status"] != "pending":
            return None, ""
        if found:
            self.store.upsert_chapters(int(series["id"]), [found], "skipped")
            return self.store.get_chapter(chapter_id), ""
        old_site = urlparse(str(chapter["source_url"])).netloc
        return current, (
            f"This chapter was not found on the series' current sources, so its old address on {old_site} was tried."
        )

    def library_replaced(self) -> None:
        """Stop running work from writing into a newly imported library."""
        self._library_generation += 1
        self._old_files.clear()
        self._bulk_downloads.clear()
        self._source_lists.clear()

    def _is_current(self, series_id: int, generation: int) -> bool:
        return (
            generation == self._library_generation
            and self.store.get_series(series_id) is not None
        )

    def request_cancel(self, series_id: int) -> None:
        self._cancelled_series.add(series_id)

    def remove_chapter(self, chapter: dict[str, Any]) -> bool:
        """Take a chapter out of the queue, stopping it first if it is downloading."""
        chapter_id = int(chapter["id"])
        if chapter["status"] == "downloading":
            self._removed_chapters.add(chapter_id)
            return True
        return self.store.remove_from_queue(chapter_id)

    def is_being_removed(self, chapter_id: int) -> bool:
        return chapter_id in self._removed_chapters

    def clear_cancel(self, series_id: int) -> None:
        self._cancelled_series.discard(series_id)

    def _raise_if_stopped(self, series_id: int, chapter_id: int, generation: int) -> None:
        if generation != self._library_generation or self.store.get_chapter(chapter_id) is None:
            raise ChapterRemoved("The chapter was removed while it was downloading.")
        if chapter_id in self._removed_chapters:
            raise RemovedFromQueue("The chapter was removed from the queue.")
        self._raise_if_cancelled(series_id)

    def _raise_if_cancelled(self, series_id: int) -> None:
        if series_id in self._cancelled_series:
            raise DownloadCancelled("Series download canceled for reset.")

    async def _discover_chapters(
        self,
        source_url: str,
        *,
        preferred_translator: str | None = None,
    ) -> tuple[str, list[dict[str, object]]]:
        if not scraper.host_is_supported(source_url):
            raise ValueError("This site is not in the current supported source list.")
        return await scraper.discover_chapters(
            source_url,
            request_delay=self.request_delay,
            preferred_translator=preferred_translator,
        )

    async def _discover_series_chapters(
        self,
        series: dict[str, Any],
    ) -> tuple[str, list[dict[str, object]], int, bool]:
        """Merge the chapter lists of a series' sources. The first one that answers leads.

        Also returns which source led, and whether every source answered.
        """
        primary_url = str(series.get("source_url") or "").strip()
        backup_urls = [
            str(url).strip()
            for url in series.get("backup_source_urls", [])
            if str(url).strip()
        ]
        candidates = [primary_url, *backup_urls]
        failures: list[str] = []
        merged: dict[str, dict[str, object]] = {}
        selected_url = ""
        selected_index = -1
        expected_count = int(series.get("metadata_chapter_count") or 0)
        if expected_count:
            # Catalog counts go stale while a series is still being published.
            known_highest = self.store.highest_sort_key(int(series["id"]))
            expected_count = max(expected_count, int(known_highest))

        for index, source_url in enumerate(candidates):
            try:
                resolved_url, chapters = await self._discover_chapters(
                    source_url,
                    preferred_translator=str(series.get("preferred_translator") or "auto"),
                )
            except Exception as exc:  # noqa: BLE001 - try the next configured source
                host = urlparse(source_url).netloc or source_url
                failures.append(f"{host}: {exc}")
                if index < len(candidates) - 1 and not merged:
                    next_host = urlparse(candidates[index + 1]).netloc or candidates[index + 1]
                    self.store.add_event(
                        int(series["id"]),
                        None,
                        "warning",
                        f"Source {host} failed; checking backup {next_host}.",
                    )
                if merged:
                    self.store.add_event(
                        int(series["id"]),
                        None,
                        "warning",
                        f"Backup source {host} failed; retaining chapters from an earlier source.",
                    )
                continue

            if expected_count and source_chapter_set_conflicts(chapters, expected_count):
                host = urlparse(source_url).netloc or source_url
                failures.append(
                    f"{host}: found far more chapters than the {expected_count} expected; "
                    "check the source URL and the metadata match in Series Settings"
                )
                self.store.add_event(
                    int(series["id"]),
                    None,
                    "warning",
                    f"Ignored {host}: it lists far more chapters than the {expected_count} expected.",
                )
                continue

            if selected_index < 0:
                selected_url = resolved_url
                selected_index = index

            # Backups fill gaps, but never bring in a second way of numbering.
            chapters = scraper.drop_other_numbering(chapters, [str(key) for key in merged])
            added = 0
            positions = {
                float(item.get("sort_key") or 0): str(item.get("chapter_key"))
                for item in merged.values()
            }
            for chapter in chapters:
                key = str(chapter.get("chapter_key") or chapter.get("url") or "").strip()
                if not key or key in merged:
                    continue
                # One site may call a chapter 105 while another calls it season 2 chapter 5.
                same_position = positions.get(float(chapter.get("sort_key") or 0), "")
                if comic_volume_and_number(same_position)[0] or (
                    same_position and comic_volume_and_number(key)[0]
                ):
                    continue
                merged[key] = chapter
                added += 1

            if index > 0 and (added or selected_index == index):
                used_host = urlparse(source_url).netloc or source_url
                if selected_index == index:
                    message = f"Using backup source {used_host} for this check."
                else:
                    message = f"Added {added} chapter(s) available only from backup source {used_host}."
                self.store.add_event(int(series["id"]), None, "info", message)

        if selected_index < 0:
            detail = "; ".join(failures) or "No source URLs are configured."
            raise RuntimeError(f"All configured sources failed. {detail}")

        chapters = sorted(
            merged.values(),
            key=lambda chapter: (
                float(chapter.get("sort_key") or 0),
                str(chapter.get("url") or ""),
            ),
        )
        return selected_url, chapters, selected_index, not failures

    async def _download_chapter(
        self,
        series: dict[str, Any],
        chapter: dict[str, Any],
        error_note: str = "",
        bulk: BulkDownload | None = None,
        *,
        chosen_site: bool = False,
    ) -> bool:
        """Download one chapter. Returns False if it stays queued, because its site refused
        or because its bulk source failed and the series' own source is next."""
        series_id = int(series["id"])
        chapter_id = int(chapter["id"])
        site = chapter_site(chapter)
        generation = self._library_generation
        self.store.set_chapter_status(chapter_id, "downloading", error=None)
        self.store.add_event(
            series_id,
            chapter_id,
            "info",
            f"Downloading {chapter['display_title']}.",
        )
        if self.site_limits.chapter_started(site, bulk=chosen_site):
            _, gap = self.site_limits.pace_for(site, bulk=chosen_site) or (0, 0)
            self.store.add_event(
                series_id,
                None,
                "info",
                f"Downloads from {site} are now spaced out, {plain_duration(gap)} apart, so that it does not refuse them.",
            )
        staging_dir = self.work_dir / f"series-{series['id']}" / f"chapter-{chapter_id}"
        reading_site = False
        try:
            export_series = self.identities.resolve(series, self.library_roots)
            export_chapter = canonical_chapter(export_series, chapter)
            await asyncio.to_thread(prepare_staging_dir, staging_dir)

            await asyncio.sleep(self.request_delay)
            self._raise_if_stopped(series_id, chapter_id, generation)
            reading_site = True
            images = await scraper.discover_page_images(
                str(chapter["source_url"]),
                request_delay=self.request_delay,
            )
            if not images:
                raise ValueError("No chapter page images were found.")

            image_paths: list[Path] = []
            self.page_progress[chapter_id] = (0, len(images))
            width = max(3, len(str(len(images))))
            async with scraper.page_client() as client:
                for index, image in enumerate(images, start=1):
                    await asyncio.sleep(self.request_delay)
                    self._raise_if_stopped(series_id, chapter_id, generation)
                    content, content_type = await scraper.fetch_bytes(
                        str(image["url"]),
                        referer=str(chapter["source_url"]),
                        client=client,
                    )
                    extension = scraper.image_extension(content)
                    if not extension:
                        kind = content_type.split(";")[0].strip() or "unknown content"
                        raise ValueError(
                            f"Page {index} of {len(images)} is not an image (the site sent {kind})."
                        )
                    image_path = staging_dir / f"{index:0{width}d}.{extension}{UNFINISHED}"
                    await asyncio.to_thread(image_path.write_bytes, content)
                    image_paths.append(image_path)
                    self.page_progress[chapter_id] = (len(image_paths), len(images))

            reading_site = False
            async with self.save_lock:
                destination = await asyncio.to_thread(
                    self._chapter_cbz_path,
                    export_series,
                    export_chapter,
                    page_count=len(image_paths),
                )
                temp_destination = destination.with_suffix(destination.suffix + ".tmp")
                try:
                    file_size = await asyncio.to_thread(
                        package_cbz,
                        temp_destination,
                        image_paths,
                        comic_info(export_series, export_chapter, len(image_paths)),
                    )

                    self.site_limits.answered(site)
                    # Nothing may be awaited until the file is recorded, so a delete cannot slip in between.
                    self._raise_if_stopped(series_id, chapter_id, generation)
                    temp_destination.replace(destination)
                except BaseException:
                    await asyncio.to_thread(remove_file, temp_destination)
                    raise
                self.store.set_chapter_status(
                    chapter_id,
                    "downloaded",
                    cbz_path=str(destination),
                    page_count=len(image_paths),
                    file_size=file_size,
                    error=None,
                )
            self.store.add_event(
                series_id,
                chapter_id,
                "info",
                f"Packaged {len(image_paths)} page(s) into {destination.name}.",
            )
        except ChapterRemoved:
            pass
        except RemovedFromQueue:
            self.store.remove_from_queue(chapter_id)
            self.store.add_event(
                series_id, chapter_id, "info", f"Removed {chapter['display_title']} from the queue."
            )
        except DownloadCancelled:
            self.store.set_chapter_status(chapter_id, "pending", error=None)
            self.store.add_event(
                series_id,
                chapter_id,
                "info",
                f"Canceled {chapter['display_title']} for series reset.",
            )
        except Exception as exc:  # noqa: BLE001 - one bad chapter must not stall the queue
            if is_refusal(exc):
                pause = self.site_limits.refused(site, requested_wait(exc))
                if self._is_current(series_id, generation):
                    self._keep_queued(series_id, chapter_id, site, pause)
                return False
            # Another site does not help against a full drive or a missing folder.
            if bulk and reading_site and self._is_current(series_id, generation):
                bulk.failed_ids.add(chapter_id)
                self._return_to_queue(chapter_id)
                self.store.add_event(
                    series_id,
                    chapter_id,
                    "warning",
                    f"Bulk source {site} could not deliver {chapter['display_title']}, so the usual source is next: "
                    f"{str(exc) or type(exc).__name__}",
                )
                return False
            if generation == self._library_generation:
                message = " ".join(filter(None, (error_note, str(exc) or type(exc).__name__)))
                # A failed replacement leaves the earlier file in place.
                has_file = bool(chapter.get("cbz_path") and chapter.get("downloaded_at"))
                if has_file:
                    path = Path(str(chapter["cbz_path"]))
                    has_file = await asyncio.to_thread(is_on_disk, path) is not False
                if not (has_file and self.store.remove_from_queue(chapter_id)):
                    self.store.set_chapter_status(chapter_id, "failed", error=message)
                self.store.add_event(
                    series_id,
                    chapter_id,
                    "error",
                    f"Download failed for {chapter['display_title']}: {message}",
                )
        finally:
            self._removed_chapters.discard(chapter_id)
            self.page_progress.pop(chapter_id, None)
            await asyncio.to_thread(shutil.rmtree, staging_dir, True)
        return True

    def _keep_queued(self, series_id: int, chapter_id: int, site: str, pause: float) -> None:
        self._return_to_queue(chapter_id)
        self._report_refusal(series_id, site, pause)

    def _return_to_queue(self, chapter_id: int) -> None:
        self.store.set_chapter_status(chapter_id, "pending", error=None)
        if chapter_id in self._removed_chapters:
            self.store.remove_from_queue(chapter_id)

    def _report_refusal(self, series_id: int, site: str, pause: float) -> None:
        self.store.add_event(
            series_id,
            None,
            "warning",
            f"{site} is refusing requests because there were too many (429). "
            f"Its downloads are paused for {plain_duration(pause)}, and its chapters stay in the queue.",
        )

    def _chapter_cbz_path(
        self,
        series: dict[str, Any],
        chapter: dict[str, Any],
        *,
        page_count: int,
    ) -> Path:
        folder = self.series_folder(series)
        template = str(series.get("naming_format") or self.store.get_default_naming_format())
        file_name = render_naming_template(series, chapter, template, page_count)
        destination = folder / file_name
        if self._path_is_free(destination, series, chapter):
            return destination

        # The naming format gave two chapters the same name, so add the number.
        number = padded_chapter_number(str(chapter.get("chapter_key") or ""))
        for suffix in (f"Chapter {number}", f"Chapter {number} ({chapter['id']})"):
            candidate = folder / f"{destination.stem} - {safe_component(suffix, 'Chapter')}.cbz"
            if self._path_is_free(candidate, series, chapter):
                return candidate
        raise ValueError(
            f"{file_name} already belongs to another chapter. Add the chapter number to the naming format."
        )

    def series_folder(self, series: dict[str, Any]) -> Path:
        return resolve_library_folder(
            self.library_roots or [self.primary_library_dir],
            str(series.get("folder") or ""),
            str(series.get("title") or "Manga"),
        )

    def _path_is_free(self, path: Path, series: dict[str, Any], chapter: dict[str, Any]) -> bool:
        owners = self.store.chapter_file_owners(str(path))
        if int(chapter["id"]) in owners:
            return True
        if owners:
            return False
        return not path.exists() or not holds_another_chapter(path, series, chapter)


def chapters_without_file(chapters: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        chapter
        for chapter in chapters
        if not chapter["cbz_path"] or is_on_disk(Path(str(chapter["cbz_path"]))) is False
    ]


def is_from_former_source(series: dict[str, Any], chapter: dict[str, Any]) -> bool:
    """Tell whether a chapter's address is on a site its series no longer uses."""
    sources = [series.get("source_url"), *series.get("backup_source_urls", [])]
    sites = {site_host(url) for url in sources if url}
    return bool(sites) and site_host(chapter["source_url"]) not in sites


def chapter_site(chapter: dict[str, Any]) -> str:
    return site_host(chapter["source_url"])


def site_host(url: object) -> str:
    return scraper.url_site(url)


def describe_link(file: dict[str, Any], chapter: dict[str, Any]) -> dict[str, Any]:
    """What the store needs to point a chapter at a file, as long as the chapter has not changed."""
    saved_at = datetime.fromtimestamp(file["modified_at"], timezone.utc).isoformat(timespec="seconds")
    return {
        "id": int(chapter["id"]),
        "chapter_key": chapter["chapter_key"],
        "path": file["path"],
        "size": file["size"],
        "pages": file["page_count"],
        "saved_at": saved_at,
        "was_status": chapter["status"],
        "was_saved_at": chapter["downloaded_at"],
    }


def fits_chapter(file: dict[str, Any], chapter_key: str) -> bool:
    """Tell whether a readable file's own metadata agrees with the number in its name."""
    return bool(file["page_count"]) and not number_disagrees(FileInfo(**file["info"]), chapter_key)


def holds_another_chapter(path: Path, series: dict[str, Any], chapter: dict[str, Any]) -> bool:
    """Check an untracked file's own metadata; files without any may be replaced."""
    return names_another_chapter(read_comic(path), series, chapter)


def names_another_chapter(info: FileInfo, series: dict[str, Any], chapter: dict[str, Any]) -> bool:
    if not info.series or not info.number:
        return False
    volume, number = comic_volume_and_number(chapter.get("chapter_key"))
    return (info.series, info.volume, info.number) != (str(series.get("title") or "Manga"), volume, number)


def prepare_staging_dir(staging_dir: Path) -> None:
    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    staging_dir.mkdir(parents=True, exist_ok=True)


def hide_leftover_pages(work_dir: Path) -> int:
    """Rename pages left by a version that saved them under names a reader opens. Returns how many."""
    hidden = 0
    for pattern in ("series-*/chapter-*", "release-*/pages", "release-*/read"):
        for folder in work_dir.glob(pattern):
            for page in [path for path in folder.rglob("*") if path.suffix.lower() in PAGE_SUFFIXES]:
                try:
                    page.rename(page.with_name(page.name + UNFINISHED))
                    hidden += 1
                except OSError:
                    continue
    return hidden


def package_cbz(target: Path, image_paths: list[Path], metadata: bytes) -> int:
    """Write the archive and return its size. Images are already compressed, so store them."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_STORED) as archive:
        for image_path in image_paths:
            archive.write(image_path, image_path.name.removesuffix(UNFINISHED))
        archive.writestr("ComicInfo.xml", metadata)
    return target.stat().st_size


def remove_file(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except OSError:
        pass


def source_chapter_set_conflicts(
    chapters: list[dict[str, object]],
    expected_count: int,
) -> bool:
    """Spot a source for the wrong series: far more chapters than the catalog lists.

    Catalogs lag behind and count bonus chapters differently, so allow some room.
    """
    if expected_count <= 0 or not chapters:
        return False
    tolerance = max(10, int(expected_count * 0.15))
    numeric_keys: list[float] = []
    for chapter in chapters:
        try:
            numeric_keys.append(float(chapter.get("sort_key") or 0))
        except (TypeError, ValueError):
            continue
    highest = max(numeric_keys, default=0)
    reported_count = next(
        (
            int(chapter.get("source_chapter_count"))
            for chapter in chapters
            if isinstance(chapter.get("source_chapter_count"), int)
            and int(chapter.get("source_chapter_count") or 0) > 0
        ),
        None,
    )
    observed_count = reported_count if reported_count is not None else len(chapters)
    return observed_count > expected_count + tolerance or highest > expected_count + tolerance


def render_naming_template(
    series: dict[str, Any],
    chapter: dict[str, Any],
    template: str,
    page_count: int,
) -> str:
    series_name = str(series.get("title") or "Manga")
    chapter_full_title = str(chapter.get("display_title") or "").strip()
    chapter_number = str(chapter.get("chapter_key") or "").strip()
    if not chapter_full_title:
        chapter_full_title = f"{series_name} Chapter {chapter_number}".strip()
    chapter_title = extract_chapter_name(series_name, chapter_full_title, chapter_number)
    values = {
        "SeriesName": series_name,
        "ChapterNumber": chapter_number,
        "ChapterNumberPadded": padded_chapter_number(chapter_number),
        "ChapterTitle": chapter_title,
        "ChapterName": chapter_title,
        "ChapterFullTitle": chapter_full_title,
        "PageCount": str(page_count),
        # Backward compatibility for naming formats saved by early releases.
        "series": series_name,
        "chapter": chapter_number,
        "chapter.pad": padded_chapter_number(chapter_number),
        "chapter.title": chapter_title,
    }

    def replace(match: re.Match[str]) -> str:
        return values.get(match.group(1), "")

    rendered = re.sub(r"\{([A-Za-z0-9_.]+)\}", replace, template or "{ChapterFullTitle}")
    rendered = re.sub(r"\s+", " ", rendered).strip(" -_.")
    return safe_component(rendered, safe_component(chapter_full_title, "chapter")) + ".cbz"


def extract_chapter_name(series_name: str, chapter_title: str, chapter_number: str) -> str:
    name = chapter_title.strip()
    if series_name:
        name = re.sub(rf"^{re.escape(series_name)}\s*", "", name, flags=re.IGNORECASE).strip()
    if chapter_number:
        name = re.sub(
            rf"^[-:\s]*(?:chapter\s*)?{re.escape(chapter_number)}\b[-:\s]*",
            "",
            name,
            flags=re.IGNORECASE,
        ).strip()
    name = re.sub(r"^chapter\s+[-:\s]*", "", name, flags=re.IGNORECASE).strip()
    return name or chapter_title


def padded_chapter_number(chapter_number: str) -> str:
    match = re.fullmatch(r"(\d+)(\.\d+)?", chapter_number.strip())
    if not match:
        return chapter_number
    whole, decimal = match.groups()
    return whole.zfill(4) + (decimal or "")


def resolve_library_folder(library_roots: list[Path], folder: str, title: str) -> Path:
    roots = [root.resolve() for root in library_roots if str(root).strip()]
    primary_root = roots[0] if roots else Path("/library").resolve()
    raw_folder = str(folder or "").strip()

    if raw_folder.startswith("/"):
        candidate = Path(raw_folder).resolve()
        for root in roots or [primary_root]:
            if candidate == root or root in candidate.parents:
                return candidate
        raise ValueError("Folder must stay inside one of the configured library roots.")

    raw_parts = re.split(r"[\\/]+", raw_folder) if raw_folder else [title]
    parts = [safe_component(part, "") for part in raw_parts]
    clean_parts = [part for part in parts if part and part not in {".", ".."}]
    if not clean_parts:
        clean_parts = [safe_component(title, "Manga")]

    destination = primary_root.joinpath(*clean_parts).resolve()
    if destination != primary_root and primary_root not in destination.parents:
        raise ValueError("Folder must stay inside the configured library directory.")
    return destination


def safe_component(value: str, default: str) -> str:
    cleaned = re.sub(r'[<>:"/\\|?*\x00-\x1f]', " ", value)
    cleaned = re.sub(r"\s+", " ", cleaned).strip(" .")
    if not cleaned:
        cleaned = default
    return cleaned[:140]
