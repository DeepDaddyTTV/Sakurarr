from __future__ import annotations

import asyncio
import re
import shutil
import xml.etree.ElementTree as ET
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from . import scraper
from .canonical_identity import (
    CanonicalIdentities,
    canonical_chapter,
    comic_info,
    comic_volume_and_number,
)
from .missing_files import find_missing, is_on_disk
from .store import FILE_GONE, Store, canonical_chapter_key

PAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}


class DownloadCancelled(Exception):
    pass


class ChapterRemoved(DownloadCancelled):
    pass


class RemovedFromQueue(DownloadCancelled):
    pass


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
        self._download_lock = asyncio.Lock()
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
    ) -> None:
        """Scan a series and queue the monitored chapters it is missing.

        ``requeue_keys`` are chapters to download again after a reset. ``queue_found``
        decides whether chapters are queued; by default only a monitored series does.
        """
        series = self.store.get_series(series_id)
        if not series:
            return
        if series.get("local_only") or not str(series.get("source_url") or "").strip():
            await self.check_files(series_id)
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
            await self.check_files(series_id, chapters if complete else None)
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
            await self.check_files(series_id)

    async def check_files(self, series_id: int, listed: list[dict[str, object]] | None = None) -> None:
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
        found = await asyncio.to_thread(self._find_renamed_files, series_id, without_file)
        if generation != self._library_generation:
            return
        linked = self.store.link_files(series_id, found)
        if linked:
            files_found = "1 file" if linked == 1 else f"{linked:,} files"
            self.store.add_event(series_id, None, "info", f"Found {files_found} on disk for chapters that had none.")
        found_ids = {item["id"] for item in found}
        gone = [item for item in gone if int(item["id"]) not in found_ids]
        unsure = [item for item in unsure if int(item["id"]) not in found_ids]
        count = self.store.mark_files_gone(series_id, gone) if gone else 0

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
            count -= sum(int(item["id"]) in removed_ids for item in gone)
        if count > 0:
            chapters = "1 chapter is" if count == 1 else f"{count:,} chapters are"
            self.store.add_event(
                series_id, None, "warning", f"{chapters} no longer on disk and now listed as missing."
            )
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
            self.store.add_event(
                series_id,
                None,
                "warning",
                f"{not_found} not found, but the drive may be offline, so nothing was changed. "
                f"Check {Path(str(unsure[0]['cbz_path'])).parent}.",
            )

    def _find_renamed_files(
        self, series_id: int, chapters: list[dict[str, Any]]
    ) -> list[dict[str, Any]]:
        """Look in the series folder for lost chapters under the name a download would get now."""
        series = self.store.get_series(series_id)
        if not series:
            return []
        try:
            series = self.identities.resolve(series, self.library_roots)
            folder = self._series_folder(series)
        except (OSError, ValueError):
            return []
        template = str(series.get("naming_format") or self.store.get_default_naming_format())
        try:
            names = {item.name for item in folder.iterdir()}
        except OSError:
            return []
        found: list[dict[str, Any]] = []
        used: set[Path] = set()
        for chapter in chapters:
            named = canonical_chapter(series, chapter)
            path = folder / render_naming_template(series, named, template, 0)
            if path.name not in names or path in used or self.store.chapter_file_owners(str(path)):
                continue
            pages = count_pages(path)
            if not pages or holds_another_chapter(path, series, named):
                continue
            used.add(path)
            details = path.stat()
            saved_at = datetime.fromtimestamp(details.st_mtime, timezone.utc).isoformat(timespec="seconds")
            found.append(
                {
                    "id": int(chapter["id"]),
                    "path": str(path),
                    "size": details.st_size,
                    "pages": pages,
                    "saved_at": saved_at,
                    "was_status": chapter["status"],
                    "was_saved_at": chapter["downloaded_at"],
                }
            )
        return found

    async def find_old_files(self, series_id: int) -> list[Path]:
        """List comics in the series folder whose chapter is not on the sources' own list."""
        series = self.store.get_series(series_id)
        if not series or not str(series.get("source_url") or "").strip():
            raise ValueError("Add a source first.")
        _, chapters, _, complete = await self._discover_series_chapters(series)
        if not complete:
            raise ValueError("Not every source answered, so the old files are not known. Try again later.")
        folder = self._series_folder(self.identities.resolve(series, self.library_roots))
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
        records = {str(item["cbz_path"]): item for item in self.store.downloaded_files()}
        found: set[Path] = set()
        for path in folder.iterdir():
            if path.suffix.lower() != ".cbz" or path.is_symlink() or not path.is_file():
                continue
            record = records.get(str(path))
            if record:
                same_series = int(record["series_id"]) == int(series["id"])
                if same_series and canonical_chapter_key(record["chapter_key"]) not in numbers:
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
        """Download a series' queue, taking turns with other series after each chapter."""
        generation = self._library_generation
        attempted: set[int] = set()
        listing: list[dict[str, object]] | None = None
        while True:
            async with self._download_lock:
                if series_id in self._cancelled_series or generation != self._library_generation:
                    return
                series = self.store.get_series(series_id)
                if not series:
                    return
                chapter = next(
                    (
                        item for item in self.store.pending_chapters(series_id)
                        if int(item["id"]) not in attempted
                    ),
                    None,
                )
                if chapter is None:
                    return
                attempted.add(int(chapter["id"]))
                note = ""
                if is_from_former_source(series, chapter):
                    if listing is None:
                        listing = await self._list_current_chapters(series)
                    if generation != self._library_generation:
                        return
                    chapter, note = self._with_current_address(series, chapter, listing)
                    if chapter is None:
                        continue
                await self._download_chapter(series, chapter, note)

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
    ) -> None:
        series_id = int(series["id"])
        chapter_id = int(chapter["id"])
        generation = self._library_generation
        self.store.set_chapter_status(chapter_id, "downloading", error=None)
        self.store.add_event(
            series_id,
            chapter_id,
            "info",
            f"Downloading {chapter['display_title']}.",
        )
        staging_dir = self.work_dir / f"series-{series['id']}" / f"chapter-{chapter_id}"
        temp_destination: Path | None = None
        try:
            export_series = self.identities.resolve(series, self.library_roots)
            export_chapter = canonical_chapter(export_series, chapter)
            await asyncio.to_thread(prepare_staging_dir, staging_dir)

            await asyncio.sleep(self.request_delay)
            self._raise_if_stopped(series_id, chapter_id, generation)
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
                    image_path = staging_dir / f"{index:0{width}d}.{extension}"
                    await asyncio.to_thread(image_path.write_bytes, content)
                    image_paths.append(image_path)
                    self.page_progress[chapter_id] = (len(image_paths), len(images))

            destination = await asyncio.to_thread(
                self._chapter_cbz_path,
                export_series,
                export_chapter,
                page_count=len(image_paths),
            )
            temp_destination = destination.with_suffix(destination.suffix + ".tmp")
            file_size = await asyncio.to_thread(
                package_cbz,
                temp_destination,
                image_paths,
                comic_info(export_series, export_chapter, len(image_paths)),
            )

            # Nothing may be awaited from here on, so a delete cannot slip in between.
            self._raise_if_stopped(series_id, chapter_id, generation)
            temp_destination.replace(destination)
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
            await asyncio.to_thread(remove_leftovers, staging_dir, temp_destination)

    def _chapter_cbz_path(
        self,
        series: dict[str, Any],
        chapter: dict[str, Any],
        *,
        page_count: int,
    ) -> Path:
        folder = self._series_folder(series)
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

    def _series_folder(self, series: dict[str, Any]) -> Path:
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


