from __future__ import annotations

import json
import re
import sqlite3
import threading
import uuid
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from .scraper import is_nsfw_source


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


DEFAULT_NAMING_FORMAT = "{ChapterFullTitle}"
LEGACY_DEFAULT_NAMING_FORMAT = "{ChapterTitle}"
SNAPSHOT_SCHEMA_VERSION = 8
MAX_STORED_EVENTS = 10_000
EVENT_PRUNE_INTERVAL = 250
REMOVED_FROM_QUEUE = "Removed from the queue."
FILE_GONE = "The file is no longer on disk."
NOT_IMPORTED = "Not in the folder when the series was imported."
# Chapters that a torrent or Usenet download will bring. Nothing else downloads them meanwhile.
IN_RELEASE = "Part of a download in the queue."
# Settings that never leave the app, not even in a backup.
SECRET_SETTINGS = ("prowlarr_key", "qbittorrent_password", "sabnzbd_key")
SERIES_COUNTS = f"""
    COUNT(c.id) AS chapter_count,
    SUM(CASE WHEN c.status = 'downloading' THEN 1 ELSE 0 END) AS downloading_count,
    SUM(CASE WHEN c.status = 'downloaded' THEN 1 ELSE 0 END) AS downloaded_count,
    SUM(CASE WHEN c.status = 'pending' THEN 1 ELSE 0 END) AS pending_count,
    SUM(CASE WHEN c.status = 'failed' THEN 1 ELSE 0 END) AS failed_count,
    SUM(CASE WHEN c.status = 'skipped' THEN 1 ELSE 0 END) AS skipped_count,
    SUM(CASE WHEN c.status = 'downloaded' OR c.monitored = 1 THEN 1 ELSE 0 END) AS wanted_count,
    SUM(CASE WHEN c.status IN ('failed', 'skipped') AND c.monitored = 1 AND c.error IS NOT '{IN_RELEASE}' THEN 1 ELSE 0 END) AS missing_count,
    SUM(COALESCE(c.file_size, 0)) AS size_bytes,
    MAX(c.downloaded_at) AS last_downloaded_at,
    (SELECT COUNT(*) FROM loose_files f WHERE f.series_id = s.id AND f.left_alone = 0) AS loose_file_count
"""
# Which messages each history filter leaves out or keeps.
EVENT_FILTERS = {
    "main": "e.message NOT LIKE 'No new chapters%' AND e.message NOT LIKE 'Downloading %'"
    " AND e.message NOT LIKE 'Added % chapter(s) available only from backup%'",
    "downloads": "e.message LIKE 'Packaged %'",
    "errors": "e.level IN ('error', 'warning')",
    "folders": "(e.message LIKE 'New folder found%' OR e.message LIKE '% new folders found.%'"
    " OR e.message LIKE 'Linked %' OR e.message LIKE '% renamed. %' OR e.message LIKE '%listed as missing.'"
    " OR e.message LIKE '% gone: %' OR e.message LIKE '%drive may be offline%'"
    " OR e.message LIKE '%not linked to a chapter%' OR e.message LIKE 'Imported %')",
    "all": "1 = 1",
}


def normalize_backup_source_urls(value: Any) -> list[str]:
    raw_items: list[Any]
    if isinstance(value, list):
        raw_items = value
    elif isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            raw_items = []
        else:
            try:
                decoded = json.loads(cleaned)
            except json.JSONDecodeError:
                decoded = re.split(r"[\n,;]+", cleaned)
            raw_items = decoded if isinstance(decoded, list) else [decoded]
    elif value is None:
        raw_items = []
    else:
        raw_items = [value]

    urls: list[str] = []
    seen: set[str] = set()
    for item in raw_items:
        url = str(item or "").strip()
        key = url.rstrip("/").lower()
        if not url or key in seen:
            continue
        seen.add(key)
        urls.append(url)
    return urls


def serialize_backup_source_urls(value: Any) -> str:
    return json.dumps(normalize_backup_source_urls(value), separators=(",", ":"))


def mark_nsfw(series: dict[str, Any]) -> dict[str, Any]:
    """Turn what the catalog said, the sites and the person's own choice into one answer."""
    urls = (series["source_url"], *series["backup_source_urls"])
    series["nsfw_detected"] = bool(series["nsfw"]) or any(is_nsfw_source(url) for url in urls if url)
    choice = series["nsfw_choice"]
    series["nsfw"] = series["nsfw_detected"] if choice == "auto" else choice == "yes"
    return series


def leave_out(column: str, series_ids: Iterable[int]) -> str:
    """A condition that skips these series. Rows without a series stay."""
    ids = ",".join(str(int(item)) for item in series_ids)
    return f"({column} IS NULL OR {column} NOT IN ({ids}))" if ids else "1 = 1"


def canonical_chapter_key(value: Any) -> str:
    """Treat zero-padded numbers such as 007 as the same chapter as 7."""
    key = str(value or "").strip()
    match = re.fullmatch(r"0+(\d+(?:\.\d+)?)", key)
    return match.group(1) if match else key


class ChapterIndex:
    """Looks up a series' stored chapters by URL and number while a scan is saved."""

    def __init__(self, rows: Iterable[dict[str, Any]]) -> None:
        self.by_url: dict[str, dict[str, Any]] = {}
        self.by_key: dict[str, list[dict[str, Any]]] = {}
        for row in rows:
            self.add(row)

    def add(self, row: dict[str, Any]) -> None:
        self.by_url[row["source_url"]] = row
        self.by_key.setdefault(canonical_chapter_key(row["chapter_key"]), []).append(row)

    def update(self, row: dict[str, Any], values: dict[str, Any]) -> None:
        self.by_url.pop(row["source_url"], None)
        self.by_key[canonical_chapter_key(row["chapter_key"])].remove(row)
        row.update(values)
        self.add(row)

    def match(
        self,
        source_url: str,
        chapter_key: str,
        incoming_keys: dict[str, str],
    ) -> dict[str, Any] | None:
        """Find the stored record for a scanned chapter, even if its key was corrected."""
        same_number = [
            row
            for row in self.by_key.get(canonical_chapter_key(chapter_key), [])
            # A record whose URL belongs to a different scanned chapter is not ours.
            if incoming_keys.get(row["source_url"], chapter_key) == chapter_key
        ]
        exact = next((row for row in same_number if row["chapter_key"] == chapter_key), None)
        return exact or self.by_url.get(source_url) or next(iter(same_number), None)


