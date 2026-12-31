"""Compares the chapter lists of a series on several sites, and recommends which to use."""

from __future__ import annotations

import asyncio
from collections.abc import Collection
from time import monotonic
from typing import Any

from . import scraper
from .site_limits import SiteLimits, is_refusal, requested_wait
from .store import canonical_chapter_key

MOST_BACKUPS = 2
MOST_SITES = 8
READ_SECONDS = 45
REMEMBER_SECONDS = 10 * 60
# A main source may miss this share of the longest list if it has newer chapters.
NEARLY_COMPLETE = 0.9
# A site numbers the series the same way if most of its chapters are on the main list too.
SAME_NUMBERING = 0.6
USEFUL_SHARE = 0.5


class SourceCompare:
    """Reads chapter lists, and remembers them for a few minutes."""

    def __init__(self) -> None:
        self._lists: dict[str, tuple[float, list[str]]] = {}
        self._few_at_once = asyncio.Semaphore(6)

    async def compare(self, urls: list[str], limits: SiteLimits, request_delay: float = 0.0) -> dict[str, Any]:
        lists = await asyncio.gather(*(self._numbers(url, limits, request_delay) for url in urls))
        return recommend(dict(zip(urls, lists)), limits.known_sites())

    async def _numbers(self, url: str, limits: SiteLimits, request_delay: float) -> list[str] | None:
        """The chapter numbers a site lists, or None if it could not be read."""
        now = monotonic()
        self._lists = {key: item for key, item in self._lists.items() if item[0] > now - REMEMBER_SECONDS}
        if url in self._lists:
            return self._lists[url][1]
        site = scraper.url_site(url)
        if site in limits.paused():
            return None
        try:
            async with self._few_at_once:
                _, chapters = await asyncio.wait_for(scraper.discover_chapters(url, request_delay=request_delay), READ_SECONDS)
        except Exception as exc:  # noqa: BLE001 - one site must not stop the others
            if is_refusal(exc):
                limits.refused(site, requested_wait(exc))
            return None
        numbers = list(dict.fromkeys(canonical_chapter_key(item["chapter_key"]) for item in chapters))
        self._lists[url] = (now, numbers)
        return numbers


async def find_more(titles: list[str], known_urls: list[str], only: str = "") -> list[dict[str, str]]:
    """Look for the same title on the sites that are not among the known sources, or on only one of them."""
    known = [scraper.url_site(url) for url in known_urls]
    if any(scraper.is_nsfw_source(url) for url in known_urls):
        return []
    keys = {scraper.normalize_artwork_key(title) for title in titles} - {""}
    sites = [
        (group, site)
        for group, site in scraper.searchable_sites()
        if not site.get("nsfw") and not any(scraper.site_matches(host, site) for host in known)
        and (not only or scraper.site_matches(only, site))
    ]
    few_at_once = asyncio.Semaphore(6)

    async def ask(search: Any) -> list[Any]:
        async with few_at_once:
            try:
                return await asyncio.wait_for(search, READ_SECONDS)
            except Exception:  # noqa: BLE001 - one site must not stop the others
                return []

    found: list[dict[str, str]] = []
    if only in ("", "atsu.moe") and "atsu.moe" not in known:
        for entry in await ask(scraper.search_atsumaru_catalog(titles[0], limit=8)):
            names = {scraper.normalize_artwork_key(name) for name in (entry["title"], *entry["titles"])}
            if entry.get("url") and names & keys and "novel" not in str(entry.get("format") or "").lower():
                found.append({"title": entry["title"], "url": entry["url"], "site_name": "Atsumaru"})
                break
    answers = await asyncio.gather(
        *(
            ask(scraper.search_supported_site(titles[0], provider=str(group["provider"]), family=str(group["family"]), site=site))
            for group, site in sites
        )
    )
    for candidates in answers:
        same = next((item for item in candidates if scraper.normalize_artwork_key(item.title) in keys), None)
        if same:
            found.append({"title": same.title, "url": same.url, "site_name": same.site_name})
    return found[: max(0, MOST_SITES - len(known_urls))]


