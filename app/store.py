from __future__ import annotations

import json
import re
import sqlite3
import threading
import uuid
from collections.abc import Iterable
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


DEFAULT_NAMING_FORMAT = "{ChapterFullTitle}"
LEGACY_DEFAULT_NAMING_FORMAT = "{ChapterTitle}"
SNAPSHOT_SCHEMA_VERSION = 7
MAX_STORED_EVENTS = 10_000
EVENT_PRUNE_INTERVAL = 250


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
        self.init_db()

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
            self._ensure_column("series", "metadata_provider", "TEXT")
            self._ensure_column("series", "metadata_provider_override", "TEXT")
            self._ensure_column("series", "metadata_id", "TEXT")
            self._ensure_column("series", "metadata_title", "TEXT")
            self._ensure_column("series", "metadata_url", "TEXT")
            self._ensure_column("series", "metadata_chapter_count", "INTEGER")
            self._ensure_column("series", "preferred_translator", "TEXT NOT NULL DEFAULT 'auto'")
            self._ensure_column("series", "local_only", "INTEGER NOT NULL DEFAULT 0")
            self._ensure_column("series", "reading_list_data", "TEXT")
            self._ensure_column("chapters", "file_size", "INTEGER")
            for name, target in (
                ("idx_chapters_series_key", "chapters(series_id, chapter_key)"),
                ("idx_chapters_status", "chapters(status)"),
                ("idx_events_series", "events(series_id)"),
                ("idx_events_chapter", "events(chapter_id)"),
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
        return series

    def _prune_events(self) -> None:
        self._conn.execute(
            """
            DELETE FROM events
            WHERE id <= (SELECT id FROM events ORDER BY id DESC LIMIT 1 OFFSET ?)
            """,
            (MAX_STORED_EVENTS,),
        )

    def _ensure_column(self, table: str, column: str, column_type: str) -> None:
        rows = self._conn.execute(f"PRAGMA table_info({table})").fetchall()
        if column not in {str(row["name"]) for row in rows}:
            self._conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {column_type}")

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
                    reading_list_data
                )
                VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                    reading_list_data = ?
                WHERE id = ?
                """,
                (
                    payload["title"],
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
                    series_id,
                ),
            )
        self.add_event(series_id, None, "info", "Series settings updated.")
        return self.get_series(series_id)

    def list_series(self) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT
                    s.*,
                    COUNT(c.id) AS chapter_count,
                    SUM(CASE WHEN c.status = 'downloading' THEN 1 ELSE 0 END) AS downloading_count,
                    SUM(CASE WHEN c.status = 'downloaded' THEN 1 ELSE 0 END) AS downloaded_count,
                    SUM(CASE WHEN c.status = 'pending' THEN 1 ELSE 0 END) AS pending_count,
                    SUM(CASE WHEN c.status = 'failed' THEN 1 ELSE 0 END) AS failed_count,
                    SUM(CASE WHEN c.status = 'skipped' THEN 1 ELSE 0 END) AS skipped_count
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
                """
                SELECT
                    s.*,
                    COUNT(c.id) AS chapter_count,
                    SUM(CASE WHEN c.status = 'downloading' THEN 1 ELSE 0 END) AS downloading_count,
                    SUM(CASE WHEN c.status = 'downloaded' THEN 1 ELSE 0 END) AS downloaded_count,
                    SUM(CASE WHEN c.status = 'pending' THEN 1 ELSE 0 END) AS pending_count,
                    SUM(CASE WHEN c.status = 'failed' THEN 1 ELSE 0 END) AS failed_count,
                    SUM(CASE WHEN c.status = 'skipped' THEN 1 ELSE 0 END) AS skipped_count
                FROM series s
                LEFT JOIN chapters c ON c.series_id = s.id
                WHERE s.id = ?
                GROUP BY s.id
                """,
                (series_id,),
            ).fetchone()
        return self._with_revision(self._row_to_dict(row)) if row else None

    def search_series(self, query: str, limit: int = 12) -> list[dict[str, Any]]:
        cleaned = " ".join(str(query or "").strip().split())
        if len(cleaned) < 2:
            return []

        like = f"%{cleaned.lower()}%"
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT
                    s.*,
                    COUNT(c.id) AS chapter_count,
                    SUM(CASE WHEN c.status = 'downloading' THEN 1 ELSE 0 END) AS downloading_count,
                    SUM(CASE WHEN c.status = 'downloaded' THEN 1 ELSE 0 END) AS downloaded_count,
                    SUM(CASE WHEN c.status = 'pending' THEN 1 ELSE 0 END) AS pending_count,
                    SUM(CASE WHEN c.status = 'failed' THEN 1 ELSE 0 END) AS failed_count,
                    SUM(CASE WHEN c.status = 'skipped' THEN 1 ELSE 0 END) AS skipped_count
                FROM series s
                LEFT JOIN chapters c ON c.series_id = s.id
                WHERE lower(s.title) LIKE ?
                   OR lower(s.source_url) LIKE ?
                   OR lower(s.backup_source_urls) LIKE ?
                GROUP BY s.id
                ORDER BY s.created_at DESC
                LIMIT ?
                """,
                (like, like, like, max(1, limit * 4)),
            ).fetchall()

        ranked = sorted(
            (self._row_to_dict(row) for row in rows),
            key=lambda item: (-series_search_score(cleaned, item), str(item.get("title") or "")),
        )
        return ranked[: max(1, limit)]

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
    ) -> list[dict[str, Any]]:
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
                        existing["status"] == "failed"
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
                        status, discovered_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        series_id,
                        source_url,
                        chapter_key,
                        float(chapter.get("sort_key") or 0),
                        chapter["title"],
                        status_for_new,
                        now,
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

    def chapter_status_counts(self) -> dict[str, int]:
        with self._lock:
            rows = self._conn.execute(
                "SELECT status, COUNT(*) FROM chapters GROUP BY status"
            ).fetchall()
        return {str(row[0]): int(row[1]) for row in rows}

    def chapter_file_owners(self, cbz_path: str) -> list[int]:
        """Return chapters recorded at this path, ignoring case for shared Windows folders."""
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, cbz_path FROM chapters WHERE length(cbz_path) = ?",
                (len(cbz_path),),
            ).fetchall()
        wanted = cbz_path.casefold()
        return [int(row["id"]) for row in rows if str(row["cbz_path"]).casefold() == wanted]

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
    ) -> list[dict[str, Any]]:
        clean_statuses = tuple(str(status).strip().lower() for status in statuses if str(status).strip())
        if not clean_statuses:
            return []

        placeholders = ",".join("?" for _ in clean_statuses)
        query = f"""
            SELECT
                c.*,
                s.title AS series_title,
                s.source_url AS series_source_url
            FROM chapters c
            JOIN series s ON s.id = c.series_id
            WHERE c.status IN ({placeholders})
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
                    error = ?
                WHERE id = ?
                """,
                (status, cbz_path, page_count, file_size, downloaded_at, error, chapter_id),
            )
            self._touch_chapter(chapter_id)

    def _touch_chapter(self, chapter_id: int) -> None:
        row = self._conn.execute(
            "SELECT series_id FROM chapters WHERE id = ?",
            (chapter_id,),
        ).fetchone()
        if row:
            self._touch_chapters(int(row["series_id"]))

    def mark_chapter_pending(self, chapter_id: int) -> dict[str, Any] | None:
        with self._lock, self._conn:
            self._conn.execute(
                """
                UPDATE chapters
                SET status = 'pending', error = NULL
                WHERE id = ? AND status IN ('failed', 'skipped')
                """,
                (chapter_id,),
            )
            self._touch_chapter(chapter_id)
        return self.get_chapter(chapter_id)

    def mark_missing_pending(self, series_id: int) -> int:
        with self._lock, self._conn:
            cur = self._conn.execute(
                """
                UPDATE chapters
                SET status = 'pending', error = NULL
                WHERE series_id = ? AND status IN ('failed', 'skipped')
                """,
                (series_id,),
            )
            self._touch_chapters(series_id)
            return int(cur.rowcount)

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
                SET status = 'pending', error = NULL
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
            self._conn.execute("DELETE FROM settings")
            self._touch_all_chapters()

            if snapshot["settings"]:
                self._conn.executemany(
                    "INSERT INTO settings (key, value) VALUES (?, ?)",
                    [
                        (row["key"], row["value"])
                        for row in snapshot["settings"]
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
                        preferred_translator, local_only, reading_list_data
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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
                        )
                        for row in snapshot["series"]
                    ],
                )

            if snapshot["chapters"]:
                self._conn.executemany(
                    """
                    INSERT INTO chapters (
                        id, series_id, source_url, chapter_key, sort_key, display_title,
                        status, cbz_path, page_count, discovered_at, downloaded_at, error
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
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

    def list_events(self, limit: int = 100, series_id: int | None = None) -> list[dict[str, Any]]:
        query = """
                SELECT e.*, s.title AS series_title, c.display_title AS chapter_title
                FROM events e
                LEFT JOIN series s ON s.id = e.series_id
                LEFT JOIN chapters c ON c.id = e.chapter_id
            """
        params: tuple[Any, ...]
        if series_id is not None:
            query += " WHERE e.series_id = ?"
            params = (series_id, limit)
        else:
            params = (limit,)
        query += """
                ORDER BY e.id DESC
                LIMIT ?
            """
        with self._lock:
            rows = self._conn.execute(query, params).fetchall()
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
        for key in (
            "enabled",
            "backfill_existing",
            "initialized",
            "local_only",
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
        ):
            if key in data and data[key] is None:
                data[key] = 0
        if "backup_source_urls" in data:
            data["backup_source_urls"] = normalize_backup_source_urls(
                data["backup_source_urls"]
            )
        return data


def series_search_score(query: str, series: dict[str, Any]) -> int:
    title = normalize_search_text(series.get("title"))
    source_url = normalize_search_text(series.get("source_url"))
    target = normalize_search_text(query)
    if not title and not source_url:
        return 0

    score = 0
    if title == target:
        score += 220
    if title.startswith(target):
        score += 120
    if target in title:
        score += 90
    if target in source_url:
        score += 28

    title_tokens = set(tokenize_search(title))
    source_tokens = set(tokenize_search(source_url))
    overlap = sum(1 for token in tokenize_search(target) if token in title_tokens or token in source_tokens)
    score += overlap * 24
    return score


def normalize_search_text(value: Any) -> str:
    return " ".join(str(value or "").strip().lower().split())


def tokenize_search(value: Any) -> list[str]:
    return [token for token in re.split(r"[^a-z0-9]+", normalize_search_text(value)) if token]
