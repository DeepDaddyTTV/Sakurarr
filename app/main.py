from __future__ import annotations

import asyncio
import json
import mimetypes
import os
import re
import zipfile
from collections import Counter
from collections.abc import Coroutine
from datetime import datetime, time, timedelta, timezone
from functools import cache
from pathlib import Path
from time import monotonic
from typing import Any, Literal
from zoneinfo import ZoneInfo
from urllib.parse import parse_qs, quote, urlparse

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
import httpx
from pydantic import BaseModel, Field, field_validator

from .downloader import PAGE_SUFFIXES, MangaDownloader, hide_leftover_pages, render_naming_template, resolve_library_folder
from . import auth, catalog, health, scraper
from .library_folders import chapter_range, chapters_in_names, describe_numbers, extra_name, name_chapters
from .library_import import LibraryImport
from .reading_list_import import MAX_IMPORT_ENTRIES, NoTitlesFound, PROVIDERS, normalize_title_key, parse_reading_list
from .auto_releases import AutoReleases
from .release_clients import CATEGORY, QBittorrent, Sabnzbd, ServiceError, read_folder_map
from .releases import Releases, test_client, test_prowlarr, test_service
from .site_limits import SiteLimits, plain_duration
from .source_compare import MOST_SITES, SourceCompare, find_more
from .store import DEFAULT_NAMING_FORMAT, EVENT_FILTERS, SECRET_SETTINGS, Store, canonical_chapter_key


def read_option(name: str) -> str:
    """Read SAKURARR_<name>, or TCB_<name>, the name it had in older versions."""
    return os.getenv(f"SAKURARR_{name}", "").strip() or os.getenv(f"TCB_{name}", "").strip()


DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
LIBRARY_DIR = Path(os.getenv("LIBRARY_DIR", str(DATA_DIR / "library")))
WORK_DIR = Path(os.getenv("WORK_DIR", str(DATA_DIR / "work")))
REQUEST_DELAY = max(0.2, float(read_option("REQUEST_DELAY") or "0.8"))
# How a long Atsumaru queue is spread out: chapters a day at full speed, then minutes between chapters.
ATSUMARU_FULL_SPEED = max(1, int(read_option("ATSUMARU_FULL_SPEED") or "15"))
ATSUMARU_GAP_MINUTES = max(0.0, float(read_option("ATSUMARU_GAP_MINUTES") or "15"))
APP_VERSION = (os.getenv("APP_VERSION", "0.2.0").strip() or "0.2.0")
# Optional built-in login. Leave both unset when a proxy already protects the app.
AUTH_USERNAME = os.getenv("AUTH_USERNAME", "").strip()
AUTH_PASSWORD = os.getenv("AUTH_PASSWORD", "")
if bool(AUTH_USERNAME) != bool(AUTH_PASSWORD):
    raise RuntimeError("Set both AUTH_USERNAME and AUTH_PASSWORD, or neither.")
IMPORT_BACKUPS_TO_KEEP = 10
HEALTH_CACHE_SECONDS = 60
MOST_BACKUP_SOURCES = 8
PUBLICATION_INFO_DAYS = 7
DEFAULT_METADATA_PROVIDER = "anilist"
DEFAULT_SCAN_TIME = "20:00"
SCAN_TIME_ZONE = ZoneInfo("America/New_York")
# Settings with fixed choices, the first one being the default.
CHOICE_SETTINGS = {
    "folder_check": ("6h", "hourly", "daily", "manual"),
    "new_folder_action": ("list", "import"),
    "missing_file_action": ("missing", "unmonitor"),
    "new_file_action": ("link", "list"),
    "show_found_count": ("yes", "no"),
    "rate_limited_downloads": ("no", "yes"),
    "download_gap_minutes": ("5", "15", "30", "60"),
    "release_after": ("keep", "remove"),
    "release_search": ("never", "backlogs", "failed"),
    "release_most_gb": ("10", "5", "25", "none"),
}
# Prowlarr and the download clients. Clearing an address clears the rest of that service.
SERVICE_SETTINGS = {
    "prowlarr_url": ("prowlarr_key",),
    "qbittorrent_url": ("qbittorrent_username", "qbittorrent_password"),
    "sabnzbd_url": ("sabnzbd_key",),
}
METADATA_PROVIDERS = [
    {"id": "anilist", "name": "AniList"},
    {"id": "mangaupdates", "name": "MangaUpdates"},
    {"id": "atsumaru", "name": "Atsumaru"},
]
NAMING_VARIABLES = [
    {
        "name": "SeriesName",
        "description": "Library title assigned to the series.",
    },
    {
        "name": "ChapterNumber",
        "description": "Chapter number detected from the source, such as 1180.",
    },
    {
        "name": "ChapterNumberPadded",
        "description": "Chapter number padded to four digits, such as 1180 or 0007.",
    },
    {
        "name": "ChapterTitle",
        "description": "Chapter title with the series name and chapter number removed, such as Omen.",
    },
    {
        "name": "ChapterName",
        "description": "Alias of ChapterTitle.",
    },
    {
        "name": "ChapterFullTitle",
        "description": "Full chapter title from the source page, such as One Piece Chapter 1180 Omen.",
    },
    {
        "name": "PageCount",
        "description": "Number of downloaded pages in the CBZ.",
    },
]


def scheduler_poll_seconds() -> float:
    raw_seconds = read_option("SCHEDULER_INTERVAL_SECONDS")
    if raw_seconds:
        return max(15.0, float(raw_seconds))
    raw_hours = read_option("SCHEDULER_INTERVAL_HOURS")
    if raw_hours:
        return max(15.0, float(raw_hours) * 3600)
    return 30.0


def parse_library_roots() -> list[Path]:
    raw = (
        os.getenv("LIBRARY_DIRS", "").strip()
        or read_option("LIBRARY_ROOTS")
        or os.getenv("LIBRARY_ROOTS", "").strip()
    )
    candidates = (
        [item.strip() for item in re.split(r"[\n,;]+", raw) if item.strip()]
        if raw
        else [str(LIBRARY_DIR)]
    )
    unique: list[Path] = []
    seen: set[str] = set()
    for item in candidates:
        normalized = str(Path(item)).strip()
        if not normalized or normalized in seen:
            continue
        seen.add(normalized)
        unique.append(Path(normalized))
    return unique or [LIBRARY_DIR]


SCHEDULER_POLL_SECONDS = scheduler_poll_seconds()
LIBRARY_ROOTS = parse_library_roots()

# Slim Docker images do not know this type.
mimetypes.add_type("application/manifest+json", ".webmanifest")

app = FastAPI(title="Sakurarr")
class VersionedFiles(StaticFiles):
    """The same files under /static/v/<version>/, so a browser never reuses scripts of an older version."""

    def get_path(self, scope: Any) -> str:
        return super().get_path(scope).partition(os.sep)[2]


app.mount("/static/v", VersionedFiles(directory=Path(__file__).parent / "static"), name="versioned-static")
app.mount("/static", StaticFiles(directory=Path(__file__).parent / "static"), name="static")

store = Store(DATA_DIR / "app.db")
downloader = MangaDownloader(
    store,
    library_roots=LIBRARY_ROOTS,
    work_dir=WORK_DIR,
    request_delay=REQUEST_DELAY,
)
downloader.site_limits = SiteLimits(
    {"atsu.moe": (ATSUMARU_FULL_SPEED, ATSUMARU_GAP_MINUTES * 60)},
    saved=store.get_setting("site_waits"),
    save=lambda waits: store.set_setting("site_waits", waits),
)

source_compare = SourceCompare()


def apply_download_pace() -> None:
    is_on = choice_setting("rate_limited_downloads") == "yes"
    downloader.site_limits.gap_everywhere = int(choice_setting("download_gap_minutes")) * 60 if is_on else None


library_import = LibraryImport(
    store,
    downloader,
    roots=LIBRARY_ROOTS,
    work_dir=WORK_DIR,
    provider=lambda: store.get_setting("default_metadata_provider") or DEFAULT_METADATA_PROVIDER,
    on_imported=lambda series_id: finish_import(series_id),
)
releases = Releases(
    store,
    downloader,
    run_in_background=lambda work: run_in_background(work),
    schedule_download=lambda series_id: schedule_download(series_id),
    # For download clients that call their folder by another path, such as one on Windows.
    folder_map=read_folder_map(read_option("DOWNLOAD_FOLDERS")),
)
auto_releases = AutoReleases(
    store,
    releases,
    setting=lambda name: choice_setting(name),
    run_in_background=lambda work: run_in_background(work),
)
monitor_task: asyncio.Task[None] | None = None
background_tasks: set[asyncio.Task[None]] = set()
scan_progress: dict[str, Any] | None = None
folder_health: tuple[float, list[dict[str, Any]]] | None = None
file_sizes_known = False


def basic_login_is_valid(request: Request) -> bool:
    supplied = auth.read_basic_header(request.headers.get("authorization", ""))
    # A browser may still hold the password from the old popup. Ignoring it there makes Log out work.
    if supplied is None or auth.is_browser(request) or auth.too_many_failures(request, "basic"):
        return False
    if auth.credentials_match(*supplied, AUTH_USERNAME, AUTH_PASSWORD):
        return True
    auth.record_failure(request, "basic")
    return False


def login_required_response(request: Request) -> Response:
    signs_in_with_page = auth.is_browser(request) or not request.headers.get("authorization")
    if auth.wants_page(request) and signs_in_with_page:
        return RedirectResponse("/login", status_code=303, headers={"Cache-Control": "no-store"})
    # Only offer Basic Auth to monitors and scripts, so browsers never show their own popup.
    headers = {} if auth.looks_like_browser(request) else {"WWW-Authenticate": 'Basic realm="Sakurarr", charset="UTF-8"'}
    return JSONResponse({"detail": "Sign in to use Sakurarr."}, status_code=401, headers=headers)


@app.middleware("http")
async def require_login(request: Request, call_next):
    session = None
    if AUTH_USERNAME:
        token = request.cookies.get(auth.COOKIE_NAME, "")
        session = auth.read_session(token, session_secret(), AUTH_USERNAME, AUTH_PASSWORD)
        if not session and not auth.is_public(request.url.path) and not basic_login_is_valid(request):
            return login_required_response(request)
    response = await call_next(request)
    if session and session[0] < auth.RENEW_BELOW_SECONDS and request.url.path not in {"/login", "/logout"}:
        renewed = auth.create_session(session_secret(), AUTH_USERNAME, AUTH_PASSWORD, session[1])
        auth.set_session_cookie(request, response, renewed, session[1])
    if request.url.path in {"/", "/sw.js"} or request.url.path.startswith("/static/"):
        # Ask each time whether a file changed, so an update never mixes old and new parts.
        response.headers["Cache-Control"] = "no-cache"
    return response


@cache
def session_secret() -> bytes:
    return auth.load_secret(DATA_DIR)


@app.get("/login")
async def login_page(request: Request) -> Response:
    token = request.cookies.get(auth.COOKIE_NAME, "")
    if not AUTH_USERNAME or auth.read_session(token, session_secret(), AUTH_USERNAME, AUTH_PASSWORD):
        return RedirectResponse("/", status_code=303, headers={"Cache-Control": "no-store"})
    page = Path(__file__).parent / "static" / "login.html"
    return FileResponse(page, headers={"Cache-Control": "no-store"})


