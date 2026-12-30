"""Turns catalog and source lookups into what the Add new page and library show."""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterable
from typing import Any, NamedTuple
from urllib.parse import quote, unquote, urlparse

from . import scraper

ONGOING = "ongoing"
ENDED = "ended"
STATUS_NAMES = {
    "releasing": ONGOING,
    "ongoing": ONGOING,
    "publishing": ONGOING,
    "hiatus": ONGOING,
    "on hiatus": ONGOING,
    "not yet released": ONGOING,
    "finished": ENDED,
    "completed": ENDED,
    "complete": ENDED,
    "ended": ENDED,
    "cancelled": ENDED,
    "canceled": ENDED,
    "discontinued": ENDED,
}
COUNTRY_TYPES = {"JP": "Manga", "KR": "Manhwa", "CN": "Manhua", "TW": "Manhua"}
TYPE_NAMES = {"manga": "Manga", "manhwa": "Manhwa", "manhua": "Manhua", "webtoon": "Manhwa"}
# Ecchi, mature and smut stay visible: they are not adults only.
NSFW_GENRES = {"adult", "hentai"}
DISCOVER_LIMIT = 12
# AniList allows about 30 requests a minute.
TITLE_LOOKUP_DELAY = 2.0


class PublicationInfo(NamedTuple):
    status: str
    comic_type: str
    # None when the catalog does not say.
    nsfw: bool | None = None


def publication_status(value: object) -> str:
    return STATUS_NAMES.get(str(value or "").strip().lower().replace("_", " "), "")


def comic_type(country: object, format_name: object) -> str:
    # AniList calls every comic MANGA, so its country decides.
    by_country = COUNTRY_TYPES.get(str(country or "").strip().upper(), "")
    return by_country or TYPE_NAMES.get(str(format_name or "").strip().lower(), "")


async def publication_info(series_list: Iterable[dict[str, Any]]) -> dict[int, PublicationInfo]:
    """Look up the details of each series. One that could not be reached is left out."""
    groups: dict[str, list[dict[str, Any]]] = {}
    for series in series_list:
        provider = str(series.get("metadata_provider") or "anilist").lower()
        groups.setdefault(provider if series.get("metadata_id") else "title", []).append(series)

    found: dict[int, PublicationInfo] = {}
    anilist = {
        str(series["metadata_id"]): series
        for series in groups.get("anilist", [])
        if str(series["metadata_id"]).isdigit()
    }
    ids = [int(item) for item in anilist]
    for start in range(0, len(ids), 50):
        try:
            entries = await asyncio.to_thread(scraper.fetch_anilist_entries_with_requests, ids[start : start + 50])
        except Exception:  # noqa: BLE001 - a missing label is not worth failing a scan
            continue
        by_id = {str(entry.get("id")): entry for entry in entries if isinstance(entry, dict)}
        for series in groups["anilist"]:
            entry = by_id.get(str(series["metadata_id"]))
            if entry:
                found[int(series["id"])] = PublicationInfo(
                    publication_status(entry.get("status")),
                    comic_type(entry.get("countryOfOrigin"), entry.get("format")),
                    entry.get("isAdult"),
                )

    lookups = (("mangaupdates", mangaupdates_info), ("atsumaru", atsumaru_info), ("title", title_info))
    for provider, lookup in lookups:
        for series in groups.get(provider, []):
            try:
                found[int(series["id"])] = await lookup(series)
            except Exception:  # noqa: BLE001 - same as above
                continue
    return found


async def title_info(series: dict[str, Any]) -> PublicationInfo:
    """Series added without a match: trust only an entry with exactly this title."""
    await asyncio.sleep(TITLE_LOOKUP_DELAY)
    for entry in await scraper.search_anilist_catalog(str(series["title"]), limit=5):
        if is_comic(entry) and int(entry.get("match_score") or 0) >= 2:
            return PublicationInfo(
                publication_status(entry.get("status")),
                comic_type(entry.get("country_of_origin"), entry.get("format")),
                entry.get("nsfw"),
            )
    return PublicationInfo("", "")


