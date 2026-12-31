"""Asks MangaDex which chapters are in each volume of a series, and what else it is called."""

from __future__ import annotations

from dataclasses import dataclass, field
from time import monotonic
from typing import Any

import httpx

from . import scraper
from .release_names import title_key

KEEP_SECONDS = 24 * 3600
RETRY_SECONDS = 10 * 60
# How MangaDex names the links to the catalogs a series is matched with.
CATALOG_LINKS = {"anilist": "al", "mangaupdates": "mu"}


@dataclass
class VolumeList:
    titles: list[str] = field(default_factory=list)
    volumes: dict[str, list[str]] = field(default_factory=dict)


class VolumeLists:
    def __init__(self) -> None:
        self._found: dict[tuple[str, ...], tuple[float, VolumeList]] = {}

    async def get(self, series: dict[str, Any]) -> VolumeList:
        """Never fails: without an answer the person enters the chapters by hand."""
        key = tuple(str(series.get(name) or "") for name in ("title", "metadata_provider", "metadata_id"))
        known = self._found.get(key)
        if known and monotonic() < known[0]:
            return known[1]
        try:
            found, seconds = await look_up(series), KEEP_SECONDS
        except (httpx.HTTPError, ValueError, KeyError, TypeError, AttributeError):
            found, seconds = VolumeList(), RETRY_SECONDS
        self._found[key] = (monotonic() + seconds, found)
        return found


async def look_up(series: dict[str, Any]) -> VolumeList:
    async with httpx.AsyncClient(headers=scraper.HEADERS, timeout=20, follow_redirects=True) as client:
        names = dict.fromkeys(str(series.get(name) or "") for name in ("title", "metadata_title"))
        for name in filter(None, names):
            ratings = [("contentRating[]", rating) for rating in ("safe", "suggestive", "erotica", "pornographic")]
            response = await client.get(f"{scraper.MANGADEX_API_BASE}/manga", params=[("title", name), ("limit", 20), *ratings])
            response.raise_for_status()
            manga = pick(series, response.json()["data"])
            if manga:
                break
        else:
            return VolumeList()
        response = await client.get(f"{scraper.MANGADEX_API_BASE}/manga/{manga['id']}/aggregate")
        response.raise_for_status()
        volumes = response.json().get("volumes") or {}
    result = VolumeList(titles=titles_of(manga))
    for name, volume in volumes.items() if isinstance(volumes, dict) else []:
        chapters = volume.get("chapters") or {}
        # An empty or single entry can arrive as a list.
        entries = chapters.values() if isinstance(chapters, dict) else chapters
        result.volumes[str(name)] = [str(item["chapter"]) for item in entries]
    return result


def titles_of(manga: dict[str, Any]) -> list[str]:
    attributes = manga["attributes"]
    groups = [attributes.get("title") or {}, *(attributes.get("altTitles") or [])]
    return list(dict.fromkeys(str(title) for group in groups for title in group.values() if title))


def pick(series: dict[str, Any], found: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The entry with the same catalog number, or else the only one with exactly this title."""
    link = CATALOG_LINKS.get(str(series.get("metadata_provider") or ""))
    number = str(series.get("metadata_id") or "")
    if link and number:
        for manga in found:
            if str((manga["attributes"].get("links") or {}).get(link) or "") == number:
                return manga
    wanted = {title_key(str(series.get(name) or "")) for name in ("title", "metadata_title")} - {""}
    same = [manga for manga in found if wanted & {title_key(title) for title in titles_of(manga)}]
    # Another catalog number means another series, whatever its title.
    if link and number:
        same = [manga for manga in same if not (manga["attributes"].get("links") or {}).get(link)]
    return same[0] if len(same) == 1 else None