@app.post("/login")
async def log_in(request: Request) -> Response:
    if not AUTH_USERNAME:
        return RedirectResponse("/", status_code=303)
    if auth.is_cross_site(request):
        raise HTTPException(status_code=403, detail="Sign in from the Sakurarr page.")
    if auth.too_many_failures(request, "form"):
        return RedirectResponse("/login?error=wait", status_code=303)
    body = await request.body()
    if len(body) > 4096:
        raise HTTPException(status_code=413, detail="That sign-in is too long.")
    form = parse_qs(body.decode("utf-8", "replace"), keep_blank_values=True)
    username, password = (form.get(name, [""])[0] for name in ("username", "password"))
    if not auth.credentials_match(username.strip(), password, AUTH_USERNAME, AUTH_PASSWORD):
        auth.record_failure(request, "form")
        return RedirectResponse("/login?error=wrong", status_code=303)
    auth.forget_failures(request, "form")
    remember = "remember" in form
    response = RedirectResponse("/", status_code=303)
    token = auth.create_session(session_secret(), AUTH_USERNAME, AUTH_PASSWORD, remember)
    auth.set_session_cookie(request, response, token, remember)
    return response


@app.post("/logout")
async def log_out(request: Request) -> Response:
    if auth.is_cross_site(request):
        raise HTTPException(status_code=403, detail="Log out from the Sakurarr page.")
    response = RedirectResponse("/login" if AUTH_USERNAME else "/", status_code=303)
    auth.clear_session_cookie(request, response)
    return response


def require_title(value: str) -> str:
    cleaned = " ".join(value.strip().split())
    if not cleaned:
        raise ValueError("Enter a title.")
    return cleaned