async def mangaupdates_info(series: dict[str, Any]) -> PublicationInfo:
    record = await scraper.fetch_json(
        f"{scraper.MANGAUPDATES_API_BASE}/series/{quote(str(series['metadata_id']), safe='')}"
    )
    completed = record.get("completed")
    status = "" if completed is None else ENDED if completed else ONGOING
    genres = record.get("genres")
    names = {str(item.get("genre")).lower() for item in genres if isinstance(item, dict)} if isinstance(genres, list) else None
    nsfw = None if names is None else bool(names & NSFW_GENRES)
    return PublicationInfo(status, comic_type("", record.get("type")), nsfw)


async def atsumaru_info(series: dict[str, Any]) -> PublicationInfo:
    matches = await scraper.search_atsumaru_catalog(
        str(series.get("metadata_title") or series["title"]), limit=12
    )
    match = next(item for item in matches if item["id"] == str(series["metadata_id"]))
    return PublicationInfo(publication_status(match.get("status")), comic_type("", match.get("format")))


async def discover(query: str, provider: str, library: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Search by title, or look up one pasted link, and merge the same title across sites."""
    if re.match(r"https?://", query, flags=re.IGNORECASE):
        if not scraper.host_is_supported(query):
            raise ValueError(f"{urlparse(query).netloc or query} is not a supported site.")
        sources = [await source_from_link(query)]
        catalog = await quiet(scraper.search_catalog(provider, sources[0]["title"], limit=5))
        catalog = [entry for entry in catalog if int(entry.get("match_score") or 0) >= 1]
    else:
        catalog, atsumaru, sites = await asyncio.gather(
            quiet(scraper.search_catalog(provider, query, limit=10)),
            quiet(scraper.search_atsumaru_catalog(query, limit=8)),
            quiet(scraper.search_supported_series(query, limit=24)),
        )
        sources = [
            {
                "title": entry["title"],
                "titles": entry["titles"],
                "url": entry["url"],
                "site_name": "Atsumaru",
                "entry": entry,
            }
            for entry in atsumaru
            if entry.get("url") and is_comic(entry)
        ] + sites
    return merge_sources(query, sources, [item for item in catalog if is_comic(item)], library)


async def quiet(work: Any) -> list[dict[str, Any]]:
    """One site being down must not empty the whole search."""
    try:
        return await work
    except Exception:  # noqa: BLE001
        return []


def is_comic(entry: dict[str, Any]) -> bool:
    return "novel" not in str(entry.get("format") or "").lower()


async def source_from_link(url: str) -> dict[str, Any]:
    host = scraper.clean_host(urlparse(url).netloc)
    site_name = next(
        (
            str(site["name"])
            for group in scraper.list_supported_sources()
            for site in group["sites"]
            if scraper.site_matches(host, site)
        ),
        host,
    )
    title = ""
    if scraper.detect_provider(url) == "atsumaru":
        try:
            _, manga, _ = await scraper.atsumaru_source_data(url)
            title = str(manga.get("title") or "").strip()
        except Exception:  # noqa: BLE001 - the person can still type the title
            title = ""
    else:
        try:
            title = await scraper.linked_series_title(url)
        except Exception:  # noqa: BLE001 - the person can still type the title
            title = ""
    return {"title": title or title_from_link(url), "url": url, "site_name": site_name}


def title_from_link(url: str) -> str:
    """Read a title from a series or chapter address."""
    parts = [unquote(part) for part in urlparse(url).path.split("/") if part]
    while len(parts) > 1 and re.match(r"(?:chapter|ch|ep|episode)[-_ ]*\d|\d+$", parts[-1], re.IGNORECASE):
        parts.pop()
    slug = re.sub(r"\.(?:html?|php)$", "", parts[-1], flags=re.IGNORECASE) if parts else ""
    slug = re.sub(r"[-_ ](?:chapter|ch)[-_ ]*\d.*$", "", slug, flags=re.IGNORECASE)
    words = [word for word in re.split(r"[-_\s]+", slug) if word]
    return " ".join(word[:1].upper() + word[1:] for word in words)


def merge_sources(
    query: str,
    sources: list[dict[str, Any]],
    catalog: list[dict[str, Any]],
    library: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    key_of = scraper.normalize_artwork_key
    # Every known spelling of a title points at the first catalog entry that uses it.
    entry_for: dict[str, dict[str, Any]] = {}
    for entry in catalog:
        for title in (entry.get("title"), *entry.get("titles", [])):
            if key_of(title):
                entry_for.setdefault(key_of(title), entry)

    groups: dict[str, dict[str, Any]] = {}
    group_for: dict[str, str] = {}
    for source in sources:
        keys = [key_of(title) for title in (source["title"], *source.get("titles", [])) if key_of(title)]
        if not keys:
            keys = [source["url"]]
        entry = next((entry_for[key] for key in keys if key in entry_for), None)
        if entry:
            group_key = f"{entry['provider']}:{entry['id']}"
        else:
            group_key = next((group_for[key] for key in keys if key in group_for), keys[0])
        for key in keys:
            group_for.setdefault(key, group_key)
        group = groups.setdefault(group_key, {"title": source["title"], "entry": entry, "sources": []})
        # A site's own catalog entry still has a cover and status when nothing else matches.
        group["entry"] = group["entry"] or source.get("entry")
        if source["url"] not in {item["url"] for item in group["sources"]}:
            group["sources"].append({"url": source["url"], "site_name": source["site_name"], "title": source["title"]})

    results = [describe_group(group, library) for group in groups.values()]
    wanted = key_of(query)
    wanted_words = set(wanted.split())

    def closeness(result: dict[str, Any]) -> tuple[int, int, int]:
        keys = [key_of(title) for title in result.pop("titles")]
        exact = result["exact"] = any(key == wanted for key in keys)
        contains = any(wanted and wanted in key for key in keys)
        shared = max((len(wanted_words & set(key.split())) for key in keys), default=0)
        return (0 if exact else 1 if contains else 2, -shared, -len(result["sources"]))

    ranked = sorted(((closeness(result), index, result) for index, result in enumerate(results)), key=lambda item: item[:2])
    return [item[2] for item in ranked[:DISCOVER_LIMIT]]


def describe_group(group: dict[str, Any], library: list[dict[str, Any]]) -> dict[str, Any]:
    entry = group["entry"] or {}
    title = str(entry.get("title") or group["title"])
    titles = [title, group["title"], *entry.get("titles", []), *(item["title"] for item in group["sources"])]
    tracked = find_tracked(titles, group["sources"], entry, library)
    return {
        "title": title,
        "titles": titles,
        "type": comic_type(entry.get("country_of_origin"), entry.get("format")),
        "status": publication_status(entry.get("status")),
        "description": str(entry.get("description") or ""),
        "cover_image_url": str(entry.get("cover_image_url") or ""),
        "sources": group["sources"],
        "library_id": int(tracked["id"]) if tracked else None,
        "metadata": {
            "metadata_provider": entry["provider"],
            "metadata_id": str(entry["id"]),
            "metadata_title": entry.get("title"),
            "metadata_url": entry.get("url"),
            "metadata_chapter_count": entry.get("chapter_count"),
        }
        if entry.get("id")
        else None,
    }


def find_tracked(
    titles: list[str],
    sources: list[dict[str, Any]],
    entry: dict[str, Any],
    library: list[dict[str, Any]],
) -> dict[str, Any] | None:
    keys = {scraper.normalize_artwork_key(title) for title in titles} - {""}
    urls = {str(source["url"]).rstrip("/").lower() for source in sources}
    for series in library:
        saved_urls = {
            str(url).rstrip("/").lower()
            for url in (series.get("source_url"), *series.get("backup_source_urls", []))
            if url
        }
        same_entry = bool(entry.get("id")) and (
            str(series.get("metadata_provider") or ""),
            str(series.get("metadata_id") or ""),
        ) == (str(entry.get("provider")), str(entry.get("id")))
        if urls & saved_urls or same_entry or scraper.normalize_artwork_key(series.get("title")) in keys:
            return series
    return None