def recommend(lists: dict[str, list[str] | None], slow_sites: Collection[str]) -> dict[str, Any]:
    """Choose a main source, backups and a bulk source, with a short reason for each site.

    ``lists`` holds each address with its chapter numbers, best guess first.
    ``slow_sites`` are known to refuse big downloads.
    """
    readable = {url: numbers for url, numbers in lists.items() if numbers}
    if not readable:
        return {
            "main": "",
            "bulk": "",
            "most_complete": "",
            "sources": [{"url": url, "role": "", "note": unreadable(numbers)} for url, numbers in lists.items()],
        }
    counts = {url: count_whole(numbers) for url, numbers in readable.items()}
    longest = max(counts.values())

    def agreeing(url: str) -> int:
        numbers = set(readable[url])
        return sum(len(numbers & set(other)) >= len(other) * SAME_NUMBERING for other in readable.values())

    # Of equally new sites, one that numbers like the others has more backups. Then the first wins.
    main = max(
        (url for url in readable if counts[url] >= longest * NEARLY_COMPLETE),
        key=lambda url: (newest(readable[url], counts[url]), agreeing(url), counts[url]),
    )
    main_numbers = set(readable[main])
    shared = {url: len(main_numbers & set(numbers)) for url, numbers in readable.items()}
    same = {url for url, numbers in readable.items() if shared[url] >= len(numbers) * SAME_NUMBERING}
    useful = [url for url in readable if url != main and url in same and shared[url] >= len(main_numbers) * USEFUL_SHARE]
    backups = sorted(useful, key=lambda url: -shared[url])[:MOST_BACKUPS]

    def describe(url: str) -> dict[str, str]:
        if url not in readable:
            return {"url": url, "role": "", "note": unreadable(lists[url])}
        total = f"{len(main_numbers):,}"
        if url == main:
            note = f"{describe_count(readable[url])}."
        elif url not in same:
            by_season = has_seasons(readable[url]) and not has_seasons(readable[main])
            how = "by season" if by_season else "differently"
            note = f"Numbers it {how}, so only {shared[url]:,} of the {total} match."
        elif url in useful:
            note = f"Has {shared[url]:,} of the {total}, with the same numbers."
        else:
            note = f"Has only {shared[url]:,} of the {total}."
        return {"url": url, "role": "main" if url == main else "backup" if url in backups else "", "note": note}

    bulk = ""
    if scraper.url_site(main) in slow_sites:
        bulk = next((url for url in backups if scraper.url_site(url) not in slow_sites), "")
    longest_url = main if len(readable) > 1 and counts[main] == longest else ""
    return {"main": main, "bulk": bulk, "most_complete": longest_url, "sources": [describe(url) for url in lists]}


def unreadable(numbers: list[str] | None) -> str:
    return "Its chapter list could not be read." if numbers is None else "It lists no chapters."


def has_seasons(numbers: list[str]) -> bool:
    return any(scraper.is_season_key(number) for number in numbers)


def count_whole(numbers: list[str]) -> int:
    """Count chapters without the extras in between, such as 10.5."""
    return len({number.split(".")[0] for number in numbers})


def newest(numbers: list[str], count: int) -> float:
    """How far a site is. Numbers that restart each season say little, so those chapters are counted."""
    top = scraper.highest_plain_number(numbers)
    # A number far beyond the count is a mistake on the site.
    return count if top is None or has_seasons(numbers) or top > count * 1.5 + 10 else top


def describe_count(numbers: list[str]) -> str:
    chapters = "1 chapter" if len(numbers) == 1 else f"{len(numbers):,} chapters"
    top = scraper.highest_plain_number(numbers)
    return chapters if top is None or has_seasons(numbers) else f"{chapters}, newest {top:g}"