class SeriesCreate(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    source_url: str = Field(default="", max_length=500)
    backup_source_urls: list[str] = Field(default_factory=list, max_length=MOST_BACKUP_SOURCES)
    # One of the backup sources, used when many chapters are waiting.
    bulk_source_url: str = Field(default="", max_length=500)
    folder: str = Field(default="", max_length=240)
    check_interval_hours: float = Field(default=0.5, ge=0.5, le=168)
    naming_format: str | None = Field(default=None, max_length=180)
    poster_image_url: str | None = Field(default=None, max_length=1200)
    metadata_provider: str | None = Field(default=None, max_length=40)
    metadata_provider_override: str | None = Field(default=None, max_length=40)
    preferred_translator: str = Field(default="auto", max_length=120)
    metadata_id: str | None = Field(default=None, max_length=80)
    metadata_title: str | None = Field(default=None, max_length=240)
    metadata_url: str | None = Field(default=None, max_length=1200)
    metadata_chapter_count: int | None = Field(default=None, ge=1)
    enabled: bool = True
    backfill_existing: bool = False
    # The Monitor menu. It sets enabled and backfill_existing when given.
    monitor: Literal["all", "new", "none"] | None = None
    local_only: bool = False
    nsfw_choice: Literal["auto", "yes", "no"] = "auto"
    # Whether Sakurarr may look for releases by itself, as chosen in Settings.
    release_search: Literal["auto", "never"] = "auto"

    @field_validator("source_url")
    @classmethod
    def require_http_url(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            return ""
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError("Enter a full http or https URL.")
        return cleaned

    @field_validator("backup_source_urls")
    @classmethod
    def require_http_backup_urls(cls, values: list[str]) -> list[str]:
        cleaned_urls: list[str] = []
        seen: set[str] = set()
        for value in values:
            cleaned = str(value or "").strip()
            if not cleaned.startswith(("http://", "https://")):
                raise ValueError("Each backup source must be a full http or https URL.")
            key = cleaned.rstrip("/").lower()
            if key in seen:
                continue
            seen.add(key)
            cleaned_urls.append(cleaned)
        return cleaned_urls

    @field_validator("title")
    @classmethod
    def trim_title(cls, value: str) -> str:
        return require_title(value)

    @field_validator("folder")
    @classmethod
    def trim_folder(cls, value: str) -> str:
        # Spaces inside stay, because the name must match a folder that already exists.
        return value.strip()

    @field_validator("metadata_provider", "metadata_provider_override")
    @classmethod
    def validate_metadata_provider(cls, value: str | None) -> str | None:
        cleaned = str(value or "").strip().lower()
        if not cleaned:
            return None
        if cleaned not in {"anilist", "mangaupdates", "atsumaru"}:
            raise ValueError("Choose AniList, MangaUpdates, or Atsumaru as the metadata provider.")
        return cleaned

    @field_validator("preferred_translator")
    @classmethod
    def normalize_preferred_translator(cls, value: str) -> str:
        return " ".join(str(value or "auto").strip().split()) or "auto"

    @field_validator("metadata_url")
    @classmethod
    def validate_metadata_url(cls, value: str | None) -> str | None:
        cleaned = str(value or "").strip()
        if not cleaned:
            return None
        if not cleaned.startswith(("http://", "https://")):
            raise ValueError("Metadata links must use http or https.")
        return cleaned


class EnabledUpdate(BaseModel):
    enabled: bool


class NamingFormatUpdate(BaseModel):
    naming_format: str | None = Field(default=None, max_length=180)


class ServiceSettings(BaseModel):
    """Prowlarr, qBittorrent and SABnzbd. A field that is not given, or an empty secret, stays as it is."""

    prowlarr_url: str | None = Field(default=None, max_length=600)
    prowlarr_key: str | None = Field(default=None, max_length=200)
    qbittorrent_url: str | None = Field(default=None, max_length=600)
    qbittorrent_username: str | None = Field(default=None, max_length=200)
    qbittorrent_password: str | None = Field(default=None, max_length=500)
    sabnzbd_url: str | None = Field(default=None, max_length=600)
    sabnzbd_key: str | None = Field(default=None, max_length=200)

    @field_validator("prowlarr_url", "qbittorrent_url", "sabnzbd_url")
    @classmethod
    def complete_address(cls, value: str | None) -> str | None:
        cleaned = str(value or "").strip().rstrip("/")
        if not cleaned:
            return value if value is None else ""
        if "://" not in cleaned:
            cleaned = f"http://{cleaned}"
        parts = urlparse(cleaned)
        if parts.scheme not in {"http", "https"} or not parts.hostname:
            raise ValueError("Enter an address such as http://prowlarr:9696.")
        return cleaned

    def merged(self) -> dict[str, str]:
        """The values as they will be once these are saved."""
        values = {}
        for address, others in SERVICE_SETTINGS.items():
            for name in (address, *others):
                given = getattr(self, name)
                is_unchanged = given is None or (name in SECRET_SETTINGS and not given.strip())
                values[name] = (store.get_setting(name) or "") if is_unchanged else given.strip()
            if not values[address]:
                values.update(dict.fromkeys(others, ""))
        return values


class ReleaseSearch(BaseModel):
    query: str = Field(default="", max_length=200)


class ReleaseChoice(BaseModel):
    search_id: str = Field(max_length=64)
    index: int = Field(ge=0)
    fill_rest: bool = False


class ReleaseFileChoice(BaseModel):
    action: Literal["chapters", "extra", "leave"]
    first: str = Field(default="", max_length=12)
    last: str = Field(default="", max_length=12)


class ReleaseFileChoices(BaseModel):
    files: list[ReleaseFileChoice] = Field(min_length=1, max_length=5000)


class SettingsUpdate(ServiceSettings):
    default_naming_format: str = Field(
        default=DEFAULT_NAMING_FORMAT,
        min_length=1,
        max_length=180,
    )
    kavita_url: str | None = Field(default=None, max_length=600)
    komga_url: str | None = Field(default=None, max_length=600)
    default_metadata_provider: str = DEFAULT_METADATA_PROVIDER
    global_scan_time: str = Field(default=DEFAULT_SCAN_TIME, pattern=r"^(?:[01]\d|2[0-3]):[0-5]\d$")

    # Left as they are when not given.
    folder_check: Literal["6h", "hourly", "daily", "manual"] | None = None
    new_folder_action: Literal["list", "import"] | None = None
    missing_file_action: Literal["missing", "unmonitor"] | None = None
    new_file_action: Literal["link", "list"] | None = None
    show_found_count: Literal["yes", "no"] | None = None
    rate_limited_downloads: Literal["no", "yes"] | None = None
    download_gap_minutes: Literal["5", "15", "30", "60"] | None = None
    release_after: Literal["keep", "remove"] | None = None
    release_search: Literal["never", "backlogs", "failed"] | None = None
    release_most_gb: Literal["5", "10", "25", "none"] | None = None

    @field_validator("default_metadata_provider")
    @classmethod
    def validate_default_metadata_provider(cls, value: str) -> str:
        cleaned = str(value or "").strip().lower()
        if cleaned not in {"anilist", "mangaupdates", "atsumaru"}:
            raise ValueError("Choose AniList, MangaUpdates, or Atsumaru as the metadata provider.")
        return cleaned


class QueueChapters(BaseModel):
    chapter_ids: list[int] = Field(default_factory=list, max_length=1000)


class ChapterSelection(BaseModel):
    chapter_ids: list[int] = Field(min_length=1, max_length=50_000)


class ChapterMonitoring(ChapterSelection):
    monitored: bool


class QueueRemoval(ChapterSelection):
    stop_monitoring: bool = False


class SourceMove(ChapterSelection):
    """Waiting chapters of one series, and the source they should come from."""

    series_id: int
    url: str

    @field_validator("url")
    @classmethod
    def require_supported_site(cls, value: str) -> str:
        if not scraper.host_is_supported(value):
            raise ValueError("This site is not supported.")
        return value.strip()


class SourceMoves(BaseModel):
    moves: list[SourceMove] = Field(min_length=1, max_length=1_000)
    remove_rest: bool = False


class SiteToSearch(BaseModel):
    site: str = Field(min_length=1, max_length=200)


class SourcesToCompare(BaseModel):
    urls: list[str] = Field(min_length=1, max_length=MOST_SITES)

    @field_validator("urls")
    @classmethod
    def require_supported_sites(cls, values: list[str]) -> list[str]:
        if not all(scraper.host_is_supported(url) for url in values):
            raise ValueError("Each link must be from a supported site.")
        return list(dict.fromkeys(values))


class MoreSources(SourcesToCompare):
    titles: list[str] = Field(min_length=1, max_length=60)


class SeriesUpdate(SeriesCreate):
    pass


class SeriesAdd(SeriesCreate):
    download_now: bool = True


class PosterUpdate(BaseModel):
    poster_image_url: str | None = Field(default=None, max_length=1200)


class SeriesReset(BaseModel):
    delete_files: bool = False
    rescan: bool = True


class OldFiles(BaseModel):
    files: list[str] = Field(min_length=1, max_length=10_000)


class FoundFolder(BaseModel):
    path: str = Field(min_length=1, max_length=2000)


class FoundFolderVisibility(FoundFolder):
    hidden: bool


class FoundFolderSearch(FoundFolder):
    query: str = Field(min_length=2, max_length=500)


class FoundFolderMatch(FoundFolder):
    index: int = Field(ge=0, le=50)


class FoundFolderChoice(FoundFolder):
    # "local" imports the files without a source.
    monitor: Literal["all", "new", "none", "local"] = "all"


class FoundFolderImport(BaseModel):
    folders: list[FoundFolderChoice] = Field(min_length=1, max_length=1000)
    download: bool = False


class LooseFileChoice(BaseModel):
    path: str = Field(min_length=1, max_length=2000)
    action: Literal["link", "new", "leave"]
    chapter_ids: list[int] = Field(default_factory=list, max_length=50)
    name: str = Field(default="", max_length=120)


class LooseFileMatch(BaseModel):
    files: list[LooseFileChoice] = Field(min_length=1, max_length=5000)


class LocalSeriesImport(BaseModel):
    folder_path: str = Field(min_length=1, max_length=2000)
    title: str = Field(min_length=1, max_length=120)
    source_url: str = Field(default="", max_length=500)
    naming_format: str | None = Field(default=None, max_length=180)
    rename_files: bool = False

    @field_validator("title")
    @classmethod
    def trim_local_title(cls, value: str) -> str:
        return require_title(value)

    @field_validator("source_url")
    @classmethod
    def validate_optional_source(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned and (not cleaned.startswith(("http://", "https://")) or not scraper.host_is_supported(cleaned)):
            raise ValueError("Enter a supported http or https manga source URL, or leave it blank for a local-only series.")
        return cleaned


class ReadingListPreview(BaseModel):
    provider: str = Field(min_length=1, max_length=24)
    filename: str = Field(default="reading-list.csv", max_length=200)
    contents: str = Field(min_length=1, max_length=5 * 1024 * 1024)


class ReadingListEntry(BaseModel):
    title: str = Field(min_length=1, max_length=120)
    status: str = Field(default="", max_length=80)
    progress: int | None = Field(default=None, ge=0)
    score: float | None = Field(default=None, ge=0)
    external_id: str = Field(default="", max_length=100)
    source_url: str = Field(default="", max_length=500)

    @field_validator("title")
    @classmethod
    def trim_reading_list_title(cls, value: str) -> str:
        return require_title(value)

    @field_validator("source_url")
    @classmethod
    def validate_reading_list_source(cls, value: str) -> str:
        cleaned = value.strip()
        if cleaned and (not cleaned.startswith(("http://", "https://")) or not scraper.host_is_supported(cleaned)):
            raise ValueError("Choose a supported series source URL or leave it blank to keep the series paused.")
        return cleaned


class ReadingListMatchRequest(BaseModel):
    titles: list[str] = Field(min_length=1, max_length=MAX_IMPORT_ENTRIES)


class ReadingListImport(BaseModel):
    provider: str = Field(min_length=1, max_length=24)
    entries: list[ReadingListEntry] = Field(min_length=1, max_length=MAX_IMPORT_ENTRIES)


def _reading_list_preview(provider: str, entries: list[dict[str, Any]]) -> dict[str, Any]:
    existing = {
        normalize_title_key(item.get("title")): item
        for item in store.list_series()
    }
    for entry in entries:
        key = normalize_title_key(entry.get("title"))
        match = existing.get(key)
        entry["already_tracked"] = bool(match)
        entry["tracked_as"] = str(match.get("title")) if match else ""
    return {
        "provider": provider,
        "provider_name": PROVIDERS.get(provider, provider),
        "entries": entries,
        "total": len(entries),
        "already_tracked": sum(1 for entry in entries if entry["already_tracked"]),
        "importable": sum(1 for entry in entries if not entry["already_tracked"]),
        "notice": "Imported titles are paused until you add a supported chapter source in Series Settings.",
    }


@app.on_event("startup")
async def startup() -> None:
    global monitor_task
    for series_id, chapter_count in store.recover_interrupted_downloads().items():
        store.add_event(
            series_id,
            None,
            "info",
            f"Recovered {chapter_count} interrupted download(s) after restart.",
        )
    apply_download_pace()
    releases.recover()
    resume_queue()
    run_in_background(asyncio.to_thread(hide_leftover_pages, WORK_DIR))
    run_in_background(record_missing_file_sizes())
    run_in_background(refresh_publication_info())
    monitor_task = asyncio.create_task(monitor_loop())


@app.on_event("shutdown")
async def shutdown() -> None:
    for task in (monitor_task, *background_tasks):
        if task:
            task.cancel()


@app.get("/")
async def index() -> HTMLResponse:
    page = (Path(__file__).parent / "static" / "index.html").read_text(encoding="utf-8")
    for name in ("styles.css", "js/main.js"):
        page = page.replace(f'"/static/{name}"', f'"/static/v/{quote(APP_VERSION, safe="")}/{name}"')
    return HTMLResponse(page)


@app.get("/sw.js")
async def service_worker() -> FileResponse:
    # Served from the top level, because a service worker only covers addresses below its own.
    return FileResponse(Path(__file__).parent / "static" / "js" / "sw.js", media_type="text/javascript")


@app.get("/api/series")
async def list_series() -> dict[str, Any]:
    return {"series": store.list_series()}


@app.get("/api/settings")
async def get_settings() -> dict[str, Any]:
    return {
        "default_naming_format": store.get_default_naming_format(),
        "variables": NAMING_VARIABLES,
        "kavita_url": store.get_setting("kavita_url") or "",
        "komga_url": store.get_setting("komga_url") or "",
        "default_metadata_provider": store.get_setting("default_metadata_provider")
        or DEFAULT_METADATA_PROVIDER,
        "global_scan_time": store.get_setting("global_scan_time") or DEFAULT_SCAN_TIME,
        "scan_time_zone": "America/New_York",
        "library_roots": [str(path) for path in LIBRARY_ROOTS],
        **{name: choice_setting(name) for name in CHOICE_SETTINGS},
        # Passwords and API keys never leave the server again: only whether there is one.
        **{
            f"{name}_saved" if name in SECRET_SETTINGS else name: bool(value) if name in SECRET_SETTINGS else value
            for address, others in SERVICE_SETTINGS.items()
            for name in (address, *others)
            for value in [store.get_setting(name) or ""]
        },
        "release_category": CATEGORY,
        "releases_ready": releases.is_ready(),
        "hidden_folders": [item["path"] for item in store.list_found_folders() if item["hidden"]],
    }


def choice_setting(name: str) -> str:
    saved = store.get_setting(name)
    return saved if saved in CHOICE_SETTINGS[name] else CHOICE_SETTINGS[name][0]


@app.get("/api/meta")
async def get_meta() -> dict[str, Any]:
    return {
        "app_name": "Sakurarr",
        "version": APP_VERSION,
        "version_label": display_version(APP_VERSION),
        "supported_source_count": scraper.supported_source_count(),
        "supported_sources": scraper.list_supported_sources(),
        "metadata_providers": METADATA_PROVIDERS,
        # Atsumaru is searched through its own catalog.
        "searched_site_count": 1 + sum(not site.get("nsfw") for _, site in scraper.searchable_sites()),
    }


@app.get("/api/artwork")
async def get_artwork(title: str, source_url: str, more_choices: bool = False) -> dict[str, Any]:
    cleaned_title = " ".join(str(title or "").strip().split())
    cleaned_url = str(source_url or "").strip()
    if not cleaned_title or not cleaned_url.startswith(("http://", "https://")):
        return {
            "cover_image_url": "",
            "hero_image_url": "",
            "poster_choices": [],
        }
    return await scraper.resolve_series_artwork(cleaned_title, cleaned_url, more_choices=more_choices)


@app.get("/api/source-options")
async def get_source_options(url: str) -> dict[str, Any]:
    cleaned_url = str(url or "").strip()
    provider = scraper.detect_provider(cleaned_url)
    if provider != "atsumaru":
        return {"provider": provider or "", "translators": []}
    try:
        translators = await scraper.atsumaru_source_options(cleaned_url)
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Unable to load Atsumaru translator groups.") from exc
    return {"provider": provider, "translators": translators}


@app.get("/api/metadata/anilist")
async def search_anilist_metadata(query: str, limit: int = 8) -> dict[str, Any]:
    cleaned = " ".join(str(query or "").strip().split())
    if len(cleaned) < 2:
        return {"query": cleaned, "matches": []}
    try:
        matches = await scraper.search_anilist_catalog(cleaned, limit=max(1, min(limit, 12)))
    except Exception as exc:
        raise HTTPException(status_code=502, detail="AniList metadata lookup failed.") from exc
    return {"query": cleaned, "matches": matches}


@app.get("/api/metadata/catalog")
async def search_catalog_metadata(
    query: str,
    provider: str = "anilist",
    limit: int = 8,
) -> dict[str, Any]:
    cleaned = " ".join(str(query or "").strip().split())
    normalized_provider = str(provider or "anilist").strip().lower()
    if normalized_provider not in {"anilist", "mangaupdates", "atsumaru"}:
        raise HTTPException(status_code=400, detail="Unsupported metadata provider.")
    if len(cleaned) < 2:
        return {"query": cleaned, "provider": normalized_provider, "matches": []}
    try:
        matches = await scraper.search_catalog(
            normalized_provider,
            cleaned,
            limit=max(1, min(limit, 12)),
        )
    except Exception as exc:
        provider_name = next(
            (item["name"] for item in METADATA_PROVIDERS if item["id"] == normalized_provider),
            "Metadata provider",
        )
        raise HTTPException(status_code=502, detail=f"{provider_name} metadata lookup failed.") from exc
    return {"query": cleaned, "provider": normalized_provider, "matches": matches}


@app.get("/api/artwork/image")
async def get_artwork_image(url: str) -> Response:
    try:
        payload, media_type = await scraper.fetch_public_image(str(url or "").strip())
    except (ValueError, httpx.InvalidURL) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail="Unable to fetch artwork image.") from exc
    return Response(
        content=payload,
        media_type=media_type,
        headers={
            "Cache-Control": "public, max-age=86400",
            "X-Content-Type-Options": "nosniff",
        },
    )


@app.post("/api/settings")
async def update_settings(payload: SettingsUpdate) -> dict[str, Any]:
    mode_before = auto_releases.mode
    store.set_setting(
        "default_naming_format",
        " ".join(payload.default_naming_format.strip().split()),
    )
    store.set_setting("kavita_url", str(payload.kavita_url or "").strip())
    store.set_setting("komga_url", str(payload.komga_url or "").strip())
    store.set_setting("default_metadata_provider", payload.default_metadata_provider)
    store.set_setting("global_scan_time", payload.global_scan_time)
    for name in CHOICE_SETTINGS:
        if getattr(payload, name) is not None:
            store.set_setting(name, getattr(payload, name))
    for name, value in payload.merged().items():
        store.set_setting(name, value)
    apply_download_pace()
    if auto_releases.mode not in {"never", mode_before}:
        run_in_background(auto_releases.look_for_all())
    releases.wake()
    return await get_settings()


@app.post("/api/settings/test-services")
async def test_services(payload: ServiceSettings) -> dict[str, Any]:
    """Try the connections with the values in the form, before they are saved."""
    values = payload.merged()
    tests = {}
    if values["prowlarr_url"]:
        tests["prowlarr"] = test_service(lambda: test_prowlarr(values["prowlarr_url"], values["prowlarr_key"]))
    if values["qbittorrent_url"]:
        torrents = QBittorrent(values["qbittorrent_url"], values["qbittorrent_username"], values["qbittorrent_password"], releases.folder_map)
        tests["qbittorrent"] = test_service(lambda: test_client(torrents, releases.folder_map))
    if values["sabnzbd_url"]:
        tests["sabnzbd"] = test_service(lambda: test_client(Sabnzbd(values["sabnzbd_url"], values["sabnzbd_key"]), releases.folder_map))
    return dict(zip(tests, await asyncio.gather(*tests.values())))


@app.get("/api/library/export")
async def export_library() -> JSONResponse:
    snapshot = await asyncio.to_thread(store.export_library_snapshot)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    return JSONResponse(
        content=snapshot,
        headers={
            "Content-Disposition": f'attachment; filename="sakurarr-library-{timestamp}.json"'
        },
    )


@app.post("/api/library/import")
async def import_library(payload: dict[str, Any]) -> dict[str, Any]:
    try:
        store.validate_library_snapshot(payload)
        backup = await asyncio.to_thread(back_up_library)
        # Work that started on the old library must not touch the new records.
        downloader.library_replaced()
        counts = store.import_library_snapshot(payload)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(
            status_code=500,
            detail="The current library could not be backed up first, so nothing was imported.",
        ) from exc
    store.recover_interrupted_downloads()
    apply_download_pace()
    releases.recover()
    resume_queue()
    run_in_background(record_missing_file_sizes())
    return {
        "ok": True,
        "counts": counts,
        "backup": str(backup),
    }


def back_up_library() -> Path:
    """Save the current library before an import replaces it, keeping recent copies."""
    folder = DATA_DIR / "backups"
    folder.mkdir(parents=True, exist_ok=True)
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S-%f")
    target = folder / f"library-before-import-{timestamp}.json"
    temporary = target.with_suffix(".tmp")
    temporary.write_text(json.dumps(store.export_library_snapshot()), encoding="utf-8")
    temporary.replace(target)
    for old in sorted(folder.glob("library-before-import-*.json"))[:-IMPORT_BACKUPS_TO_KEEP]:
        old.unlink(missing_ok=True)
    return target


def _resolve_import_folder(raw_path: str) -> tuple[Path, Path]:
    candidate = Path(raw_path).expanduser().resolve()
    for configured_root in LIBRARY_ROOTS:
        root = configured_root.expanduser().resolve()
        if candidate == root or root in candidate.parents:
            if not candidate.is_dir():
                raise HTTPException(status_code=400, detail="Choose an existing folder inside a configured library root.")
            return root, candidate
    raise HTTPException(status_code=400, detail="Folder must stay inside one of the configured library roots.")


@app.get("/api/library/found")
async def list_found_folders() -> dict[str, Any]:
    """Folders on disk that are not in the library, with their matches."""
    busy = {item["path"] for item in library_import.queue if item["state"] in {"waiting", "reading"}}
    folders = [
        {**item, "chapters": describe_numbers(item.pop("numbers"))}
        for item in store.list_found_folders()
        if item["path"] not in busy
    ]
    return {
        "folders": folders,
        "roots": [str(path) for path in LIBRARY_ROOTS],
        "checking": library_import.checking,
        "last_check_at": store.get_setting("last_folder_check") or None,
        "import": library_import.progress(),
    }


@app.post("/api/library/found/check")
async def check_found_folders() -> dict[str, bool]:
    if library_import.checking:
        return {"started": False}
    run_in_background(library_import.check(search_again=True))
    return {"started": True}


@app.post("/api/library/found/hide")
async def hide_found_folder(payload: FoundFolderVisibility) -> dict[str, bool]:
    if not store.hide_found_folder(payload.path, payload.hidden):
        raise HTTPException(status_code=404, detail="This folder is no longer listed.")
    if not payload.hidden:
        run_in_background(library_import.search())
    return {"ok": True}


def require_found_folder(path: str) -> dict[str, Any]:
    found = store.get_found_folder(path)
    if not found:
        raise HTTPException(status_code=404, detail="This folder is no longer listed.")
    return found


@app.post("/api/library/found/search")
async def search_found_folder(payload: FoundFolderSearch) -> dict[str, Any]:
    """Look for another match, by title or link."""
    require_found_folder(payload.path)
    try:
        candidates = await library_import.find_candidates(" ".join(payload.query.split()))
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    store.set_found_candidates(payload.path, candidates)
    return {"candidates": candidates}


@app.post("/api/library/found/count")
async def count_found_chapters(payload: FoundFolderMatch) -> dict[str, Any]:
    try:
        return {"candidate": await library_import.count_candidate(payload.path, payload.index)}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.post("/api/library/found/choose")
async def choose_found_match(payload: FoundFolderMatch) -> dict[str, bool]:
    try:
        await library_import.choose(payload.path, payload.index)
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"ok": True}


@app.post("/api/library/found/import")
async def import_found_folders(payload: FoundFolderImport) -> dict[str, int]:
    added = library_import.add_to_queue([item.model_dump() for item in payload.folders], download=payload.download)
    if not added:
        raise HTTPException(status_code=409, detail="These folders have changed. Look at the list again.")
    run_in_background(library_import.run_queue())
    return {"added": added}


@app.post("/api/library/found/import/stop")
async def stop_found_import() -> dict[str, bool]:
    library_import.stopping = library_import.importing
    return {"ok": True}


@app.post("/api/library/found/import/close")
async def close_found_import() -> dict[str, bool]:
    if not library_import.importing:
        library_import.queue = []
    return {"ok": True}


@app.get("/api/library/folders")
async def browse_library_folders(path: str | None = None) -> dict[str, Any]:
    return await asyncio.to_thread(list_library_folders, path)


def count_cbz_files(folder: Path) -> int:
    try:
        return sum(1 for item in folder.iterdir() if item.suffix.lower() == ".cbz" and item.is_file())
    except OSError:
        return 0


def list_library_folders(path: str | None) -> dict[str, Any]:
    if not path:
        roots = []
        for configured_root in LIBRARY_ROOTS:
            root = configured_root.expanduser().resolve()
            if root.is_dir():
                roots.append({"path": str(root), "name": root.name or str(root), "is_root": True})
        return {"roots": roots, "current_path": "", "parent_path": "", "folders": [], "cbz_count": 0}

    root, current = _resolve_import_folder(path)
    folders: list[dict[str, Any]] = []
    try:
        children = sorted(current.iterdir(), key=lambda item: item.name.casefold())
    except OSError as exc:
        raise HTTPException(status_code=400, detail="Unable to read this folder.") from exc
    for child in children:
        if not child.is_dir():
            continue
        resolved = child.resolve()
        if resolved != root and root not in resolved.parents:
            continue
        folders.append({
            "path": str(resolved),
            "name": child.name,
            "cbz_count": count_cbz_files(resolved),
        })
    cbz_count = count_cbz_files(current)
    return {
        "roots": [],
        "current_path": str(current),
        "parent_path": str(current.parent) if current != root else "",
        "is_root": current == root,
        "folders": folders,
        "cbz_count": cbz_count,
    }


def read_local_chapters(folder: Path) -> list[dict[str, Any]]:
    """Check every CBZ in a folder and describe the chapters it holds."""
    files = sorted(
        (item for item in folder.iterdir() if item.is_file() and item.suffix.lower() == ".cbz"),
        key=lambda item: item.name.casefold(),
    )
    if not files:
        raise HTTPException(status_code=400, detail="This folder has no CBZ files to import.")

    chapters: list[dict[str, Any]] = []
    for file_path in files:
        if file_path.is_symlink():
            raise HTTPException(status_code=400, detail=f"Cannot import linked file {file_path.name}; place the CBZ inside the selected series folder first.")
        try:
            with zipfile.ZipFile(file_path) as archive:
                bad_member = archive.testzip()
                if bad_member:
                    raise ValueError(f"{file_path.name} contains a damaged archive entry.")
                page_count = sum(1 for name in archive.namelist() if Path(name).suffix.lower() in PAGE_SUFFIXES)
                if not page_count:
                    raise ValueError(f"{file_path.name} contains no readable image pages.")
        except (OSError, zipfile.BadZipFile, RuntimeError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=f"Cannot import {file_path.name}: {exc}") from exc
        stem = file_path.stem
        chapter_key, sort_key = scraper.parse_chapter_key(stem, stem)
        chapters.append({
            "url": f"local://{file_path.name}",
            "chapter_key": chapter_key,
            "sort_key": sort_key,
            "title": stem,
            "page_count": page_count,
            "file_size": file_path.stat().st_size,
            "source_path": file_path,
        })
    chapters = scraper.separate_restarted_seasons(chapters)
    seen_keys: set[str] = set()
    for chapter in chapters:
        if chapter["chapter_key"] in seen_keys:
            raise HTTPException(status_code=400, detail=f"Multiple CBZ files resolve to chapter {chapter['chapter_key']}; rename them to unique chapter numbers first.")
        seen_keys.add(chapter["chapter_key"])
    return chapters


@app.post("/api/library/import-series")
async def import_local_series(payload: LocalSeriesImport) -> dict[str, Any]:
    root, folder = _resolve_import_folder(payload.folder_path)
    if folder == root:
        raise HTTPException(status_code=400, detail="Choose a series folder below the library root, not the root itself.")
    for existing_series in store.list_series():
        existing_folder = str(existing_series.get("folder") or "").strip()
        try:
            same_folder = existing_folder and Path(existing_folder).expanduser().resolve() == folder
        except OSError:
            same_folder = False
        if same_folder:
            raise HTTPException(
                status_code=409,
                detail=f"This folder is already tracked as {existing_series['title']}. Open that series instead.",
            )
    chapters = await asyncio.to_thread(read_local_chapters, folder)

    naming_format = " ".join((payload.naming_format or store.get_default_naming_format()).strip().split())
    rename_plan: list[tuple[Path, Path]] = []
    if payload.rename_files:
        proposed: set[Path] = set()
        preview_series = {"title": payload.title}
        for chapter in chapters:
            target = folder / render_naming_template(
                preview_series,
                {"chapter_key": chapter["chapter_key"], "display_title": chapter["title"]},
                naming_format,
                chapter["page_count"],
            )
            source = chapter["source_path"]
            if target != source and (target.exists() or target in proposed):
                raise HTTPException(status_code=409, detail=f"Cannot rename safely: {target.name} already exists or is another chapter's target.")
            proposed.add(target)
            if target != source:
                rename_plan.append((source, target))

    renamed: list[tuple[Path, Path]] = []
    series: dict[str, Any] | None = None
    try:
        for source, target in rename_plan:
            source.rename(target)
            renamed.append((source, target))
            for chapter in chapters:
                if chapter["source_path"] == source:
                    chapter["source_path"] = target
                    chapter["url"] = f"local://{target.name}"
                    break

        has_source = bool(payload.source_url)
        series = store.create_series({
            "title": payload.title,
            "source_url": payload.source_url,
            "folder": str(folder),
            "check_interval_minutes": 1440,
            "enabled": has_source,
            "backfill_existing": False,
            "naming_format": naming_format,
            "local_only": not has_source,
            "metadata_provider": store.get_setting("default_metadata_provider") or DEFAULT_METADATA_PROVIDER,
            "preferred_translator": "auto",
        })
        created = store.upsert_chapters(int(series["id"]), chapters, "downloaded")
        if len(created) != len(chapters):
            raise RuntimeError("One or more chapters conflicted with an existing imported record.")
        for chapter, record in zip(chapters, created):
            store.set_chapter_status(
                int(record["id"]),
                "downloaded",
                cbz_path=str(chapter["source_path"]),
                page_count=int(chapter["page_count"]),
                file_size=int(chapter["file_size"]),
            )
        store.add_event(
            int(series["id"]),
            None,
            "info",
            f"Imported {len(chapters)} existing CBZ chapter(s) from {folder.name}.",
        )
    except Exception as exc:
        if series:
            store.delete_series(int(series["id"]))
        restore_failures: list[str] = []
        for source, target in reversed(renamed):
            try:
                target.rename(source)
            except OSError:
                restore_failures.append(source.name)
        if isinstance(exc, HTTPException):
            raise
        message = "The local import failed; no series entry was kept."
        if restore_failures:
            message += f" Could not restore renamed file(s): {', '.join(restore_failures)}. Check the selected folder."
        raise HTTPException(status_code=500, detail=message) from exc

    store.forget_found_folders([str(folder)])
    if payload.source_url and series:
        schedule_check(int(series["id"]))
    return {"ok": True, "series": store.get_series(int(series["id"])), "imported_chapters": len(chapters)}


@app.post("/api/library/reading-list/preview")
async def preview_reading_list(payload: ReadingListPreview) -> dict[str, Any]:
    provider = payload.provider.strip().lower()
    try:
        entries = parse_reading_list(payload.contents, payload.filename, provider)
    except (ValueError, UnicodeError) as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return _reading_list_preview(provider, entries)


@app.post("/api/library/reading-list/anilist/{username}")
async def preview_anilist_reading_list(username: str) -> dict[str, Any]:
    username = username.strip()
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,40}", username):
        raise HTTPException(status_code=400, detail="Enter a valid public AniList username.")
    query = """
      query ($name: String) {
        MediaListCollection(userName: $name, type: MANGA) {
          lists {
            entries {
              status
              progress
              score
              media { id title { english romaji userPreferred } }
            }
          }
        }
      }
    """
    try:
        async with httpx.AsyncClient(timeout=15, follow_redirects=True) as client:
            response = await client.post(
                "https://graphql.anilist.co",
                json={"query": query, "variables": {"name": username}},
                headers={"Content-Type": "application/json", "Accept": "application/json"},
            )
            response.raise_for_status()
            entries = parse_reading_list(response.text, "anilist.json", "anilist")
    except httpx.HTTPStatusError as exc:
        message = "AniList did not return that public manga list."
        try:
            errors = exc.response.json().get("errors", [])
            if errors and "message" in errors[0]:
                message = str(errors[0]["message"])[:240]
        except (ValueError, AttributeError):
            pass
        raise HTTPException(status_code=502, detail=message) from exc
    except NoTitlesFound as exc:
        raise HTTPException(status_code=404, detail="That AniList account has no public manga entries to import.") from exc
    except (httpx.HTTPError, ValueError) as exc:
        raise HTTPException(status_code=502, detail="Could not retrieve that public AniList list right now.") from exc
    return _reading_list_preview("anilist", entries)