def site_host(url: object) -> str:
    return (urlparse(str(url)).hostname or "").removeprefix("www.")


def count_pages(path: Path) -> int:
    """Count a comic's pages. A file that is missing or damaged has none."""
    try:
        with zipfile.ZipFile(path) as archive:
            return sum(Path(name).suffix.lower() in PAGE_SUFFIXES for name in archive.namelist())
    except (OSError, zipfile.BadZipFile):
        return 0


def holds_another_chapter(path: Path, series: dict[str, Any], chapter: dict[str, Any]) -> bool:
    """Check an untracked file's own metadata; files without any may be replaced."""
    try:
        with zipfile.ZipFile(path) as archive:
            info = ET.fromstring(archive.read("ComicInfo.xml"))
    except (OSError, KeyError, ET.ParseError, zipfile.BadZipFile):
        return False
    volume, number = comic_volume_and_number(chapter.get("chapter_key"))
    found = (info.findtext("Series"), info.findtext("Volume") or "", info.findtext("Number"))
    if not found[0] or not found[2]:
        return False
    return found != (str(series.get("title") or "Manga"), volume, number)


def prepare_staging_dir(staging_dir: Path) -> None:
    if staging_dir.exists():
        shutil.rmtree(staging_dir)
    staging_dir.mkdir(parents=True, exist_ok=True)


def package_cbz(target: Path, image_paths: list[Path], metadata: bytes) -> int:
    """Write the archive and return its size. Images are already compressed, so store them."""
    target.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(target, "w", compression=zipfile.ZIP_STORED) as archive:
        for image_path in image_paths:
            archive.write(image_path, image_path.name)
        archive.writestr("ComicInfo.xml", metadata)
    return target.stat().st_size


def remove_leftovers(staging_dir: Path, temp_destination: Path | None) -> None:
    shutil.rmtree(staging_dir, ignore_errors=True)
    if temp_destination is not None:
        try:
            temp_destination.unlink(missing_ok=True)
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