class Store:
    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        # Lets the web app skip reloading a chapter list that has not changed.
        self._revision_epoch = uuid.uuid4().hex[:8]
        self._revision_counter = 0
        self._chapter_revisions: dict[int, int] = {}
        self._events_until_prune = EVENT_PRUNE_INTERVAL
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(self.db_path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA foreign_keys = ON")
        self._back_up_before_upgrade()
        self.init_db()

    def _back_up_before_upgrade(self) -> None:
        """Copy a database from before 2.8 once, so the earlier version can be restored."""
        columns = {str(row["name"]) for row in self._conn.execute("PRAGMA table_info(chapters)")}
        target = self.db_path.parent / "backups" / "app-before-2.8.0.db"
        if not columns or "monitored" in columns or target.exists():
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        unfinished = target.with_suffix(".tmp")
        unfinished.unlink(missing_ok=True)
        copy = sqlite3.connect(unfinished)
        try:
            self._conn.backup(copy)
        finally:
            copy.close()
        unfinished.replace(target)

    def init_db(self) -> None:
        with self._lock, self._conn:
            self._conn.executescript(
                """
                PRAGMA journal_mode = WAL;

                CREATE TABLE IF NOT EXISTS series (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    title TEXT NOT NULL,
                    source_url TEXT NOT NULL,
                    folder TEXT NOT NULL,
                    check_interval_minutes INTEGER NOT NULL DEFAULT 60,
                    enabled INTEGER NOT NULL DEFAULT 1,
                    backfill_existing INTEGER NOT NULL DEFAULT 0,
                    initialized INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL,
                    last_checked_at TEXT,
                    last_error TEXT
                );

                CREATE TABLE IF NOT EXISTS chapters (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    series_id INTEGER NOT NULL REFERENCES series(id) ON DELETE CASCADE,
                    source_url TEXT NOT NULL,
                    chapter_key TEXT NOT NULL,
                    sort_key REAL NOT NULL DEFAULT 0,
                    display_title TEXT NOT NULL,
                    status TEXT NOT NULL DEFAULT 'pending',
                    cbz_path TEXT,
                    page_count INTEGER NOT NULL DEFAULT 0,
                    discovered_at TEXT NOT NULL,
                    downloaded_at TEXT,
                    error TEXT,
                    UNIQUE(series_id, source_url)
                );

                CREATE TABLE IF NOT EXISTS events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    series_id INTEGER REFERENCES series(id) ON DELETE CASCADE,
                    chapter_id INTEGER REFERENCES chapters(id) ON DELETE SET NULL,
                    level TEXT NOT NULL,
                    message TEXT NOT NULL,
                    created_at TEXT NOT NULL
                );

                -- CBZ files in a series' folder that belong to no chapter.
                CREATE TABLE IF NOT EXISTS loose_files (
                    path TEXT PRIMARY KEY,
                    series_id INTEGER NOT NULL REFERENCES series(id) ON DELETE CASCADE,
                    size INTEGER NOT NULL,
                    modified_at REAL NOT NULL,
                    page_count INTEGER NOT NULL,
                    info TEXT NOT NULL,
                    left_alone INTEGER NOT NULL DEFAULT 0
                );

                -- Folders with CBZ files that are not in the library.
                CREATE TABLE IF NOT EXISTS found_folders (
                    path TEXT PRIMARY KEY,
                    title TEXT NOT NULL,
                    file_count INTEGER NOT NULL,
                    numbers TEXT NOT NULL,
                    state TEXT NOT NULL DEFAULT 'searching',
                    match TEXT,
                    candidates TEXT NOT NULL DEFAULT '[]',
                    searched_at TEXT,
                    hidden INTEGER NOT NULL DEFAULT 0
                );

                -- Torrents and Usenet downloads that are not finished yet.
                CREATE TABLE IF NOT EXISTS releases (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    series_id INTEGER NOT NULL REFERENCES series(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    label TEXT NOT NULL,
                    protocol TEXT NOT NULL,
                    indexer TEXT NOT NULL,
                    client_id TEXT NOT NULL,
                    size INTEGER NOT NULL DEFAULT 0,
                    -- downloading, importing, needs_you or failed
                    state TEXT NOT NULL DEFAULT 'downloading',
                    progress REAL NOT NULL DEFAULT 0,
                    note TEXT NOT NULL DEFAULT '',
                    -- Chapter numbers it should bring, and what its files turned out to hold.
                    chapters TEXT NOT NULL DEFAULT '[]',
                    files TEXT NOT NULL DEFAULT '[]',
                    files_chosen INTEGER NOT NULL DEFAULT 0,
                    fill_rest INTEGER NOT NULL DEFAULT 0,
                    -- Its name was not certain, so the person looks at the files before they are imported.
                    confirm INTEGER NOT NULL DEFAULT 0,
                    created_at TEXT NOT NULL
                );

                -- Releases that failed or were thrown away. Sakurarr does not choose them by itself again.
                CREATE TABLE IF NOT EXISTS refused_releases (
                    series_id INTEGER NOT NULL REFERENCES series(id) ON DELETE CASCADE,
                    title TEXT NOT NULL,
                    PRIMARY KEY (series_id, title)
                );

                CREATE TABLE IF NOT EXISTS settings (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                """
            )
            self._ensure_column("series", "naming_format", "TEXT")
            self._ensure_column("series", "poster_image_url", "TEXT")
            self._ensure_column(
                "series",
                "backup_source_urls",
                "TEXT NOT NULL DEFAULT '[]'",
            )
            self._ensure_column("series", "bulk_source_url", "TEXT")
            # Whether Sakurarr may look for releases by itself: auto follows the setting, or never.
            self._ensure_column("series", "release_search", "TEXT NOT NULL DEFAULT 'auto'")
            self._ensure_column("series", "releases_searched_at", "TEXT")
            # How many releases were found but not certain, and for how many missing chapters.
            self._ensure_column("series", "releases_to_check", "TEXT")
            self._ensure_column("releases", "automatic", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column("releases", "idle_seconds", "REAL NOT NULL DEFAULT 0")
            # Where a queued chapter comes from after a person moved it to another site.
            self._ensure_column("chapters", "moved_url", "TEXT")
            self._conn.execute(
                """
                CREATE TRIGGER IF NOT EXISTS forget_moved_url AFTER UPDATE OF status ON chapters
                WHEN NEW.moved_url IS NOT NULL AND NEW.status NOT IN ('pending', 'downloading')
                BEGIN
                    UPDATE chapters SET moved_url = NULL WHERE id = NEW.id;
                END
                """
            )
            self._ensure_column("series", "metadata_provider", "TEXT")
            self._ensure_column("series", "metadata_provider_override", "TEXT")
            self._ensure_column("series", "metadata_id", "TEXT")
            self._ensure_column("series", "metadata_title", "TEXT")
            self._ensure_column("series", "metadata_url", "TEXT")
            self._ensure_column("series", "metadata_chapter_count", "INTEGER")
            self._ensure_column("series", "preferred_translator", "TEXT NOT NULL DEFAULT 'auto'")
            self._ensure_column("series", "local_only", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column("series", "reading_list_data", "TEXT")
            self._ensure_column("series", "publication_status", "TEXT")
            self._ensure_column("series", "comic_type", "TEXT")
            self._ensure_column("series", "metadata_checked_at", "TEXT")
            self._ensure_column("series", "nsfw_choice", "TEXT NOT NULL DEFAULT 'auto'")
            if self._ensure_column("series", "nsfw", "INTEGER NOT NULL DEFAULT 0"):
                # Ask the catalogs again now instead of when the week is over.
                self._conn.execute("UPDATE series SET metadata_checked_at = NULL")
            self._ensure_column("chapters", "file_size", "INTEGER")
            # The volume a chapter came from, and whether its file is that whole volume.
            self._ensure_column("chapters", "volume", "TEXT")
            self._ensure_column("chapters", "whole_volume", "INTEGER NOT NULL DEFAULT 0")
            if self._ensure_column("chapters", "monitored", "INTEGER"):
                self._clear_errors_of_replaced_sources()
            # Chapters saved before single-chapter monitoring: the ones that were
            # never chosen for download stay unmonitored.
            self._conn.execute(
                """
                UPDATE chapters
                SET monitored = CASE WHEN status = 'skipped' THEN 0 ELSE 1 END
                WHERE monitored IS NULL
                """
            )
            for name, target in (
                ("idx_chapters_series_key", "chapters(series_id, chapter_key)"),
                ("idx_chapters_status", "chapters(status)"),
                ("idx_events_series", "events(series_id)"),
                ("idx_events_chapter", "events(chapter_id)"),
                ("idx_loose_files_series", "loose_files(series_id)"),
            ):
                self._conn.execute(f"CREATE INDEX IF NOT EXISTS {name} ON {target}")
            self._prune_events()
            self._conn.execute(
                """
                INSERT OR IGNORE INTO settings (key, value)
                VALUES ('default_naming_format', ?)
                """,
                (DEFAULT_NAMING_FORMAT,),
            )
            self._conn.execute(
                """
                INSERT OR IGNORE INTO settings (key, value)
                VALUES ('default_metadata_provider', 'anilist')
                """
            )
            self._conn.execute(
                """
                UPDATE settings
                SET value = ?
                WHERE key = 'default_naming_format' AND value = ?
                """,
                (DEFAULT_NAMING_FORMAT, LEGACY_DEFAULT_NAMING_FORMAT),
            )

    def _touch_chapters(self, series_id: int | None) -> None:
        if series_id is None:
            return
        self._revision_counter += 1
        self._chapter_revisions[int(series_id)] = self._revision_counter

    def _touch_all_chapters(self) -> None:
        self._chapter_revisions.clear()
        self._revision_epoch = uuid.uuid4().hex[:8]

    def _with_revision(self, series: dict[str, Any]) -> dict[str, Any]:
        revision = self._chapter_revisions.get(int(series["id"]), 0)
        series["chapters_revision"] = f"{self._revision_epoch}-{revision}"
        return mark_nsfw(series)

    def nsfw_series_ids(self) -> set[int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, source_url, backup_source_urls, nsfw, nsfw_choice FROM series"
            ).fetchall()
        return {int(row["id"]) for row in rows if mark_nsfw(self._row_to_dict(row))["nsfw"]}

    def _prune_events(self) -> None:
        self._conn.execute(
            """
            DELETE FROM events
            WHERE id <= (SELECT id FROM events ORDER BY id DESC LIMIT 1 OFFSET ?)
            """,
            (MAX_STORED_EVENTS,),
        )

    def _clear_errors_of_replaced_sources(self) -> None:
        """Earlier versions kept an error after its source was changed for another one."""
        rows = self._conn.execute(
            "SELECT id, source_url, last_error FROM series WHERE last_error LIKE 'All configured sources failed.%'"
        ).fetchall()
        for row in rows:
            host = urlparse(str(row["source_url"])).netloc
            if host and host not in str(row["last_error"]):
                self._conn.execute("UPDATE series SET last_error = NULL WHERE id = ?", (row["id"],))

    def _ensure_column(self, table: str, column: str, column_type: str) -> bool:
        """Add a column an older database lacks, and say whether it was missing."""
        rows = self._conn.execute(f"PRAGMA table_info({table})").fetchall()
        if column not in {str(row["name"]) for row in rows}:
            self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {column_type}")
            return True
        return False

    def create_series(self, payload: dict[str, Any]) -> dict[str, Any]:
        now = utc_now()
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO series (
                    title, source_url, folder, check_interval_minutes,
                    enabled, backfill_existing, initialized, created_at, naming_format,
                    poster_image_url, backup_source_urls, metadata_provider,
                    metadata_provider_override, metadata_id, metadata_title,
                    metadata_url, metadata_chapter_count, preferred_translator, local_only,
                    reading_list_data, nsfw_choice, bulk_source_url, release_search
                )
                VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    payload["title"],
                    payload["source_url"],
                    payload["folder"],
                    int(payload["check_interval_minutes"]),
                    1 if payload.get("enabled", True) else 0,
                    1 if payload.get("backfill_existing", False) else 0,
                    now,
                    payload.get("naming_format") or None,
                    payload.get("poster_image_url") or None,
                    serialize_backup_source_urls(payload.get("backup_source_urls")),
                    payload.get("metadata_provider") or None,
                    payload.get("metadata_provider_override") or None,
                    payload.get("metadata_id") or None,
                    payload.get("metadata_title") or None,
                    payload.get("metadata_url") or None,
                    payload.get("metadata_chapter_count"),
                    payload.get("preferred_translator") or "auto",
                    1 if payload.get("local_only", False) else 0,
                    json.dumps(payload.get("reading_list_data"), separators=(",", ":")) if payload.get("reading_list_data") else None,
                    payload.get("nsfw_choice") or "auto",
                    payload.get("bulk_source_url") or None,
                    payload.get("release_search") or "auto",
                ),
            )
            series_id = int(cur.lastrowid)
        self.add_event(series_id, None, "info", "Series added.")
        return self.get_series(series_id) or {}

    def update_series(self, series_id: int, payload: dict[str, Any]) -> dict[str, Any] | None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE series
                SET title = ?,
                    -- An error from the previous source says nothing about the new one.
                    last_error = CASE WHEN source_url = ? THEN last_error END,
                    source_url = ?,
                    folder = ?,
                    check_interval_minutes = ?,
                    enabled = ?,
                    backfill_existing = ?,
                    naming_format = ?,
                    poster_image_url = ?,
                    backup_source_urls = ?,
                    metadata_provider = ?,
                    metadata_provider_override = ?,
                    metadata_id = ?,
                    metadata_title = ?,
                    metadata_url = ?,
                    metadata_chapter_count = ?,
                    preferred_translator = ?,
                    local_only = ?,
                    reading_list_data = ?,
                    nsfw_choice = ?,
                    bulk_source_url = ?,
                    release_search = ?
                WHERE id = ?
                """,
                (
                    payload["title"],
                    payload["source_url"],
                    payload["source_url"],
                    payload["folder"],
                    int(payload["check_interval_minutes"]),
                    1 if payload.get("enabled", True) else 0,
                    1 if payload.get("backfill_existing", False) else 0,
                    payload.get("naming_format") or None,
                    payload.get("poster_image_url") or None,
                    serialize_backup_source_urls(payload.get("backup_source_urls")),
                    payload.get("metadata_provider") or None,
                    payload.get("metadata_provider_override") or None,
                    payload.get("metadata_id") or None,
                    payload.get("metadata_title") or None,
                    payload.get("metadata_url") or None,
                    payload.get("metadata_chapter_count"),
                    payload.get("preferred_translator") or "auto",
                    1 if payload.get("local_only", False) else 0,
                    json.dumps(payload.get("reading_list_data"), separators=(",", ":")) if payload.get("reading_list_data") else None,
                    payload.get("nsfw_choice") or "auto",
                    payload.get("bulk_source_url") or None,
                    payload.get("release_search") or "auto",
                    series_id,
                ),
            )
        self.add_event(series_id, None, "info", "Series settings updated.")
        return self.get_series(series_id)

    def list_series(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT
                    s.*,
                    {SERIES_COUNTS}
                FROM series s
                LEFT JOIN chapters c ON c.series_id = s.id
                GROUP BY s.id
                ORDER BY s.created_at DESC
                """
            ).fetchall()
        return [self._with_revision(self._row_to_dict(row)) for row in rows]

    def get_series(self, series_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                f"""
                SELECT
                    s.*,
                    {SERIES_COUNTS}
                FROM series s
                LEFT JOIN chapters c ON c.series_id = s.id
                WHERE s.id = ?
                GROUP BY s.id
                """,
                (series_id,),
            ).fetchone()
        return self._with_revision(self._row_to_dict(row)) if row else None

    def add_backup_source(self, series_id: int, url: str) -> None:
        with self._lock, self._conn:
            row = self._conn.execute("SELECT backup_source_urls FROM series WHERE id = ?", (series_id,)).fetchone()
            if row:
                urls = [*normalize_backup_source_urls(row["backup_source_urls"]), url]
                self._conn.execute(
                    "UPDATE series SET backup_source_urls = ? WHERE id = ?",
                    (serialize_backup_source_urls(urls), series_id),
                )

    def update_series_source(self, series_id: int, source_url: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE series SET source_url = ? WHERE id = ?",
                (source_url, series_id),
            )

    def set_series_enabled(self, series_id: int, enabled: bool) -> dict[str, Any] | None:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE series SET enabled = ? WHERE id = ?",
                (1 if enabled else 0, series_id),
            )
        self.add_event(
            series_id,
            None,
            "info",
            "Monitoring enabled." if enabled else "Monitoring paused.",
        )
        return self.get_series(series_id)

    def set_series_naming_format(
        self,
        series_id: int,
        naming_format: str | None,
    ) -> dict[str, Any] | None:
        cleaned = " ".join((naming_format or "").strip().split())
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE series SET naming_format = ? WHERE id = ?",
                (cleaned or None, series_id),
            )
        self.add_event(series_id, None, "info", "Series naming format updated.")
        return self.get_series(series_id)

    def set_series_poster(
        self,
        series_id: int,
        poster_image_url: str | None,
    ) -> dict[str, Any] | None:
        cleaned = str(poster_image_url or "").strip() or None
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE series SET poster_image_url = ? WHERE id = ?",
                (cleaned, series_id),
            )
        self.add_event(series_id, None, "info", "Series poster updated.")
        return self.get_series(series_id)

    def delete_series(self, series_id: int) -> None:
        with self._lock, self._conn:
            self._conn.execute("DELETE FROM series WHERE id = ?", (series_id,))
            self._chapter_revisions.pop(series_id, None)

    def reset_series(self, series_id: int) -> int:
        with self._lock, self._conn:
            downloading = self._conn.execute(
                "SELECT COUNT(*) FROM chapters WHERE series_id = ? AND status = 'downloading'",
                (series_id,),
            ).fetchone()[0]
            if int(downloading or 0):
                raise RuntimeError("Wait for active chapter downloads to finish before resetting this series.")
            removed = int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM chapters WHERE series_id = ?",
                    (series_id,),
                ).fetchone()[0]
                or 0
            )
            self._conn.execute("DELETE FROM events WHERE series_id = ?", (series_id,))
            self._conn.execute("DELETE FROM chapters WHERE series_id = ?", (series_id,))
            self._conn.execute(
                """
                UPDATE series
                SET initialized = 0, last_checked_at = NULL, last_error = NULL
                WHERE id = ?
                """,
                (series_id,),
            )
            self._touch_chapters(series_id)
        self.add_event(series_id, None, "info", f"Reset chapter index; cleared {removed} record(s).")
        return removed

    def record_check_start(self, series_id: int) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE series SET last_error = NULL WHERE id = ?",
                (series_id,),
            )

    def record_check_finish(self, series_id: int, error: str | None = None) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE series
                SET last_checked_at = ?, last_error = ?
                WHERE id = ?
                """,
                (utc_now(), error, series_id),
            )

    def set_initialized(self, series_id: int) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE series SET initialized = 1 WHERE id = ?",
                (series_id,),
            )

    def upsert_chapters(
        self,
        series_id: int,
        chapters: list[dict[str, Any]],
        status_for_new: str,
        *,
        monitor_new: bool | None = None,
        retry_failed: bool = True,
    ) -> list[dict[str, Any]]:
        """Save scanned chapters. A failed one that has a new address is queued again
        unless ``retry_failed`` is off."""
        monitored = status_for_new != "skipped" if monitor_new is None else monitor_new
        created: list[dict[str, Any]] = []
        now = utc_now()
        incoming_keys = {
            str(chapter["url"]): str(chapter["chapter_key"])
            for chapter in chapters
        }
        with self._lock, self._conn:
            index = ChapterIndex(
                dict(row)
                for row in self._conn.execute(
                    "SELECT * FROM chapters WHERE series_id = ? ORDER BY id",
                    (series_id,),
                ).fetchall()
            )
            for chapter in chapters:
                source_url = str(chapter["url"])
                chapter_key = str(chapter["chapter_key"])
                existing = index.match(source_url, chapter_key, incoming_keys)
                if existing:
                    url_owner = index.by_url.get(source_url)
                    if url_owner and url_owner["id"] != existing["id"]:
                        continue
                    recovered = (
                        retry_failed
                        and existing["status"] == "failed"
                        and source_url != existing["source_url"]
                    )
                    values = {
                        "source_url": source_url,
                        "chapter_key": chapter_key,
                        "sort_key": float(chapter.get("sort_key") or 0),
                        "display_title": chapter["title"],
                        "status": "pending" if recovered else existing["status"],
                        "error": None if recovered else existing["error"],
                    }
                    if any(existing[name] != value for name, value in values.items()):
                        self._conn.execute(
                            """
                            UPDATE chapters
                            SET source_url = :source_url, chapter_key = :chapter_key,
                                sort_key = :sort_key, display_title = :display_title,
                                status = :status, error = :error
                            WHERE id = :id
                            """,
                            {**values, "id": int(existing["id"])},
                        )
                        index.update(existing, values)
                        self._touch_chapters(series_id)
                    continue
                cur = self._conn.execute(
                    """
                    INSERT OR IGNORE INTO chapters (
                        series_id, source_url, chapter_key, sort_key, display_title,
                        status, discovered_at, monitored
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        series_id,
                        source_url,
                        chapter_key,
                        float(chapter.get("sort_key") or 0),
                        chapter["title"],
                        status_for_new,
                        now,
                        1 if monitored else 0,
                    ),
                )
                if cur.rowcount:
                    row = self._conn.execute(
                        "SELECT * FROM chapters WHERE id = ?",
                        (int(cur.lastrowid),),
                    ).fetchone()
                    index.add(dict(row))
                    created.append(self._row_to_dict(row))
            if created:
                self._touch_chapters(series_id)
        return created

    def list_chapters(self, series_id: int) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT *
                FROM chapters
                WHERE series_id = ?
                ORDER BY sort_key DESC, discovered_at DESC
                """,
                (series_id,),
            ).fetchall()
        return [self._row_to_dict(row) for row in rows]

    def pending_chapters(self, series_id: int | None = None) -> list[dict[str, Any]]:
        query = "SELECT * FROM chapters WHERE status = 'pending'"
        params: tuple[Any, ...] = ()
        if series_id is not None:
            query += " AND series_id = ?"
            params = (series_id,)
        query += " ORDER BY sort_key DESC, discovered_at DESC"
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
        return [self._row_to_dict(row) for row in rows]

    def highest_sort_key(self, series_id: int) -> float:
        with self._lock:
            row = self._conn.execute(
                "SELECT MAX(sort_key) FROM chapters WHERE series_id = ?",
                (series_id,),
            ).fetchone()
        return float(row[0] or 0)

    def series_with_pending_chapters(self) -> list[int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT DISTINCT series_id FROM chapters WHERE status = 'pending' ORDER BY series_id"
            ).fetchall()
        return [int(row[0]) for row in rows]

    def chapter_file_owners(self, cbz_path: str) -> list[int]:
        """Return chapters recorded at this path, ignoring case for shared Windows folders."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, cbz_path FROM chapters WHERE length(cbz_path) = ?",
                (len(cbz_path),),
            ).fetchall()
        wanted = cbz_path.casefold()
        return [int(row["id"]) for row in rows if str(row["cbz_path"]).casefold() == wanted]

    def recorded_paths(self) -> set[str]:
        """Every path a chapter points at, in one letter case for shared Windows folders."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT cbz_path FROM chapters WHERE cbz_path IS NOT NULL AND cbz_path != ''"
            ).fetchall()
        return {str(row[0]).casefold() for row in rows}

    # ---------- files without a chapter ----------

    def list_loose_files(self, series_id: int) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT * FROM loose_files WHERE series_id = ? ORDER BY path COLLATE NOCASE", (series_id,)
            ).fetchall()
        return [{**dict(row), "info": json.loads(row["info"]), "left_alone": bool(row["left_alone"])} for row in rows]

    def save_loose_files(self, series_id: int, files: list[dict[str, Any]]) -> None:
        """Replace what is known about a series' loose files, keeping the ones left alone."""
        with self._lock, self._conn:
            recorded = self.recorded_paths()
            left_alone = {
                str(row[0])
                for row in self._conn.execute(
                    "SELECT path FROM loose_files WHERE series_id = ? AND left_alone = 1", (series_id,)
                )
            }
            self._conn.execute("DELETE FROM loose_files WHERE series_id = ?", (series_id,))
            if not self._row_exists("series", series_id):
                return
            self._conn.executemany(
                """
                INSERT OR REPLACE INTO loose_files (path, series_id, size, modified_at, page_count, info, left_alone)
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                [
                    (
                        item["path"],
                        series_id,
                        item["size"],
                        item["modified_at"],
                        item["page_count"],
                        json.dumps(item["info"]),
                        1 if item["path"] in left_alone else 0,
                    )
                    for item in files
                    if str(item["path"]).casefold() not in recorded
                ],
            )

    def leave_loose_files(self, series_id: int, paths: list[str]) -> None:
        with self._lock, self._conn:
            self._conn.executemany(
                "UPDATE loose_files SET left_alone = 1 WHERE series_id = ? AND path = ?",
                [(series_id, path) for path in paths],
            )

    # ---------- folders that are not in the library ----------

    def list_found_folders(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute("SELECT * FROM found_folders ORDER BY title COLLATE NOCASE, path").fetchall()
        return [self._found_folder(row) for row in rows]

    def count_found_folders(self) -> int:
        with self._lock:
            return int(self._conn.execute("SELECT COUNT(*) FROM found_folders WHERE hidden = 0").fetchone()[0])

    def get_found_folder(self, path: str) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute("SELECT * FROM found_folders WHERE path = ?", (path,)).fetchone()
        return self._found_folder(row) if row else None

    def _found_folder(self, row: sqlite3.Row) -> dict[str, Any]:
        return {
            **dict(row),
            "numbers": json.loads(row["numbers"]),
            "match": json.loads(row["match"]) if row["match"] else None,
            "candidates": json.loads(row["candidates"]),
            "hidden": bool(row["hidden"]),
        }

    def save_found_folder(self, path: str, title: str, file_count: int, numbers: list[str]) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO found_folders (path, title, file_count, numbers) VALUES (?, ?, ?, ?)
                ON CONFLICT(path) DO UPDATE SET file_count = excluded.file_count, numbers = excluded.numbers
                """,
                (path, title, file_count, json.dumps(numbers)),
            )

    def set_found_match(
        self, path: str, state: str, match: dict[str, Any] | None, candidates: list[dict[str, Any]] | None = None
    ) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE found_folders
                SET state = ?, match = ?, candidates = COALESCE(?, candidates), searched_at = ?
                WHERE path = ?
                """,
                (
                    state,
                    json.dumps(match) if match else None,
                    None if candidates is None else json.dumps(candidates),
                    utc_now(),
                    path,
                ),
            )

    def set_found_candidates(self, path: str, candidates: list[dict[str, Any]]) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE found_folders SET candidates = ? WHERE path = ?", (json.dumps(candidates), path)
            )

    def hide_found_folder(self, path: str, hidden: bool) -> bool:
        with self._lock, self._conn:
            return bool(
                self._conn.execute(
                    "UPDATE found_folders SET hidden = ? WHERE path = ?", (1 if hidden else 0, path)
                ).rowcount
            )

    def forget_found_folders(self, paths: list[str]) -> None:
        with self._lock, self._conn:
            self._conn.executemany("DELETE FROM found_folders WHERE path = ?", [(path,) for path in paths])

    def downloaded_files(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, series_id, chapter_key, cbz_path, downloaded_at, whole_volume FROM chapters
                WHERE status = 'downloaded' AND cbz_path IS NOT NULL AND cbz_path != ''
                """
            ).fetchall()
        return [dict(row) for row in rows]

    def leave_out_missing(self, series_id: int) -> int:
        """Keep a scan from downloading the chapters an imported folder did not have."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                UPDATE chapters SET error = ?
                WHERE series_id = ? AND monitored = 1 AND status = 'skipped' AND error IS NULL
                """,
                (NOT_IMPORTED, series_id),
            )
            if cur.rowcount:
                self._touch_chapters(series_id)
            return int(cur.rowcount)

    def monitor_downloaded(self, series_id: int) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE chapters SET monitored = 1 WHERE series_id = ? AND status = 'downloaded'", (series_id,)
            )
            self._touch_chapters(series_id)

    def mark_files_gone(self, series_id: int, files: list[dict[str, Any]], *, stop_monitoring: bool = False) -> int:
        """Show chapters as missing. The reason keeps a scan from downloading them unasked."""
        changed = 0
        with self._lock, self._conn:
            for item in files:
                changed += self._conn.execute(
                    """
                    UPDATE chapters
                    SET status = 'skipped', error = ?, cbz_path = NULL, file_size = NULL,
                        page_count = 0, downloaded_at = NULL, volume = NULL, whole_volume = 0,
                        monitored = CASE WHEN ? THEN 0 ELSE monitored END
                    WHERE id = ? AND series_id = ? AND status = 'downloaded' AND downloaded_at IS ?
                    """,
                    (FILE_GONE, 1 if stop_monitoring else 0, item["id"], series_id, item["downloaded_at"]),
                ).rowcount
            if changed:
                self._touch_chapters(series_id)
        return changed

    def remove_unlisted(self, series_id: int, chapters: list[dict[str, Any]]) -> int:
        """Forget wanted chapters without a file, unless something else changed them meanwhile."""
        removed = 0
        with self._lock, self._conn:
            for item in chapters:
                removed += self._conn.execute(
                    """
                    DELETE FROM chapters
                    WHERE id = ? AND series_id = ? AND status = ?
                      AND status IN ('pending', 'failed', 'skipped')
                    """,
                    (item["id"], series_id, item["status"]),
                ).rowcount
            if removed:
                self._touch_chapters(series_id)
        return removed

    def link_files(self, series_id: int, files: list[dict[str, Any]]) -> int:
        """Point chapters at files found on disk, unless something else changed them meanwhile."""
        changed = 0
        with self._lock, self._conn:
            for item in files:
                changed += self._conn.execute(
                    """
                    UPDATE chapters
                    SET status = 'downloaded', error = NULL, cbz_path = :path, file_size = :size,
                        page_count = :pages, downloaded_at = :saved_at,
                        volume = :volume, whole_volume = :whole_volume
                    WHERE id = :id AND series_id = :series_id
                      AND status = :was_status AND downloaded_at IS :was_saved_at
                    """,
                    {"volume": None, "whole_volume": 0, **item, "series_id": series_id},
                ).rowcount
            if changed:
                self._touch_chapters(series_id)
        return changed

    def chapters_missing_file_size(self) -> list[tuple[int, str]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, cbz_path FROM chapters
                WHERE file_size IS NULL AND cbz_path IS NOT NULL AND cbz_path != ''
                ORDER BY id
                """
            ).fetchall()
        return [(int(row["id"]), str(row["cbz_path"])) for row in rows]

    def set_file_sizes(self, sizes: list[tuple[int, str, int]]) -> None:
        """Record sizes as (chapter id, path, bytes); the path guards against replaced rows."""
        if not sizes:
            return
        with self._lock, self._conn:
            self._conn.executemany(
                "UPDATE chapters SET file_size = ? WHERE id = ? AND cbz_path = ?",
                [(size, chapter_id, path) for chapter_id, path, size in sizes],
            )
            self._touch_all_chapters()

    def recover_interrupted_downloads(self) -> dict[int, int]:
        with self._lock, self._conn:
            rows = self._conn.execute(
                """
                SELECT series_id, COUNT(*) AS chapter_count
                FROM chapters
                WHERE status = 'downloading'
                GROUP BY series_id
                """
            ).fetchall()
            recovered = {
                int(row["series_id"]): int(row["chapter_count"])
                for row in rows
            }
            if recovered:
                self._conn.execute(
                    """
                    UPDATE chapters
                    SET status = 'pending', error = NULL
                    WHERE status = 'downloading'
                    """
                )
                for series_id in recovered:
                    self._touch_chapters(series_id)
        return recovered

    def list_queue_items(
        self,
        statuses: tuple[str, ...],
        *,
        series_id: int | None = None,
        limit: int | None = None,
        without: Iterable[int] = (),
    ) -> list[dict[str, Any]]:
        clean_statuses = tuple(str(status).strip().lower() for status in statuses if str(status).strip())
        if not clean_statuses:
            return []

        placeholders = ",".join("?" for _ in clean_statuses)
        query = f"""
            SELECT
                c.*,
                s.title AS series_title,
                s.source_url AS series_source_url,
                s.backup_source_urls
            FROM chapters c
            JOIN series s ON s.id = c.series_id
            WHERE c.status IN ({placeholders}) AND {leave_out("c.series_id", without)}
        """
        params: list[Any] = [*clean_statuses]
        if series_id is not None:
            query += " AND c.series_id = ?"
            params.append(series_id)
        query += " ORDER BY c.sort_key DESC, c.discovered_at ASC"
        if limit is not None and limit > 0:
            query += " LIMIT ?"
            params.append(int(limit))
        with self._lock:
            rows = self._conn.execute(query, tuple(params)).fetchall()
        return [self._row_to_dict(row) for row in rows]

    def get_chapter(self, chapter_id: int) -> dict[str, Any] | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT * FROM chapters WHERE id = ?",
                (chapter_id,),
            ).fetchone()
        return self._row_to_dict(row) if row else None

    def set_chapter_status(
        self,
        chapter_id: int,
        status: str,
        *,
        cbz_path: str | None = None,
        page_count: int | None = None,
        file_size: int | None = None,
        error: str | None = None,
    ) -> None:
        downloaded_at = utc_now() if status == "downloaded" else None
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE chapters
                SET status = ?,
                    cbz_path = COALESCE(?, cbz_path),
                    page_count = COALESCE(?, page_count),
                    file_size = COALESCE(?, file_size),
                    downloaded_at = COALESCE(?, downloaded_at),
                    volume = CASE WHEN ? IS NULL THEN volume END,
                    whole_volume = CASE WHEN ? IS NULL THEN whole_volume ELSE 0 END,
                    error = ?
                WHERE id = ?
                """,
                (status, cbz_path, page_count, file_size, downloaded_at, cbz_path, cbz_path, error, chapter_id),
            )
            self._touch_chapter(chapter_id)

    def _touch_chapter(self, chapter_id: int) -> None:
        row = self._conn.execute(
            "SELECT series_id FROM chapters WHERE id = ?",
            (chapter_id,),
        ).fetchone()
        if row:
            self._touch_chapters(int(row["series_id"]))

    def mark_chapter_pending(self, chapter_id: int, *, replace_file: bool = False) -> dict[str, Any] | None:
        """Queue one chapter. ``replace_file`` also accepts one that already has a file."""
        statuses = "'failed', 'skipped', 'downloaded'" if replace_file else "'failed', 'skipped'"
        with self._lock, self._conn:
            self._conn.execute(
                f"""
                UPDATE chapters
                SET status = 'pending', error = NULL, monitored = 1
                WHERE id = ? AND status IN ({statuses})
                """,
                (chapter_id,),
            )
            self._touch_chapter(chapter_id)
        return self.get_chapter(chapter_id)

    def mark_missing_pending(self, series_id: int) -> int:
        """Queue every monitored chapter that has no file."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                UPDATE chapters
                SET status = 'pending', error = NULL
                WHERE series_id = ? AND monitored = 1 AND status IN ('failed', 'skipped') AND error IS NOT ?
                """,
                (series_id, IN_RELEASE),
            )
            self._touch_chapters(series_id)
            return int(cur.rowcount)

    def queue_newly_monitored(self, series_id: int) -> int:
        """Queue monitored chapters that were never tried, leaving failures and removals alone."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                UPDATE chapters
                SET status = 'pending'
                WHERE series_id = ? AND monitored = 1 AND status = 'skipped' AND error IS NULL
                """,
                (series_id,),
            )
            if cur.rowcount:
                self._touch_chapters(series_id)
            return int(cur.rowcount)

    def set_chapters_monitored(self, chapter_ids: list[int], monitored: bool) -> int:
        """Change monitoring only: files stay, and a new choice clears an old queue removal."""
        clean_ids = sorted({int(chapter_id) for chapter_id in chapter_ids if int(chapter_id) > 0})
        changed = 0
        with self._lock, self._conn:
            for chapter_id in clean_ids:
                cur = self._conn.execute(
                    """
                    UPDATE chapters
                    SET monitored = ?, error = CASE WHEN error IN (?, ?) THEN NULL ELSE error END
                    WHERE id = ? AND monitored != ?
                    """,
                    (1 if monitored else 0, REMOVED_FROM_QUEUE, NOT_IMPORTED, chapter_id, 1 if monitored else 0),
                )
                if cur.rowcount:
                    changed += 1
                    self._touch_chapter(chapter_id)
        return changed

    def apply_monitor_choice(self, series_id: int, choice: str) -> None:
        """Apply "all", "new" or "none" from the Monitor menu to the chapters already listed."""
        with self._lock, self._conn:
            if choice == "all":
                self._conn.execute(
                    """
                    UPDATE chapters
                    SET monitored = 1, error = CASE WHEN error IN (?, ?) THEN NULL ELSE error END
                    WHERE series_id = ?
                    """,
                    (REMOVED_FROM_QUEUE, NOT_IMPORTED, series_id),
                )
            elif choice == "new":
                self._conn.execute(
                    """
                    UPDATE chapters SET monitored = 0
                    WHERE series_id = ? AND status IN ('failed', 'skipped')
                    """,
                    (series_id,),
                )
            self._touch_chapters(series_id)

    def move_chapters(self, addresses: dict[int, str]) -> int:
        """Download waiting chapters from other addresses: chapter id -> address."""
        with self._lock, self._conn:
            moved = 0
            for chapter_id, url in addresses.items():
                moved += self._conn.execute(
                    "UPDATE chapters SET moved_url = ? WHERE id = ? AND status = 'pending'", (url, chapter_id)
                ).rowcount
                self._touch_chapter(chapter_id)
            return moved

    def remove_from_queue(self, chapter_id: int) -> bool:
        """Take a waiting chapter out of the queue. One that already has a file keeps it."""
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                UPDATE chapters
                SET status = CASE WHEN cbz_path != '' AND downloaded_at IS NOT NULL THEN 'downloaded' ELSE 'skipped' END,
                    error = CASE WHEN cbz_path != '' AND downloaded_at IS NOT NULL THEN NULL ELSE ? END
                WHERE id = ? AND status IN ('pending', 'downloading')
                """,
                (REMOVED_FROM_QUEUE, chapter_id),
            )
            self._touch_chapter(chapter_id)
            return bool(cur.rowcount)

    def list_wanted(self, *, without: Iterable[int] = ()) -> list[dict[str, Any]]:
        """Every monitored chapter without a file, across the library."""
        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT c.*, s.title AS series_title, s.enabled AS series_enabled,
                       s.source_url AS series_source_url, s.local_only AS local_only
                FROM chapters c
                JOIN series s ON s.id = c.series_id
                WHERE c.monitored = 1 AND c.status IN ('failed', 'skipped') AND c.error IS NOT ?
                    AND {leave_out('c.series_id', without)}
                ORDER BY s.title COLLATE NOCASE, c.sort_key DESC, c.id
                """,
                (IN_RELEASE,),
            ).fetchall()
        return [self._row_to_dict(row) for row in rows]

    def missing_file_counts(self) -> dict[int, int]:
        """Downloaded chapters whose file could not be measured, by series."""
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT series_id, COUNT(*) FROM chapters
                WHERE status = 'downloaded' AND file_size IS NULL
                GROUP BY series_id
                """
            ).fetchall()
        return {int(row[0]): int(row[1]) for row in rows}

    def library_counts(self, being_read: int = 0, *, without: Iterable[int] = ()) -> dict[str, int]:
        """Numbers for the menu badges. Nothing is missing yet from a series whose files are being read."""
        with self._lock:
            row = self._conn.execute(
                f"""
                SELECT
                    COALESCE(SUM(monitored = 1 AND status IN ('failed', 'skipped') AND error IS NOT ?), 0) AS wanted,
                    COALESCE(SUM(status IN ('pending', 'downloading')), 0) AS queue
                FROM chapters
                WHERE series_id != ? AND {leave_out("series_id", without)}
                """,
                (IN_RELEASE, being_read),
            ).fetchone()
        return {"wanted": int(row["wanted"]), "queue": int(row["queue"]) + len(self.list_releases(without=without))}

    # ---------- torrents and Usenet ----------

    def add_release(self, series_id: int, values: dict[str, Any]) -> dict[str, Any]:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                INSERT INTO releases (series_id, title, label, protocol, indexer, client_id, size, chapters, fill_rest, confirm, automatic, created_at)
                VALUES (:series_id, :title, :label, :protocol, :indexer, :client_id, :size, :chapters, :fill_rest, :confirm, :automatic, :created_at)
                """,
                {
                    **values,
                    "series_id": series_id,
                    "chapters": json.dumps(values["chapters"]),
                    "fill_rest": 1 if values["fill_rest"] else 0,
                    "confirm": 1 if values["confirm"] else 0,
                    "automatic": 1 if values["automatic"] else 0,
                    "created_at": utc_now(),
                },
            )
            release_id = int(cur.lastrowid)
        return self.get_release(release_id) or {}

    def _release(self, row: sqlite3.Row) -> dict[str, Any]:
        return {**dict(row), "chapters": json.loads(row["chapters"]), "files": json.loads(row["files"])}

    def list_releases(self, *, without: Iterable[int] = ()) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                f"""
                SELECT r.*, s.title AS series_title FROM releases r JOIN series s ON s.id = r.series_id
                WHERE {leave_out("r.series_id", without)} ORDER BY r.id
                """
            ).fetchall()
        return [self._release(row) for row in rows]

    def get_release(self, release_id: int) -> dict[str, Any] | None:
        return next((item for item in self.list_releases() if item["id"] == release_id), None)

    def update_release(self, release_id: int, **values: Any) -> None:
        """Change a release. One that was removed meanwhile stays removed."""
        saved = {name: json.dumps(value) if name in {"chapters", "files"} else value for name, value in values.items()}
        columns = ", ".join(f"{name} = :{name}" for name in saved)
        with self._lock, self._conn:
            self._conn.execute(f"UPDATE releases SET {columns} WHERE id = :release_id", {**saved, "release_id": release_id})

    def delete_release(self, release_id: int) -> bool:
        with self._lock, self._conn:
            return bool(self._conn.execute("DELETE FROM releases WHERE id = ?", (release_id,)).rowcount)

    def reserve_chapters(self, series_id: int, chapter_keys: Iterable[str]) -> int:
        """Leave these chapters to a release, unless one is already being downloaded."""
        keys = set(chapter_keys)
        return self._mark_release_chapters(series_id, keys, IN_RELEASE, "(status = 'pending' OR (monitored = 1 AND status IN ('failed', 'skipped')))")

    def give_back_chapters(self, series_id: int, chapter_keys: Iterable[str], reason: str, *, queue: bool = False) -> int:
        """List chapters as missing again after a release did not bring them, or queue them for their site."""
        condition = f"status = 'skipped' AND error = '{IN_RELEASE}'"
        if queue:
            return self._mark_release_chapters(series_id, set(chapter_keys), None, condition, status="pending")
        return self._mark_release_chapters(series_id, set(chapter_keys), reason, condition)

    def refuse_release(self, series_id: int, title: str) -> None:
        """Never choose this release by itself again."""
        with self._lock, self._conn:
            if self._row_exists("series", series_id):
                self._conn.execute("INSERT OR IGNORE INTO refused_releases (series_id, title) VALUES (?, ?)", (series_id, title.casefold()))

    def refused_releases(self, series_id: int) -> set[str]:
        with self._lock:
            return {row["title"] for row in self._conn.execute("SELECT title FROM refused_releases WHERE series_id = ?", (series_id,))}

    def save_release_search(self, series_id: int, to_check: dict[str, int] | None, *, searched: bool = False) -> None:
        """Remember what an automatic search left for the person, and when it was."""
        with self._lock, self._conn:
            self._conn.execute(
                "UPDATE series SET releases_to_check = ?, releases_searched_at = COALESCE(?, releases_searched_at) WHERE id = ?",
                (json.dumps(to_check) if to_check else None, utc_now() if searched else None, series_id),
            )

    def _mark_release_chapters(self, series_id: int, keys: set[str], error: str | None, condition: str, *, status: str = "skipped") -> int:
        changed = 0
        with self._lock, self._conn:
            rows = self._conn.execute(
                f"SELECT id, chapter_key FROM chapters WHERE series_id = ? AND {condition}", (series_id,)
            ).fetchall()
            for row in rows:
                if canonical_chapter_key(row["chapter_key"]) in keys:
                    changed += self._conn.execute(
                        "UPDATE chapters SET status = ?, error = ? WHERE id = ?", (status, error, row["id"])
                    ).rowcount
            if changed:
                self._touch_chapters(series_id)
        return changed

    def reserved_chapters(self) -> dict[int, set[str]]:
        with self._lock:
            rows = self._conn.execute("SELECT series_id, chapter_key FROM chapters WHERE error = ?", (IN_RELEASE,)).fetchall()
        found: dict[int, set[str]] = {}
        for row in rows:
            found.setdefault(int(row["series_id"]), set()).add(canonical_chapter_key(row["chapter_key"]))
        return found

    def set_publication_info(self, series_id: int, status: str, comic_type: str, nsfw: bool | None = None) -> None:
        """Save catalog details, keeping the last known ones when a lookup has none."""
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE series
                SET publication_status = COALESCE(NULLIF(?, ''), publication_status),
                    comic_type = COALESCE(NULLIF(?, ''), comic_type),
                    nsfw = COALESCE(?, nsfw),
                    metadata_checked_at = ?
                WHERE id = ?
                """,
                (status, comic_type, None if nsfw is None else int(nsfw), utc_now(), series_id),
            )

    def clear_publication_info(self, series_id: int) -> None:
        """Forget catalog details after the series is matched to another entry."""
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE series
                SET publication_status = NULL, comic_type = NULL, nsfw = 0, metadata_checked_at = NULL
                WHERE id = ?
                """,
                (series_id,),
            )

    def mark_failed_pending(self, series_id: int) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                UPDATE chapters
                SET status = 'pending', error = NULL
                WHERE series_id = ? AND status = 'failed'
                """,
                (series_id,),
            )
            self._touch_chapters(series_id)
            return int(cur.rowcount)

    def mark_selected_pending(self, series_id: int, chapter_ids: list[int]) -> int:
        clean_ids = sorted({int(chapter_id) for chapter_id in chapter_ids if int(chapter_id) > 0})
        if not clean_ids:
            return 0
        placeholders = ",".join("?" for _ in clean_ids)
        with self._lock, self._conn:
            cur = self._conn.execute(
                f"""
                UPDATE chapters
                SET status = 'pending', error = NULL, monitored = 1
                WHERE series_id = ?
                  AND id IN ({placeholders})
                  AND status IN ('failed', 'skipped')
                """,
                (series_id, *clean_ids),
            )
            self._touch_chapters(series_id)
            return int(cur.rowcount)

    def get_default_naming_format(self) -> str:
        return self.get_setting("default_naming_format") or DEFAULT_NAMING_FORMAT

    def get_setting(self, key: str) -> str | None:
        with self._lock:
            row = self._conn.execute(
                "SELECT value FROM settings WHERE key = ?",
                (key,),
            ).fetchone()
        return str(row["value"]) if row else None

    def set_setting(self, key: str, value: str) -> None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                INSERT INTO settings (key, value)
                VALUES (?, ?)
                ON CONFLICT(key) DO UPDATE SET value = excluded.value
                """,
                (key, value),
            )

    def add_event_once(self, series_id: int | None, level: str, message: str) -> None:
        """Add an event unless the same one was added in the last day."""
        since = (datetime.now(timezone.utc) - timedelta(days=1)).isoformat(timespec="seconds")
        with self._lock:
            row = self._conn.execute(
                "SELECT 1 FROM events WHERE series_id IS ? AND message = ? AND created_at > ?",
                (series_id, message, since),
            ).fetchone()
        if row is None:
            self.add_event(series_id, None, level, message)

    def add_event(
        self,
        series_id: int | None,
        chapter_id: int | None,
        level: str,
        message: str,
    ) -> None:
        with self._lock, self._conn:
            # The series or chapter can be deleted while its work is still finishing.
            if series_id is not None and not self._row_exists("series", series_id):
                return
            if chapter_id is not None and not self._row_exists("chapters", chapter_id):
                chapter_id = None
            self._conn.execute(
                """
                INSERT INTO events (series_id, chapter_id, level, message, created_at)
                VALUES (?, ?, ?, ?, ?)
                """,
                (series_id, chapter_id, level, message, utc_now()),
            )
            self._events_until_prune -= 1
            if self._events_until_prune <= 0:
                self._events_until_prune = EVENT_PRUNE_INTERVAL
                self._prune_events()

    def _row_exists(self, table: str, row_id: int) -> bool:
        row = self._conn.execute(f"SELECT 1 FROM {table} WHERE id = ?", (row_id,)).fetchone()
        return row is not None

    def export_library_snapshot(self) -> dict[str, Any]:
        with self._lock:
            settings = [
                self._row_to_dict(row)
                for row in self._conn.execute(
                    "SELECT key, value FROM settings ORDER BY key"
                ).fetchall()
                if row["key"] not in SECRET_SETTINGS
            ]
            series = [
                self._row_to_dict(row)
                for row in self._conn.execute(
                    "SELECT * FROM series ORDER BY id"
                ).fetchall()
            ]
            chapters = [
                self._row_to_dict(row)
                for row in self._conn.execute(
                    "SELECT * FROM chapters ORDER BY id"
                ).fetchall()
            ]
            events = [
                self._row_to_dict(row)
                for row in self._conn.execute(
                    "SELECT * FROM events ORDER BY id"
                ).fetchall()
            ]

        return {
            "app_name": "Sakurarr",
            "schema_version": SNAPSHOT_SCHEMA_VERSION,
            "exported_at": utc_now(),
            "settings": settings,
            "series": series,
            "chapters": chapters,
            "events": events,
        }

    def validate_library_snapshot(self, payload: dict[str, Any]) -> None:
        self._normalize_snapshot(payload)

    def import_library_snapshot(self, payload: dict[str, Any]) -> dict[str, int]:
        snapshot = self._normalize_snapshot(payload)

        with self._lock, self._conn:
            self._conn.execute("DELETE FROM events")
            self._conn.execute("DELETE FROM chapters")
            self._conn.execute("DELETE FROM series")
            secret = ", ".join("?" for _ in SECRET_SETTINGS)
            self._conn.execute(f"DELETE FROM settings WHERE key NOT IN ({secret})", SECRET_SETTINGS)
            self._touch_all_chapters()

            if snapshot["settings"]:
                self._conn.executemany(
                    "INSERT INTO settings (key, value) VALUES (?, ?)",
                    [
                        (row["key"], row["value"])
                        for row in snapshot["settings"]
                        if row["key"] not in SECRET_SETTINGS
                    ],
                )

            if snapshot["series"]:
                self._conn.executemany(
                    """
                    INSERT INTO series (
                        id, title, source_url, folder, check_interval_minutes,
                        enabled, backfill_existing, initialized, created_at,
                        last_checked_at, last_error, naming_format, poster_image_url,
                        backup_source_urls, metadata_provider, metadata_provider_override,
                        metadata_id, metadata_title, metadata_url, metadata_chapter_count,
                        preferred_translator, local_only, reading_list_data,
                        publication_status, comic_type, nsfw, nsfw_choice,
                        bulk_source_url, release_search
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            row["id"],
                            row["title"],
                            row["source_url"],
                            row["folder"],
                            row["check_interval_minutes"],
                            1 if row["enabled"] else 0,
                            1 if row["backfill_existing"] else 0,
                            1 if row["initialized"] else 0,
                            row["created_at"],
                            row["last_checked_at"],
                            row["last_error"],
                            row["naming_format"],
                            row.get("poster_image_url"),
                            serialize_backup_source_urls(row.get("backup_source_urls")),
                            row.get("metadata_provider"),
                            row.get("metadata_provider_override"),
                            row.get("metadata_id"),
                            row.get("metadata_title"),
                            row.get("metadata_url"),
                            row.get("metadata_chapter_count"),
                            row.get("preferred_translator") or "auto",
                            1 if row.get("local_only", False) else 0,
                            json.dumps(row.get("reading_list_data"), separators=(",", ":")) if row.get("reading_list_data") else None,
                            row.get("publication_status"),
                            row.get("comic_type"),
                            1 if row["nsfw"] else 0,
                            row["nsfw_choice"],
                            row["bulk_source_url"],
                            row["release_search"],
                        )
                        for row in snapshot["series"]
                    ],
                )

            if snapshot["chapters"]:
                self._conn.executemany(
                    """
                    INSERT INTO chapters (
                        id, series_id, source_url, chapter_key, sort_key, display_title,
                        status, cbz_path, page_count, discovered_at, downloaded_at, error,
                        monitored, volume, whole_volume
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            row["id"],
                            row["series_id"],
                            row["source_url"],
                            row["chapter_key"],
                            row["sort_key"],
                            row["display_title"],
                            row["status"],
                            row["cbz_path"],
                            row["page_count"],
                            row["discovered_at"],
                            row["downloaded_at"],
                            row["error"],
                            1 if row["monitored"] else 0,
                            row["volume"],
                            1 if row["whole_volume"] else 0,
                        )
                        for row in snapshot["chapters"]
                    ],
                )

            if snapshot["events"]:
                self._conn.executemany(
                    """
                    INSERT INTO events (
                        id, series_id, chapter_id, level, message, created_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?)
                    """,
                    [
                        (
                            row["id"],
                            row["series_id"],
                            row["chapter_id"],
                            row["level"],
                            row["message"],
                            row["created_at"],
                        )
                        for row in snapshot["events"]
                    ],
                )

            self._conn.execute(
                """
                INSERT OR IGNORE INTO settings (key, value)
                VALUES ('default_naming_format', ?)
                """,
                (DEFAULT_NAMING_FORMAT,),
            )
            self._conn.execute(
                """
                UPDATE settings
                SET value = ?
                WHERE key = 'default_naming_format' AND value = ?
                """,
                (DEFAULT_NAMING_FORMAT, LEGACY_DEFAULT_NAMING_FORMAT),
            )

        return {
            "series": len(snapshot["series"]),
            "chapters": len(snapshot["chapters"]),
            "events": len(snapshot["events"]),
            "settings": len(snapshot["settings"]),
        }

    def list_events(
        self,
        limit: int = 100,
        series_id: int | None = None,
        *,
        kind: str = "all",
        before_id: int | None = None,
        without: Iterable[int] = (),
    ) -> list[dict[str, Any]]:
        conditions = [EVENT_FILTERS[kind], leave_out("e.series_id", without)]
        params: list[Any] = []
        if series_id is not None:
            conditions.append("e.series_id = ?")
            params.append(series_id)
        if before_id is not None:
            conditions.append("e.id < ?")
            params.append(before_id)
        query = f"""
            SELECT e.*, s.title AS series_title, c.display_title AS chapter_title,
                   c.chapter_key AS chapter_key
            FROM events e
            LEFT JOIN series s ON s.id = e.series_id
            LEFT JOIN chapters c ON c.id = e.chapter_id
            WHERE {" AND ".join(conditions)}
            ORDER BY e.id DESC
            LIMIT ?
        """
        with self._lock:
            rows = self._conn.execute(query, (*params, limit)).fetchall()
        return [self._row_to_dict(row) for row in rows]

    def _normalize_snapshot(self, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("Imported library must be a JSON object.")
        version = payload.get("schema_version")
        required = ("settings", "series", "chapters")
        if not isinstance(version, int) or any(name not in payload for name in required):
            raise ValueError("This file is not a Sakurarr library export. Nothing was changed.")
        if version > SNAPSHOT_SCHEMA_VERSION:
            raise ValueError(
                "This export came from a newer Sakurarr version. Update Sakurarr before importing it."
            )

        settings = self._normalize_settings_rows(payload.get("settings", []))
        series = self._normalize_series_rows(payload.get("series", []))
        series_ids = {row["id"] for row in series}
        chapters = self._normalize_chapter_rows(payload.get("chapters", []), series_ids)
        chapter_ids = {row["id"] for row in chapters}
        events = self._normalize_event_rows(
            payload.get("events", []),
            series_ids,
            chapter_ids,
        )

        return {
            "settings": settings,
            "series": series,
            "chapters": chapters,
            "events": events,
        }

    def _normalize_settings_rows(self, raw: Any) -> list[dict[str, str]]:
        if isinstance(raw, dict):
            items = raw.items()
        elif isinstance(raw, list):
            items = []
            for row in raw:
                if not isinstance(row, dict):
                    raise ValueError("Snapshot settings rows must be objects.")
                items.append((row.get("key"), row.get("value")))
        else:
            raise ValueError("Snapshot settings must be a list or object.")

        normalized: list[dict[str, str]] = []
        seen_keys: set[str] = set()
        for key, value in items:
            clean_key = self._require_text(key, "Setting key")
            if clean_key in seen_keys:
                raise ValueError(f"Duplicate setting key found: {clean_key}")
            seen_keys.add(clean_key)
            normalized.append(
                {
                    "key": clean_key,
                    "value": "" if value is None else str(value),
                }
            )
        return normalized

    def _normalize_series_rows(self, raw: Any) -> list[dict[str, Any]]:
        if not isinstance(raw, list):
            raise ValueError("Snapshot series must be a list.")

        normalized: list[dict[str, Any]] = []
        seen_ids: set[int] = set()
        for row in raw:
            if not isinstance(row, dict):
                raise ValueError("Snapshot series rows must be objects.")
            series_id = self._positive_int(row.get("id"), "Series id")
            if series_id in seen_ids:
                raise ValueError(f"Duplicate series id found: {series_id}")
            seen_ids.add(series_id)
            source_url = str(row.get("source_url") or "").strip()
            local_only = self._coerce_bool(row.get("local_only", False), "Series local_only")
            if not source_url and not local_only:
                raise ValueError("A series without a source URL must be marked local_only.")
            normalized.append(
                {
                    "id": series_id,
                    # Early releases could save a blank title, which must not block a restore.
                    "title": self._optional_compact_text(row.get("title"))
                    or f"Untitled series {series_id}",
                    "source_url": source_url,
                    "folder": self._optional_compact_text(row.get("folder"))
                    or self._optional_compact_text(row.get("title"))
                    or f"Untitled series {series_id}",
                    "check_interval_minutes": max(
                        1,
                        self._positive_int(
                            row.get("check_interval_minutes", 60),
                            "Series check interval",
                        ),
                    ),
                    "enabled": self._coerce_bool(row.get("enabled", True), "Series enabled"),
                    "backfill_existing": self._coerce_bool(
                        row.get("backfill_existing", False),
                        "Series backfill_existing",
                    ),
                    "initialized": self._coerce_bool(
                        row.get("initialized", False),
                        "Series initialized",
                    ),
                    "created_at": self._require_text(row.get("created_at"), "Series created_at"),
                    "last_checked_at": self._optional_text(row.get("last_checked_at")),
                    "last_error": self._optional_text(row.get("last_error")),
                    "naming_format": self._optional_compact_text(row.get("naming_format")),
                    "poster_image_url": self._optional_text(row.get("poster_image_url")),
                    "backup_source_urls": normalize_backup_source_urls(
                        row.get("backup_source_urls", [])
                    ),
                    "bulk_source_url": self._optional_text(row.get("bulk_source_url")),
                    "metadata_provider": self._optional_compact_text(row.get("metadata_provider")),
                    "metadata_provider_override": self._optional_compact_text(
                        row.get("metadata_provider_override")
                    ),
                    "metadata_id": self._optional_compact_text(row.get("metadata_id")),
                    "metadata_title": self._optional_text(row.get("metadata_title")),
                    "metadata_url": self._optional_text(row.get("metadata_url")),
                    "metadata_chapter_count": self._optional_positive_int(
                        row.get("metadata_chapter_count"),
                        "Series metadata chapter count",
                    ),
                    "preferred_translator": self._optional_compact_text(
                        row.get("preferred_translator") or "auto"
                    ) or "auto",
                    "local_only": local_only,
                    "reading_list_data": row.get("reading_list_data") if isinstance(row.get("reading_list_data"), dict) else None,
                    "publication_status": self._optional_compact_text(row.get("publication_status")),
                    "comic_type": self._optional_compact_text(row.get("comic_type")),
                    "nsfw": self._coerce_bool(row.get("nsfw", False), "Series nsfw"),
                    "release_search": "never" if row.get("release_search") == "never" else "auto",
                    "nsfw_choice": row["nsfw_choice"] if row.get("nsfw_choice") in ("yes", "no") else "auto",
                }
            )
        return normalized

    def _normalize_chapter_rows(
        self,
        raw: Any,
        series_ids: set[int],
    ) -> list[dict[str, Any]]:
        if not isinstance(raw, list):
            raise ValueError("Snapshot chapters must be a list.")

        normalized: list[dict[str, Any]] = []
        seen_ids: set[int] = set()
        for row in raw:
            if not isinstance(row, dict):
                raise ValueError("Snapshot chapter rows must be objects.")
            chapter_id = self._positive_int(row.get("id"), "Chapter id")
            if chapter_id in seen_ids:
                raise ValueError(f"Duplicate chapter id found: {chapter_id}")
            seen_ids.add(chapter_id)
            series_id = self._positive_int(row.get("series_id"), "Chapter series_id")
            if series_id not in series_ids:
                raise ValueError(f"Chapter {chapter_id} references missing series {series_id}.")
            status = self._require_text(row.get("status", "pending"), "Chapter status").lower()
            if status not in {"pending", "downloading", "downloaded", "failed", "skipped"}:
                raise ValueError(f"Chapter {chapter_id} has unsupported status: {status}")
            normalized.append(
                {
                    "id": chapter_id,
                    "series_id": series_id,
                    "source_url": self._require_text(row.get("source_url"), "Chapter source URL"),
                    "chapter_key": self._require_text(row.get("chapter_key"), "Chapter key"),
                    "sort_key": self._float_value(row.get("sort_key", 0), "Chapter sort_key"),
                    "display_title": self._require_text(
                        row.get("display_title"),
                        "Chapter display title",
                    ),
                    "status": status,
                    "cbz_path": self._optional_text(row.get("cbz_path")),
                    "page_count": self._non_negative_int(
                        row.get("page_count", 0),
                        "Chapter page_count",
                    ),
                    "discovered_at": self._require_text(
                        row.get("discovered_at"),
                        "Chapter discovered_at",
                    ),
                    "downloaded_at": self._optional_text(row.get("downloaded_at")),
                    "error": self._optional_text(row.get("error")),
                    # Exports from before 2.8 have no choice saved for single chapters.
                    "monitored": status != "skipped"
                    if row.get("monitored") is None
                    else self._coerce_bool(row["monitored"], "Chapter monitored"),
                    "volume": self._optional_text(row.get("volume")),
                    "whole_volume": self._coerce_bool(row.get("whole_volume") or 0, "Chapter whole_volume"),
                }
            )
        return normalized

    def _normalize_event_rows(
        self,
        raw: Any,
        series_ids: set[int],
        chapter_ids: set[int],
    ) -> list[dict[str, Any]]:
        if not isinstance(raw, list):
            raise ValueError("Snapshot events must be a list.")

        normalized: list[dict[str, Any]] = []
        seen_ids: set[int] = set()
        for row in raw:
            if not isinstance(row, dict):
                raise ValueError("Snapshot event rows must be objects.")
            event_id = self._positive_int(row.get("id"), "Event id")
            if event_id in seen_ids:
                raise ValueError(f"Duplicate event id found: {event_id}")
            seen_ids.add(event_id)
            series_id = self._optional_fk(row.get("series_id"), "Event series_id")
            chapter_id = self._optional_fk(row.get("chapter_id"), "Event chapter_id")
            if series_id is not None and series_id not in series_ids:
                raise ValueError(f"Event {event_id} references missing series {series_id}.")
            if chapter_id is not None and chapter_id not in chapter_ids:
                raise ValueError(f"Event {event_id} references missing chapter {chapter_id}.")
            normalized.append(
                {
                    "id": event_id,
                    "series_id": series_id,
                    "chapter_id": chapter_id,
                    "level": self._require_text(row.get("level", "info"), "Event level").lower(),
                    "message": self._require_text(row.get("message"), "Event message"),
                    "created_at": self._require_text(row.get("created_at"), "Event created_at"),
                }
            )
        return normalized

    def _require_text(self, value: Any, label: str) -> str:
        clean = " ".join(str(value or "").strip().split())
        if not clean:
            raise ValueError(f"{label} is required.")
        return clean

    def _optional_text(self, value: Any) -> str | None:
        if value is None:
            return None
        clean = str(value).strip()
        return clean or None

    def _optional_compact_text(self, value: Any) -> str | None:
        if value is None:
            return None
        clean = " ".join(str(value).strip().split())
        return clean or None

    def _positive_int(self, value: Any, label: str) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{label} must be an integer.") from exc
        if parsed <= 0:
            raise ValueError(f"{label} must be greater than zero.")
        return parsed

    def _optional_positive_int(self, value: Any, label: str) -> int | None:
        if value is None or value == "":
            return None
        return self._positive_int(value, label)

    def _non_negative_int(self, value: Any, label: str) -> int:
        try:
            parsed = int(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{label} must be an integer.") from exc
        if parsed < 0:
            raise ValueError(f"{label} must be zero or greater.")
        return parsed

    def _float_value(self, value: Any, label: str) -> float:
        try:
            return float(value)
        except (TypeError, ValueError) as exc:
            raise ValueError(f"{label} must be a number.") from exc

    def _optional_fk(self, value: Any, label: str) -> int | None:
        if value is None or value == "":
            return None
        return self._positive_int(value, label)

    def _coerce_bool(self, value: Any, label: str) -> bool:
        if isinstance(value, bool):
            return value
        if isinstance(value, (int, float)):
            return bool(value)
        if isinstance(value, str):
            normalized = value.strip().lower()
            if normalized in {"1", "true", "yes", "on"}:
                return True
            if normalized in {"0", "false", "no", "off", ""}:
                return False
        raise ValueError(f"{label} must be true or false.")

    def _row_to_dict(self, row: sqlite3.Row) -> dict[str, Any]:
        data = dict(row)
        if data.get("reading_list_data"):
            try:
                data["reading_list_data"] = json.loads(data["reading_list_data"])
            except (TypeError, json.JSONDecodeError):
                data["reading_list_data"] = None
        if data.get("releases_to_check"):
            data["releases_to_check"] = json.loads(data["releases_to_check"])
        for key in (
            "enabled",
            "backfill_existing",
            "initialized",
            "local_only",
            "monitored",
            "series_enabled",
            "whole_volume",
        ):
            if key in data:
                data[key] = bool(data[key])
        for key in (
            "chapter_count",
            "downloaded_count",
            "downloading_count",
            "pending_count",
            "failed_count",
            "skipped_count",
            "wanted_count",
            "missing_count",
            "size_bytes",
        ):
            if key in data and data[key] is None:
                data[key] = 0
        if "backup_source_urls" in data:
            data["backup_source_urls"] = normalize_backup_source_urls(
                data["backup_source_urls"]
            )
        return data