@app.post("/api/library/reading-list/matches")
async def match_reading_list_sources(payload: ReadingListMatchRequest) -> dict[str, Any]:
    titles = list(dict.fromkeys(" ".join(title.strip().split()) for title in payload.titles if title.strip()))
    semaphore = asyncio.Semaphore(5)

    async def match_title(title: str) -> dict[str, Any]:
        async with semaphore:
            matches = await scraper.search_primary_supported_series(title, limit=5)
        return {"title": title, "matches": matches}

    matches = await asyncio.gather(*(match_title(title) for title in titles))
    return {"matches": matches, "searched_sites": ["weebcentral.com", "mangack.com"]}


@app.post("/api/library/reading-list/import")
async def import_reading_list(payload: ReadingListImport) -> dict[str, Any]:
    provider = payload.provider.strip().lower()
    if provider not in PROVIDERS:
        raise HTTPException(status_code=400, detail="Choose a supported reading-list provider.")
    existing = {
        normalize_title_key(item.get("title")): item
        for item in store.list_series()
    }
    imported: list[dict[str, Any]] = []
    skipped: list[str] = []
    monitored_count = 0
    for entry in payload.entries:
        key = normalize_title_key(entry.title)
        if not key or key in existing:
            skipped.append(entry.title)
            continue
        series = store.create_series({
            "title": entry.title,
            "source_url": entry.source_url,
            "folder": entry.title,
            "check_interval_minutes": 1440,
            "enabled": bool(entry.source_url),
            "backfill_existing": False,
            "naming_format": store.get_default_naming_format(),
            "metadata_provider": store.get_setting("default_metadata_provider") or DEFAULT_METADATA_PROVIDER,
            "preferred_translator": "auto",
            "local_only": not bool(entry.source_url),
            "reading_list_data": {
                "provider": provider,
                "status": entry.status,
                "progress": entry.progress,
                "score": entry.score,
                "external_id": entry.external_id,
            },
        })
        store.add_event(
            int(series["id"]), None, "info",
            f"Imported from {PROVIDERS[provider]}'s reading list"
            + (f" at chapter {entry.progress}." if entry.progress is not None else "."),
        )
        imported.append(series)
        existing[key] = series
        if entry.source_url:
            monitored_count += 1
            schedule_check(int(series["id"]))
    return {"ok": True, "imported": imported, "imported_count": len(imported), "monitored_count": monitored_count, "skipped": skipped, "skipped_count": len(skipped)}


def check_series_settings(data: dict[str, Any], existing: dict[str, Any] | None = None) -> None:
    """Refuse sources and folders that could never work, but let old saved values stand."""
    existing = existing or {}
    saved_urls = {existing.get("source_url"), *existing.get("backup_source_urls", [])}
    for url in (data["source_url"], *data["backup_source_urls"]):
        if url and url not in saved_urls and not scraper.host_is_supported(url):
            raise HTTPException(
                status_code=400,
                detail=f"{urlparse(url).netloc or url} is not a supported source. See Supported Sites in Settings.",
            )
    if data["folder"] != existing.get("folder"):
        try:
            resolve_library_folder(LIBRARY_ROOTS, data["folder"], data["title"])
        except (OSError, ValueError) as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc


def apply_monitor_menu(data: dict[str, Any]) -> str | None:
    choice = data.pop("monitor", None)
    if choice:
        data["enabled"] = choice != "none"
        data["backfill_existing"] = choice == "all"
    return choice


@app.post("/api/series")
async def create_series(payload: SeriesAdd) -> dict[str, Any]:
    data = payload.model_dump()
    download_now = data.pop("download_now")
    apply_monitor_menu(data)
    if not data["source_url"]:
        raise HTTPException(status_code=400, detail="A source URL is required when tracking a new series. Use local import for existing CBZ files.")
    data["backup_source_urls"] = without_primary_source(
        data["source_url"],
        data.get("backup_source_urls", []),
    )
    data["bulk_source_url"] = backup_named(data["bulk_source_url"], data["backup_source_urls"])
    data["folder"] = data["folder"] or data["title"]
    check_series_settings(data)
    data["check_interval_minutes"] = int(round(float(data.pop("check_interval_hours")) * 60))
    if not data.get("metadata_id"):
        provider = str(
            data.get("metadata_provider_override")
            or store.get_setting("default_metadata_provider")
            or DEFAULT_METADATA_PROVIDER
        ).strip().lower()
        try:
            matches = await scraper.search_catalog(provider, data["title"], limit=1)
        except Exception:
            matches = []
        if matches and int(matches[0].get("match_score") or 0) >= 2:
            apply_catalog_match(data, matches[0])
    series = store.create_series(data)
    series_id = int(series["id"])
    if download_now:
        schedule_check(series_id, asked=True)
    else:
        run_in_background(downloader.check_series(series_id, queue_found=False))
    run_in_background(refresh_publication_info(series_id))
    return {"series": series}


@app.put("/api/series/{series_id}")
async def update_series(series_id: int, payload: SeriesUpdate) -> dict[str, Any]:
    existing = store.get_series(series_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Series not found.")
    data = payload.model_dump()
    monitor = apply_monitor_menu(data)
    if data["source_url"]:
        data["local_only"] = False
    elif not data.get("local_only"):
        raise HTTPException(status_code=400, detail="A source URL is required unless this is a local-only import.")
    if data.get("local_only") and data.get("enabled"):
        data["enabled"] = False
    data["backup_source_urls"] = without_primary_source(
        data["source_url"],
        data.get("backup_source_urls", []),
    )
    data["check_interval_minutes"] = int(round(float(data.pop("check_interval_hours")) * 60))
    data["reading_list_data"] = existing.get("reading_list_data")
    data["folder"] = data["folder"] or data["title"]
    if "poster_image_url" not in payload.model_fields_set:
        data["poster_image_url"] = existing.get("poster_image_url")
    if "nsfw_choice" not in payload.model_fields_set:
        data["nsfw_choice"] = existing["nsfw_choice"]
    if "bulk_source_url" not in payload.model_fields_set:
        data["bulk_source_url"] = existing["bulk_source_url"]
    if "release_search" not in payload.model_fields_set:
        data["release_search"] = existing["release_search"]
    data["bulk_source_url"] = backup_named(data["bulk_source_url"], data["backup_source_urls"])
    check_series_settings(data, existing)
    if monitor:
        store.apply_monitor_choice(series_id, monitor)
    series = store.update_series(series_id, data)
    if data["release_search"] == "never":
        store.save_release_search(series_id, None)
    if any(data.get(name) != existing.get(name) for name in ("metadata_provider", "metadata_id")):
        store.clear_publication_info(series_id)
        run_in_background(refresh_publication_info(series_id))
    if data["source_url"] and any(
        data[name] != existing.get(name) for name in ("source_url", "backup_source_urls", "preferred_translator")
    ):
        # Chapters keep the address of the old source until a scan. A paused series only
        # gets the new addresses, without queueing anything.
        run_in_background(
            downloader.check_series(series_id, queue_found=None if data["enabled"] else False)
        )
    return {"series": store.get_series(series_id) or series}


@app.get("/api/series/{series_id}/bulk-check")
async def check_bulk_source(series_id: int, url: str) -> dict[str, int]:
    """Count the missing chapters that another source has under the same number."""
    series = store.get_series(series_id)
    if not series:
        raise HTTPException(status_code=404, detail="Series not found.")
    if not scraper.host_is_supported(url):
        raise HTTPException(status_code=400, detail="This site is not supported.")
    try:
        numbers = await downloader.bulk_addresses(series, url)
    except Exception as exc:  # noqa: BLE001 - sites fail in many ways
        raise HTTPException(status_code=502, detail="Its chapter list could not be read.") from exc
    listed = store.list_chapters(series_id)
    missing = [item for item in listed if item["monitored"] and item["status"] != "downloaded"]
    compared = missing or listed
    found = sum(canonical_chapter_key(item["chapter_key"]) in numbers for item in compared)
    return {"missing": len(missing), "compared": len(compared), "found": found}


@app.delete("/api/series/{series_id}")
async def delete_series(series_id: int) -> dict[str, bool]:
    if not store.get_series(series_id):
        raise HTTPException(status_code=404, detail="Series not found.")
    unfinished = [item for item in store.list_releases() if int(item["series_id"]) == series_id]
    store.delete_series(series_id)
    if unfinished:
        run_in_background(releases.series_deleted(unfinished))
    return {"ok": True}


# ---------- torrents and Usenet ----------


def require_series(series_id: int) -> dict[str, Any]:
    series = store.get_series(series_id)
    if not series:
        raise HTTPException(status_code=404, detail="Series not found.")
    return series


@app.exception_handler(ServiceError)
async def service_failed(_: Request, exc: ServiceError) -> JSONResponse:
    return JSONResponse({"detail": str(exc)}, status_code=409)


@app.post("/api/series/{series_id}/releases/search")
async def search_releases(series_id: int, payload: ReleaseSearch) -> dict[str, Any]:
    return await releases.search(require_series(series_id), payload.query)


@app.post("/api/series/{series_id}/releases/files")
async def check_release_files(series_id: int, payload: ReleaseChoice) -> dict[str, Any]:
    return await releases.check_files(require_series(series_id), payload.search_id, payload.index)


@app.post("/api/series/{series_id}/releases")
async def download_release(series_id: int, payload: ReleaseChoice) -> dict[str, Any]:
    release = await releases.grab(require_series(series_id), payload.search_id, payload.index, payload.fill_rest)
    return {"id": release["id"], "title": release["title"]}


@app.get("/api/releases/{release_id}/files")
async def get_release_files(release_id: int) -> dict[str, Any]:
    return releases.files_to_choose(release_id)


@app.post("/api/releases/{release_id}/files")
async def import_release_files(release_id: int, payload: ReleaseFileChoices) -> dict[str, bool]:
    try:
        releases.choose(release_id, [(item.action, item.first, item.last) for item in payload.files])
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"ok": True}


@app.post("/api/releases/{release_id}/retry")
async def retry_release(release_id: int) -> dict[str, bool]:
    await releases.try_again(release_id)
    return {"ok": True}


@app.delete("/api/releases/{release_id}")
async def discard_release(release_id: int) -> dict[str, str]:
    return {"warning": await releases.discard(release_id)}


@app.post("/api/series/{series_id}/enabled")
async def set_enabled(series_id: int, payload: EnabledUpdate) -> dict[str, Any]:
    existing = store.get_series(series_id)
    if not existing:
        raise HTTPException(status_code=404, detail="Series not found.")
    if payload.enabled and existing.get("local_only"):
        raise HTTPException(status_code=400, detail="Add a supported source URL in Series Settings before enabling monitoring.")
    series = store.set_series_enabled(series_id, payload.enabled)
    return {"series": series}


@app.post("/api/series/{series_id}/naming-format")
async def set_naming_format(series_id: int, payload: NamingFormatUpdate) -> dict[str, Any]:
    if not store.get_series(series_id):
        raise HTTPException(status_code=404, detail="Series not found.")
    series = store.set_series_naming_format(series_id, payload.naming_format)
    return {"series": series}


@app.post("/api/series/{series_id}/poster")
async def set_series_poster(series_id: int, payload: PosterUpdate) -> dict[str, Any]:
    if not store.get_series(series_id):
        raise HTTPException(status_code=404, detail="Series not found.")
    series = store.set_series_poster(series_id, payload.poster_image_url)
    return {"series": series}


@app.post("/api/series/{series_id}/reset")
async def reset_series(series_id: int, payload: SeriesReset) -> dict[str, Any]:
    series = store.get_series(series_id)
    if not series:
        raise HTTPException(status_code=404, detail="Series not found.")
    if series.get("local_only"):
        raise HTTPException(
            status_code=400,
            detail="This local-only series has no source to rescan. Add a source URL first, or delete the series and import its folder again.",
        )
    chapters = store.list_chapters(series_id)
    cancellation_requested = any(
        chapter.get("status") == "downloading" for chapter in chapters
    )
    if cancellation_requested:
        downloader.request_cancel(series_id)
        for _ in range(450):
            await asyncio.sleep(0.1)
            chapters = store.list_chapters(series_id)
            if not any(chapter.get("status") == "downloading" for chapter in chapters):
                break
        else:
            downloader.clear_cancel(series_id)
            raise HTTPException(
                status_code=409,
                detail="The active download did not stop in time. Try the reset again.",
            )

    deleted_files = 0
    missing_files = 0
    replace_keys: set[str] = set()
    try:
        if payload.delete_files:
            file_paths = {
                Path(str(chapter.get("cbz_path") or "").strip())
                for chapter in chapters
                if str(chapter.get("cbz_path") or "").strip()
            }
            for file_path in file_paths:
                if file_path.suffix.lower() != ".cbz" or not path_within_library_roots(file_path):
                    raise HTTPException(
                        status_code=400,
                        detail="A recorded chapter file is outside the configured library roots.",
                    )
            replace_keys = {
                canonical_chapter_key(chapter["chapter_key"])
                for chapter in chapters
                if chapter.get("cbz_path")
            }
            for file_path in file_paths:
                try:
                    await asyncio.to_thread(file_path.unlink)
                    deleted_files += 1
                except FileNotFoundError:
                    missing_files += 1
                except OSError as exc:
                    raise HTTPException(
                        status_code=500,
                        detail=f"Unable to delete {file_path.name}.",
                    ) from exc

        try:
            removed_records = store.reset_series(series_id)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
    finally:
        if cancellation_requested:
            downloader.clear_cancel(series_id)
    if payload.rescan:
        # Fetch deleted chapters again even when the series does not download old ones.
        run_in_background(downloader.check_series(series_id, requeue_keys=replace_keys))
    return {
        "ok": True,
        "removed_records": removed_records,
        "deleted_files": deleted_files,
        "missing_files": missing_files,
        "rescan_queued": payload.rescan,
    }


@app.get("/api/series/{series_id}/old-files")
async def list_old_files(series_id: int) -> dict[str, Any]:
    """Files whose chapter is not on the source's list. Nothing is deleted."""
    if not store.get_series(series_id):
        raise HTTPException(status_code=404, detail="Series not found.")
    try:
        files = await downloader.find_old_files(series_id)
        size = await asyncio.to_thread(lambda: sum(path.stat().st_size for path in files))
    except FileNotFoundError:
        files, size = [], 0
    except (OSError, ValueError, RuntimeError) as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return {"files": [path.name for path in files], "size_label": format_file_size(size)}


@app.post("/api/series/{series_id}/old-files/delete")
async def delete_old_files(series_id: int, payload: OldFiles) -> dict[str, int]:
    if not store.get_series(series_id):
        raise HTTPException(status_code=404, detail="Series not found.")
    try:
        return {"deleted": await downloader.delete_old_files(series_id, payload.files)}
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@app.get("/api/series/{series_id}/loose-files")
async def list_loose_files(series_id: int) -> dict[str, Any]:
    """Files in the series' folder that belong to no chapter, each with the likeliest one."""
    series = store.get_series(series_id)
    if not series:
        raise HTTPException(status_code=404, detail="Series not found.")
    by_key = {canonical_chapter_key(chapter["chapter_key"]): chapter for chapter in store.list_chapters(series_id)}
    files = []
    for item in store.list_loose_files(series_id):
        path = Path(item["path"])
        titles = [series["title"], path.parent.name]
        keys = chapter_range(path.name, titles) or list(chapters_in_names([path.name], titles, by_key))
        chapters = [by_key[key] for key in keys if key in by_key]
        files.append(
            {
                "path": item["path"],
                "name": path.name,
                "page_count": item["page_count"],
                "size_label": format_file_size(item["size"]),
                "left_alone": item["left_alone"],
                "chapter_ids": [int(chapter["id"]) for chapter in chapters] if len(chapters) == len(keys) else [],
                "has_file": any(chapter["status"] == "downloaded" for chapter in chapters),
                "new_name": f"Chapter {keys[0]}" if len(keys) == 1 else extra_name(path.name, titles),
            }
        )
    return {"files": files}


@app.post("/api/series/{series_id}/loose-files")
async def match_loose_files(series_id: int, payload: LooseFileMatch) -> dict[str, int]:
    if not store.get_series(series_id):
        raise HTTPException(status_code=404, detail="Series not found.")
    if any(item.action == "link" and not item.chapter_ids for item in payload.files):
        raise HTTPException(status_code=400, detail="Choose a chapter for each file.")
    choices = [(item.path, item.chapter_ids if item.action == "link" else [], item.name) for item in payload.files if item.action != "leave"]
    try:
        linked = await asyncio.to_thread(downloader.match_files, series_id, choices) if choices else 0
    except ValueError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    store.leave_loose_files(series_id, [item.path for item in payload.files if item.action == "leave"])
    # A file that was replaced is on its own now.
    run_in_background(downloader.check_files(series_id))
    return {"linked": linked}


@app.get("/api/series/{series_id}/chapters")
async def list_chapters(series_id: int) -> dict[str, Any]:
    if not store.get_series(series_id):
        raise HTTPException(status_code=404, detail="Series not found.")
    return {"chapters": [decorate_chapter(chapter) for chapter in store.list_chapters(series_id)]}


@app.get("/api/series/{series_id}/waits")
async def get_series_waits(series_id: int) -> dict[str, Any]:
    """Which queued chapters of a series wait because of their site, and for how long."""
    if not store.get_series(series_id):
        raise HTTPException(status_code=404, detail="Series not found.")
    # Other series take turns on the same sites, so their chapters count as well.
    queued = store.list_queue_items(("pending",))
    own = {int(chapter["id"]) for chapter in queued if int(chapter["series_id"]) == series_id}
    paused = downloader.site_limits.paused()
    chapters = {}
    sites = []
    for (site, from_bulk), times in queue_times(queued).items():
        waits = {chapter_id: seconds for chapter_id, seconds in times.items() if chapter_id in own}
        if not any(waits.values()):
            continue
        sites.append(describe_wait(site, from_bulk, waits))
        for chapter_id, seconds in waits.items():
            if seconds:
                # Only the chapters that go first find out whether the site answers again.
                is_try = site in paused and seconds <= paused[site] + 1
                text = f"{'Next try' if is_try else 'Starts'} in {plain_duration(seconds)}"
                chapters[chapter_id] = {"text": text, "paused": site in paused}
    return {"sites": sites, "chapters": chapters}


@app.post("/api/series/{series_id}/check")
async def check_series(series_id: int) -> dict[str, bool]:
    series = store.get_series(series_id)
    if not series:
        raise HTTPException(status_code=404, detail="Series not found.")
    if series.get("local_only"):
        raise HTTPException(status_code=400, detail="Add a supported source URL in Series Settings before scanning this local-only series.")
    schedule_check(series_id)
    return {"ok": True}


@app.post("/api/series/{series_id}/download-missing")
async def download_missing(series_id: int) -> dict[str, Any]:
    series = store.get_series(series_id)
    if not series:
        raise HTTPException(status_code=404, detail="Series not found.")
    if series.get("local_only"):
        raise HTTPException(status_code=400, detail="Add a supported source URL in Series Settings before scanning for missing chapters.")
    changed = store.mark_missing_pending(series_id)
    store.add_event(series_id, None, "info", f"Queued {changed} missing chapter(s).")
    run_in_background(download_after_releases(series_id, asked=True))
    return {"queued": changed}


@app.post("/api/series/{series_id}/queue-failed")
async def queue_failed(series_id: int) -> dict[str, Any]:
    if not store.get_series(series_id):
        raise HTTPException(status_code=404, detail="Series not found.")
    changed = store.mark_failed_pending(series_id)
    store.add_event(series_id, None, "info", f"Queued {changed} failed chapter(s).")
    schedule_download(series_id)
    return {"queued": changed}


@app.post("/api/series/{series_id}/queue-chapters")
async def queue_chapters(series_id: int, payload: QueueChapters) -> dict[str, Any]:
    if not store.get_series(series_id):
        raise HTTPException(status_code=404, detail="Series not found.")
    changed = store.mark_selected_pending(series_id, payload.chapter_ids)
    store.add_event(series_id, None, "info", f"Queued {changed} selected chapter(s).")
    schedule_download(series_id)
    return {"queued": changed}


@app.post("/api/chapters/{chapter_id}/retry")
async def retry_chapter(chapter_id: int, replace_file: bool = False) -> dict[str, Any]:
    chapter = store.get_chapter(chapter_id)
    if not chapter:
        raise HTTPException(status_code=404, detail="Chapter not found.")
    if str(chapter["source_url"]).startswith("local://"):
        raise HTTPException(
            status_code=400,
            detail="This chapter came from a file on disk, so there is no page to download it from.",
        )
    updated = store.mark_chapter_pending(chapter_id, replace_file=replace_file)
    schedule_download(int(chapter["series_id"]))
    return {"chapter": updated}


@app.post("/api/chapters/queue")
async def queue_any_chapters(payload: ChapterSelection) -> dict[str, Any]:
    """Queue missing chapters from any series."""
    by_series: dict[int, list[int]] = {}
    for chapter in find_chapters(payload.chapter_ids):
        if not str(chapter["source_url"]).startswith("local://"):
            by_series.setdefault(int(chapter["series_id"]), []).append(int(chapter["id"]))
    queued = 0
    for series_id, chapter_ids in by_series.items():
        changed = store.mark_selected_pending(series_id, chapter_ids)
        if changed:
            queued += changed
            store.add_event(series_id, None, "info", f"Queued {changed} selected chapter(s).")
            schedule_download(series_id)
    return {"queued": queued}


@app.post("/api/chapters/monitor")
async def monitor_chapters(payload: ChapterMonitoring) -> dict[str, Any]:
    return {"changed": store.set_chapters_monitored(payload.chapter_ids, payload.monitored)}


def find_chapters(chapter_ids: list[int]) -> list[dict[str, Any]]:
    return [chapter for chapter_id in dict.fromkeys(chapter_ids) if (chapter := store.get_chapter(chapter_id))]


@app.get("/api/chapters/{chapter_id}/file")
async def get_chapter_file(chapter_id: int) -> FileResponse:
    chapter = store.get_chapter(chapter_id)
    if not chapter or not chapter.get("cbz_path"):
        raise HTTPException(status_code=404, detail="Chapter file not found.")
    file_path = Path(str(chapter["cbz_path"]))
    # An imported library can name any path, so only serve comics from the library.
    if file_path.suffix.lower() != ".cbz" or not path_within_library_roots(file_path):
        raise HTTPException(status_code=404, detail="Chapter file not found.")
    if not file_path.exists():
        raise HTTPException(status_code=404, detail="Chapter file not found.")
    return FileResponse(
        file_path,
        media_type="application/vnd.comicbook+zip",
        filename=file_path.name,
    )


def hidden_series(hide_nsfw: bool) -> set[int]:
    return store.nsfw_series_ids() if hide_nsfw else set()


@app.get("/api/events")
async def list_events(
    limit: int = 100,
    series_id: int | None = None,
    kind: str = "all",
    before_id: int | None = None,
    hide_nsfw: bool = False,
) -> dict[str, Any]:
    if kind not in EVENT_FILTERS:
        raise HTTPException(status_code=400, detail="Unknown history filter.")
    bounded = max(1, min(limit, 250))
    return {"events": store.list_events(
        bounded, series_id=series_id, kind=kind, before_id=before_id, without=hidden_series(hide_nsfw)
    )}


@app.get("/api/wanted")
async def get_wanted(hide_nsfw: bool = False) -> dict[str, Any]:
    chapters = store.list_wanted(without=hidden_series(hide_nsfw))
    return {"chapters": [item for item in chapters if item["series_id"] != library_import.reading]}


@app.post("/api/queue/remove")
async def remove_from_queue(payload: QueueRemoval) -> dict[str, Any]:
    removed = sum(downloader.remove_chapter(chapter) for chapter in find_chapters(payload.chapter_ids))
    if payload.stop_monitoring:
        store.set_chapters_monitored(payload.chapter_ids, False)
    return {"removed": removed}


def series_of_move(move: SourceMove) -> dict[str, Any]:
    series = store.get_series(move.series_id)
    if not series:
        raise HTTPException(status_code=404, detail="Series not found.")
    return series


def chapters_of_move(move: SourceMove) -> list[dict[str, Any]]:
    return [chapter for chapter in find_chapters(move.chapter_ids) if chapter["series_id"] == move.series_id]


@app.post("/api/queue/source-check")
async def check_move(move: SourceMove) -> dict[str, Any]:
    """Which of a series' waiting chapters another source has under the same number."""
    series = series_of_move(move)
    try:
        numbers = await downloader.addresses_on(series, move.url)
    except ValueError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    waiting = downloader.not_yet_on(move.url, chapters_of_move(move))
    lacking = [item["chapter_key"] for item in waiting if canonical_chapter_key(item["chapter_key"]) not in numbers]
    return {"waiting": len(waiting), "found": len(waiting) - len(lacking), "lacking": name_chapters(lacking) if lacking else ""}


@app.post("/api/queue/move")
async def move_queue(payload: SourceMoves) -> dict[str, Any]:
    """Download waiting chapters from another source of their series."""
    moved = removed = 0
    problems = []
    for move in payload.moves:
        series = series_of_move(move)
        known = [series["source_url"], *series["backup_source_urls"]]
        is_new = backup_named(move.url, known) is None
        try:
            if is_new and len(series["backup_source_urls"]) >= MOST_BACKUP_SOURCES:
                raise ValueError(f"It already has {MOST_BACKUP_SOURCES} backup sources.")
            counts = await downloader.move_chapters(
                series, move.url, chapters_of_move(move), remove_rest=payload.remove_rest
            )
        except ValueError as exc:
            problems.append(f"{series['title']}: {exc}")
            continue
        if is_new and counts[0]:
            store.add_backup_source(move.series_id, move.url)
            store.add_event(move.series_id, None, "info", f"Added backup source {scraper.url_site(move.url)}.")
        moved += counts[0]
        removed += counts[1]
        schedule_download(move.series_id)
    return {"moved": moved, "removed": removed, "problems": problems}


@app.post("/api/series/{series_id}/find-source")
async def find_source(series_id: int, payload: SiteToSearch) -> dict[str, Any]:
    """Look for a series on one more site."""
    series = store.get_series(series_id)
    if not series:
        raise HTTPException(status_code=404, detail="Series not found.")
    if payload.site in downloader.site_limits.paused():
        raise HTTPException(status_code=502, detail="It is refusing requests at the moment. Try again later.")
    titles = list(dict.fromkeys(filter(None, (series["title"], series["metadata_title"]))))
    known = [url for url in (series["source_url"], *series["backup_source_urls"]) if url]
    # Sites search for the first title only.
    for first in titles:
        found = await find_more([first, *titles], known, only=payload.site)
        if found:
            return {"source": found[0]}
    return {"source": None}


@app.get("/api/status")
async def get_status(hide_nsfw: bool = False) -> dict[str, Any]:
    """The small numbers in the menu, cheap enough to ask for every few seconds."""
    problems = await find_problems()
    show_found = choice_setting("show_found_count") == "yes"
    return {
        **store.library_counts(library_import.reading, without=hidden_series(hide_nsfw)),
        "found": store.count_found_folders() if show_found else 0,
        "health": len(problems),
        "health_level": problems[0]["level"] if problems else "",
        "scan": scan_progress,
        "version": APP_VERSION,
        "login_enabled": bool(AUTH_USERNAME),
    }


@app.get("/api/system")
async def get_system() -> dict[str, Any]:
    now = datetime.now(SCAN_TIME_ZONE)
    today = now.date()
    next_scan = datetime.combine(today, daily_scan_time(), tzinfo=SCAN_TIME_ZONE)
    if next_scan <= now:
        next_scan = datetime.combine(today + timedelta(days=1), daily_scan_time(), tzinfo=SCAN_TIME_ZONE)
    last_scan = store.get_setting("last_scan_at") or max(
        (str(series["last_checked_at"]) for series in store.list_series() if series["last_checked_at"]),
        default=None,
    )
    return {
        "problems": await find_problems(fresh=True),
        "login_enabled": bool(AUTH_USERNAME),
        "last_scan_at": last_scan,
        "next_scan_at": next_scan.isoformat(),
        "scan": scan_progress,
        "version": display_version(APP_VERSION),
        "library_roots": [str(path) for path in LIBRARY_ROOTS],
        "data_dir": str(DATA_DIR),
    }


@app.post("/api/system/scan")
async def scan_now() -> dict[str, Any]:
    if scan_progress is not None:
        return {"started": False}
    run_in_background(scan_all([series for series in store.list_series() if series["enabled"]]))
    return {"started": True}


async def find_problems(*, fresh: bool = False) -> list[dict[str, Any]]:
    global folder_health
    if fresh or folder_health is None or monotonic() - folder_health[0] > HEALTH_CACHE_SECONDS:
        found = await asyncio.to_thread(health.folder_problems, LIBRARY_ROOTS, WORK_DIR)
        folder_health = (monotonic(), found)
    missing_files = store.missing_file_counts() if file_sizes_known else {}
    problems = [
        *folder_health[1],
        *health.site_problems(downloader.site_limits.paused()),
        *health.series_problems(store.list_series(), missing_files),
    ]
    return sorted(problems, key=lambda item: item["level"] != "error")


@app.get("/api/queue")
async def get_queue(limit: int = 120, hide_nsfw: bool = False, site: str = "") -> dict[str, Any]:
    """What is downloading and waiting. ``site`` leaves only what comes from there, or from a download client."""
    without = hidden_series(hide_nsfw)
    bounded = max(10, min(limit, 250))
    downloading = [
        decorate_chapter(chapter)
        for chapter in store.list_queue_items(("downloading",), limit=bounded, without=without)
    ]
    for chapter in downloading:
        chapter_id = int(chapter["id"])
        chapter["pages_done"], chapter["pages_total"] = downloader.page_progress.get(chapter_id, (0, 0))
        chapter["removing"] = downloader.is_being_removed(chapter_id)
    pending = store.list_queue_items(("pending",), without=without)
    waits, spaced_sites = plan_queue(pending)
    for chapter in (*downloading, *pending):
        chapter["download_site"] = downloader.download_site(chapter)[0]
    in_clients = releases.queue(without=without)
    sites = Counter(chapter["download_site"] for chapter in (*downloading, *pending))
    sites.update(release["client"] for release in in_clients)
    if site:
        downloading, pending = ([item for item in items if item["download_site"] == site] for items in (downloading, pending))
        in_clients = [release for release in in_clients if release["client"] == site]
    shown = [decorate_chapter(chapter) for chapter in pending[:bounded]]
    for chapter in (*downloading, *shown):
        chapter["wait"] = waits.get(int(chapter["id"]), "")
        series = {"source_url": chapter["series_source_url"], "backup_source_urls": chapter.pop("backup_source_urls")}
        chapter["source_kind"] = downloader.source_kind(chapter, series)
    return {
        "releases": in_clients,
        "spaced_sites": spaced_sites,
        "sites": [{"site": name, "count": count} for name, count in sites.most_common()],
        "downloading": downloading,
        "pending": shown,
        # The waiting chapters past the limit, so that all of them can be selected.
        "more_pending": [{name: item[name] for name in ("id", "series_id", "download_site")} for item in pending[bounded:]],
        "downloading_count": len(downloading),
        "pending_count": len(pending),
    }


def queue_times(chapters: list[dict[str, Any]]) -> dict[tuple[str, bool], dict[int, float]]:
    """Seconds until each queued chapter may start, by site and whether it is a bulk source."""
    by_site: dict[tuple[str, bool], list[int]] = {}
    for chapter in chapters:
        by_site.setdefault(downloader.download_site(chapter), []).append(int(chapter["id"]))
    return {
        (site, from_bulk): dict(zip(ids, downloader.site_limits.start_times(site, len(ids), bulk=from_bulk)))
        for (site, from_bulk), ids in by_site.items()
    }


def describe_wait(site: str, from_bulk: bool, waits: dict[int, float]) -> dict[str, Any]:
    later = [seconds for seconds in waits.values() if seconds]
    return {
        "site": site,
        "bulk": from_bulk,
        "paused": site in downloader.site_limits.paused(),
        "refusals": downloader.site_limits.refusals(site),
        "count": len(waits),
        "next": plain_duration(later[0]),
        "last": plain_duration(later[-1]),
    }


def plan_queue(chapters: list[dict[str, Any]]) -> tuple[dict[int, str], list[dict[str, Any]]]:
    """How long queued chapters wait because of their site, and a summary of each such site."""
    waits: dict[int, str] = {}
    sites = []
    for (site, from_bulk), times in queue_times(chapters).items():
        waits.update((chapter_id, f"In {plain_duration(seconds)}") for chapter_id, seconds in times.items() if seconds)
        if any(times.values()):
            sites.append(describe_wait(site, from_bulk, times))
    return waits, sites


@app.get("/api/discover")
async def discover_series(query: str) -> dict[str, Any]:
    """Find new series by title or link, with the same title on several sites as one result."""
    cleaned = " ".join(query.split())
    if len(cleaned) < 2:
        return {"query": cleaned, "results": []}
    provider = store.get_setting("default_metadata_provider") or DEFAULT_METADATA_PROVIDER
    try:
        results = await catalog.discover(cleaned, provider, store.list_series())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"query": cleaned, "results": results}


@app.post("/api/discover/more")
async def discover_more_sources(payload: MoreSources) -> dict[str, Any]:
    """Look for a title on the sites a search did not ask or that did not have it."""
    return {"sources": await find_more(payload.titles, payload.urls)}


@app.post("/api/discover/compare")
async def compare_sources(payload: SourcesToCompare) -> dict[str, Any]:
    """Recommend a main source, backups and a bulk source for one series."""
    return await source_compare.compare(payload.urls, downloader.site_limits, downloader.request_delay)


def run_in_background(work: Coroutine[Any, Any, None]) -> None:
    """Start a task, keep it alive until it ends, and log anything that goes wrong."""
    task = asyncio.create_task(work)
    background_tasks.add(task)
    task.add_done_callback(finish_background_task)


def finish_background_task(task: asyncio.Task[None]) -> None:
    background_tasks.discard(task)
    if task.cancelled():
        return
    error = task.exception()
    if error:
        store.add_event(None, None, "error", f"Background work failed: {error or type(error).__name__}")


def schedule_check(series_id: int, *, asked: bool = False) -> None:
    async def work() -> None:
        await downloader.check_series(series_id, force_download=False)
        await download_after_releases(series_id, asked=asked)

    run_in_background(work())


def schedule_download(series_id: int) -> None:
    run_in_background(download_queue(series_id))


async def download_queue(series_id: int) -> None:
    await downloader.download_pending(series_id)
    await auto_releases.after_downloads(series_id)


async def download_after_releases(series_id: int, *, asked: bool = False) -> None:
    """Download a series' queue, after looking for a release if it is a big one."""
    await auto_releases.before_downloads(series_id, asked=asked)
    await download_queue(series_id)


def finish_import(series_id: int) -> None:
    schedule_download(series_id)
    run_in_background(refresh_publication_info(series_id))


def resume_queue() -> None:
    for series_id in store.series_with_pending_chapters():
        schedule_download(series_id)


async def record_missing_file_sizes() -> None:
    """Fill in sizes for files saved before sizes were stored, without blocking the app."""
    global file_sizes_known
    file_sizes_known = False
    chapters = store.chapters_missing_file_size()
    for start in range(0, len(chapters), 100):
        sizes = await asyncio.to_thread(measure_files, chapters[start : start + 100])
        store.set_file_sizes(sizes)
    file_sizes_known = True


async def refresh_publication_info(series_id: int | None = None) -> None:
    """Ask the catalogs whether series are still running, at most once a week each."""
    oldest = datetime.now(timezone.utc) - timedelta(days=PUBLICATION_INFO_DAYS)
    due = [
        series
        for series in store.list_series()
        if (series_id is None or int(series["id"]) == series_id)
        and not happened_since(series.get("metadata_checked_at"), oldest)
    ]
    for found_id, info in (await catalog.publication_info(due)).items():
        store.set_publication_info(found_id, *info)


def measure_files(chapters: list[tuple[int, str]]) -> list[tuple[int, str, int]]:
    sizes: list[tuple[int, str, int]] = []
    for chapter_id, path in chapters:
        try:
            sizes.append((chapter_id, path, Path(path).stat().st_size))
        except OSError:
            continue
    return sizes


async def monitor_loop() -> None:
    while True:
        try:
            if library_import.is_due(datetime.now(timezone.utc)):
                run_in_background(library_import.check())
            if auto_releases.new_releases_due():
                run_in_background(auto_releases.look_at_new())
            await run_daily_scan(datetime.now(SCAN_TIME_ZONE))
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001 - keep the scheduler alive
            store.add_event(None, None, "error", f"Monitor loop error: {exc}")
        await asyncio.sleep(SCHEDULER_POLL_SECONDS)


def daily_scan_time() -> time:
    try:
        return datetime.strptime(store.get_setting("global_scan_time") or DEFAULT_SCAN_TIME, "%H:%M").time()
    except ValueError:
        return datetime.strptime(DEFAULT_SCAN_TIME, "%H:%M").time()


async def run_daily_scan(local_now: datetime) -> None:
    """Scan every monitored series once a day, resuming the rest after a restart."""
    scan_time = daily_scan_time()
    today = local_now.date().isoformat()
    if local_now.time() < scan_time or store.get_setting("last_global_scan_date") == today:
        return
    if scan_progress is not None:
        # A scan started by hand is still running, so look again shortly.
        return

    due_at = datetime.combine(local_now.date(), scan_time, tzinfo=local_now.tzinfo)
    await scan_all(
        [
            series
            for series in store.list_series()
            if series["enabled"] and not happened_since(series.get("last_checked_at"), due_at)
        ]
    )
    store.set_setting("last_global_scan_date", today)
    run_in_background(refresh_publication_info())


async def scan_all(series_list: list[dict[str, Any]]) -> None:
    """Scan series one after another and queue what is missing."""
    global scan_progress
    scan_progress = {"done": 0, "total": len(series_list), "title": ""}
    try:
        for index, series in enumerate(series_list):
            scan_progress = {"done": index, "total": len(series_list), "title": series["title"]}
            series_id = int(series["id"])
            await downloader.check_series(series_id, force_download=False)
            # Download separately, so a long queue does not hold up the next scan.
            run_in_background(download_after_releases(series_id))
        scanned = {int(series["id"]) for series in series_list}
        for series in store.list_series():
            if int(series["id"]) not in scanned and int(series["id"]) != library_import.reading:
                await downloader.check_files(int(series["id"]))
        store.set_setting("last_scan_at", datetime.now(timezone.utc).isoformat(timespec="seconds"))
        run_in_background(record_missing_file_sizes())
    finally:
        scan_progress = None


def happened_since(value: Any, moment: datetime) -> bool:
    try:
        happened_at = datetime.fromisoformat(str(value or ""))
    except ValueError:
        return False
    if happened_at.tzinfo is None:
        happened_at = happened_at.replace(tzinfo=timezone.utc)
    return happened_at >= moment


def decorate_chapter(chapter: dict[str, Any]) -> dict[str, Any]:
    enriched = dict(chapter)
    size_bytes = enriched.pop("file_size", None) if enriched.get("cbz_path") else None
    enriched["file_size_bytes"] = size_bytes
    enriched["file_size_label"] = format_file_size(size_bytes)
    return enriched


def format_file_size(size_bytes: int | None) -> str:
    if not size_bytes:
        return "—"
    if size_bytes >= 1024 * 1024:
        return f"{size_bytes / (1024 * 1024):.1f} MB"
    if size_bytes >= 1024:
        return f"{size_bytes / 1024:.1f} KB"
    return f"{size_bytes} B"


def display_version(value: str) -> str:
    cleaned = str(value or "").strip()
    if not cleaned:
        return "0.2.0"
    if re.fullmatch(r"[0-9a-f]{40}", cleaned):
        return cleaned[:7]
    return cleaned


def backup_named(url: str | None, backup_urls: list[str]) -> str | None:
    """The backup source with this address, or None if it is not one of them."""
    wanted = str(url or "").strip().rstrip("/").lower()
    return next((item for item in backup_urls if item.rstrip("/").lower() == wanted), None)


def without_primary_source(primary_url: str, backup_urls: list[str]) -> list[str]:
    primary_key = str(primary_url or "").strip().rstrip("/").lower()
    return [
        url
        for url in backup_urls
        if str(url or "").strip().rstrip("/").lower() != primary_key
    ]


def apply_catalog_match(data: dict[str, Any], match: dict[str, object]) -> None:
    data["metadata_provider"] = str(match.get("provider") or "anilist").strip() or "anilist"
    data["metadata_id"] = str(match.get("id") or "").strip() or None
    data["metadata_title"] = str(match.get("title") or "").strip() or None
    data["metadata_url"] = str(match.get("url") or "").strip() or None
    chapter_count = match.get("chapter_count")
    data["metadata_chapter_count"] = chapter_count if isinstance(chapter_count, int) else None


def path_within_library_roots(file_path: Path) -> bool:
    try:
        resolved = file_path.resolve()
    except OSError:
        resolved = file_path.absolute()
    for library_root in LIBRARY_ROOTS:
        try:
            resolved.relative_to(library_root.resolve())
        except (OSError, ValueError):
            continue
        return True
    return False
