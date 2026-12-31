from __future__ import annotations

import asyncio
import ipaddress
import json
import re
import socket
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from html import unescape
from pathlib import PurePosixPath
from time import monotonic
from urllib.parse import quote, quote_plus, urljoin, urlparse

import httpx
from bs4 import BeautifulSoup


HEADERS = {
    "User-Agent": "Sakurarr/1.0 (+local personal archiver)",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
    "Accept-Language": "en-US,en;q=0.9",
}

BROWSERLIKE_HEADERS = {
    "User-Agent": "Mozilla/5.0",
    "Accept": HEADERS["Accept"],
    "Accept-Language": HEADERS["Accept-Language"],
}

ANILIST_GRAPHQL_URL = "https://graphql.anilist.co"
MANGAUPDATES_API_BASE = "https://api.mangaupdates.com/v1"
KITSU_API_BASE = "https://kitsu.io/api/edge"
JIKAN_API_BASE = "https://api.jikan.moe/v4"
MANGADEX_API_BASE = "https://api.mangadex.org"
MANGADEX_COVERS_BASE = "https://uploads.mangadex.org/covers"
ATSUMARU_BASE = "https://atsu.moe"
ATSUMARU_CDN_BASE = "https://cdn.atsu.moe"
OMEGA_BASE = "https://omegascans.org"
OMEGA_API_BASE = "https://api.omegascans.org"
NHENTAI_API_BASE = "https://nhentai.net/api/v2"
NHENTAI_THUMBNAIL_BASE = "https://t1.nhentai.net"
FOX_READER_ORIGINS = {
    "mangahere.cc": "https://m.mangahere.cc",
    "fanfox.net": "https://m.fanfox.net",
}
FOX_CHAPTER_PART = re.compile(r"c(\d+(?:\.\d+)?)", re.IGNORECASE)
MINOR_LABELS = re.compile(r"(?<![a-z])(?:loli|lolis|lolicon|shota|shotas|shotacon|toddlercon)(?![a-z])", re.IGNORECASE)
MANGADEX_MAX_COVER_FETCH = 100
MANGADEX_ARTWORK_VARIANT_WORDS = {
    "official",
    "colored",
    "colour",
    "color",
    "digital",
    "comic",
    "comics",
    "edition",
    "editions",
    "deluxe",
    "premium",
    "full",
}
ARTWORK_SEARCH_LIMIT = 5
ARTWORK_MIN_POSTER_CHOICES = 5
ARTWORK_CACHE_TTL_SECONDS = 60 * 60 * 12
ARTWORK_EMPTY_CACHE_TTL_SECONDS = 60 * 60
MAX_ARTWORK_BYTES = 25 * 1024 * 1024
MAX_ARTWORK_REDIRECTS = 5
IMAGE_MEDIA_TYPES = {
    "jpg": "image/jpeg",
    "png": "image/png",
    "webp": "image/webp",
    "gif": "image/gif",
    "avif": "image/avif",
    "heic": "image/heic",
    "jxl": "image/jxl",
    "bmp": "image/bmp",
}
JIKAN_REQUEST_GAP_SECONDS = 1.25
JIKAN_TIMEOUT_SECONDS = (4, 10)  # connect, read
JIKAN_RETRY_AFTER_SECONDS = 60 * 10
PRIMARY_SOURCE_SEARCH_DOMAINS = {"weebcentral.com", "mangack.com"}

SERIES_ART_META_SELECTORS = (
    ("meta[property='og:image']", "content"),
    ("meta[name='twitter:image']", "content"),
    ("meta[itemprop='image']", "content"),
    ("meta[name='twitter:image:src']", "content"),
)

SERIES_ART_IMAGE_SELECTORS = (
    ".summary_image img",
    ".summary-content img",
    ".profile-manga.summary-layout-1 img",
    ".tab-summary img",
    ".post-content_item .summary_image img",
    ".series-information img",
    ".series-profile img",
    ".thumb img",
    ".post-title-item img",
)

TCB_SITES = (
    {
        "name": "TCB One Piece Chapters",
        "domain": "tcbonepiecechapters.com",
    },
)

WORDPRESS_MANGA_SITES = (
    {"name": "OP Chapters", "domain": "opchapters.com"},
    {"name": "Mangalink", "domain": "linkmanga.com"},
    {"name": "PAWMANGA", "domain": "pawmanga.com"},
    {"name": "Mangaclash", "domain": "toonclash.com"},
    {"name": "Aqua Manga", "domain": "aquareader.org"},
    {"name": "Mangahot", "domain": "manhuahot.com"},
    {"name": "CoffeeManga", "domain": "coffeemanga.ink"},
    {"name": "MangaSushi", "domain": "mangasushi.org"},
    {"name": "Mangazin", "domain": "mangazin.org"},
    {"name": "Manhwatoon", "domain": "manhwatoon.me"},
    {"name": "Kingofshojo", "domain": "kingofshojo.com"},
    {"name": "Rokari Comics", "domain": "rokaricomics.com"},
    {"name": "Reset Scans", "domain": "reset-scans.org"},
    {"name": "Flame Scans", "domain": "flamescans.lol"},
    {"name": "Mangack", "domain": "mangack.com"},
    {"name": "MangaRead", "domain": "mangaread.org"},
    {"name": "Lilymanga", "domain": "lilymanga.net"},
    {"name": "Rawkuma", "domain": "rawkuma.net"},
    {"name": "KDT Scans", "domain": "silentquill.net"},
    {"name": "Galaxy Manga", "domain": "galaxymanga.io"},
    {"name": "Manhuarm MTL", "domain": "manhuarmtl.com"},
)

TODAY_BOOK_SITES = (
    {"name": "Today Manga", "domain": "todaymanga.com"},
)

SERIALIZED_COMIC_SITES = (
    {"name": "Temple Scan", "domain": "templescan.net"},
    {
        "name": "Diva Scans",
        "domain": "divascans.org",
        "aliases": ["divascans.com"],
        "url": "https://divascans.com/",
    },
)

NEXT_SERIES_SITES = (
    {"name": "Flame Comics", "domain": "flamecomics.xyz"},
)

WEBTOON_PORTAL_SITES = (
    {"name": "ManhwaZ", "domain": "manhwaz.com"},
    {"name": "ManhwaHub", "domain": "manhwahub.net"},
)

KURAMANGA_SITES = (
    {"name": "KuraManga", "domain": "kuramanga.com"},
)

WEEBCENTRAL_SITES = (
    {"name": "WeebCentral", "domain": "weebcentral.com"},
)

ATSUMARU_SITES = (
    {"name": "Atsumaru", "domain": "atsu.moe"},
)

FOX_SITES = (
    {"name": "MangaHere", "domain": "mangahere.cc", "url": "https://www.mangahere.cc/"},
    {"name": "FanFox", "domain": "fanfox.net"},
)

OMEGA_SITES = (
    {"name": "Omega Scans", "domain": "omegascans.org", "nsfw": True},
)

HENTAIHERE_SITES = (
    {"name": "HentaiHere", "domain": "hentaihere.com", "nsfw": True},
)

NHENTAI_SITES = (
    {"name": "nhentai", "domain": "nhentai.net", "nsfw": True},
)

SEARCHABLE_PROVIDERS = {
    "wordpress_manga",
    "webtoon_portal",
    "kuramanga",
    "weebcentral",
    "fox",
    "omega_scans",
    "hentaihere",
    "nhentai",
}

SUPPORTED_SOURCE_GROUPS = (
    {
        "provider": "tcb",
        "family": "Custom TCB HTML",
        "sites": TCB_SITES,
    },
    {
        "provider": "wordpress_manga",
        "family": "WordPress-style manga HTML",
        "sites": WORDPRESS_MANGA_SITES,
    },
    {
        "provider": "today_book",
        "family": "Book chapter-list HTML",
        "sites": TODAY_BOOK_SITES,
    },
    {
        "provider": "serialized_comic",
        "family": "Serialized comic HTML",
        "sites": SERIALIZED_COMIC_SITES,
    },
    {
        "provider": "next_series",
        "family": "Next.js series HTML",
        "sites": NEXT_SERIES_SITES,
    },
    {
        "provider": "webtoon_portal",
        "family": "Webtoon portal HTML",
        "sites": WEBTOON_PORTAL_SITES,
    },
    {
        "provider": "kuramanga",
        "family": "Flat series slug HTML",
        "sites": KURAMANGA_SITES,
    },
    {
        "provider": "weebcentral",
        "family": "WeebCentral HTML fragments",
        "sites": WEEBCENTRAL_SITES,
    },
    {
        "provider": "atsumaru",
        "family": "Atsumaru manga catalog and reader API",
        "sites": ATSUMARU_SITES,
    },
    {
        "provider": "fox",
        "family": "MangaHere and FanFox phone pages",
        "sites": FOX_SITES,
    },
    {
        "provider": "omega_scans",
        "family": "Omega Scans API",
        "sites": OMEGA_SITES,
    },
    {
        "provider": "hentaihere",
        "family": "HentaiHere HTML",
        "sites": HENTAIHERE_SITES,
    },
    {
        "provider": "nhentai",
        "family": "nhentai API",
        "sites": NHENTAI_SITES,
    },
)

WORDPRESS_IMAGE_SELECTORS = (
    ".reading-content img",
    ".entry-content img",
    ".chapter-content img",
    ".container-chapter-reader img",
    ".text-left img",
    ".page-break img",
    ".main-content img",
    ".wp-manga-chapter-img",
)

WORDPRESS_CHAPTER_LIST_SELECTORS = (
    "li.wp-manga-chapter a[href]",
    "#chapterlist a[href]",
    ".eplister a[href]",
)

WORDPRESS_CHAPTER_PATTERNS = (
    re.compile(r"/chapter(?:[-/]|%20)\d", re.IGNORECASE),
    re.compile(r"-chapter-\d", re.IGNORECASE),
    re.compile(r"/ch[-_ ]*\d", re.IGNORECASE),
    re.compile(r"/ch(?:apter)?[-_ ]*\d", re.IGNORECASE),
)

WORDPRESS_NUMERIC_IMAGE = re.compile(r"(\d{1,4})(?=\D*$)")


@dataclass(frozen=True)
class ChapterLink:
    url: str
    title: str
    chapter_key: str
    sort_key: float


@dataclass(frozen=True)
class PageImage:
    url: str
    page_number: int
    extension_hint: str


@dataclass(frozen=True)
class SourceSearchCandidate:
    title: str
    url: str
    score: int
    site_name: str
    site_domain: str
    provider: str
    family: str


@dataclass
class ArtworkMetadata:
    cover_image_url: str = ""
    hero_image_url: str = ""
    poster_choices: list[str] = field(default_factory=list)


ARTWORK_RESPONSE_CACHE: dict[tuple[str, str], tuple[float, dict[str, object]]] = {}
JIKAN_REQUEST_LOCK: asyncio.Lock | None = None
JIKAN_LAST_REQUEST_AT = 0.0
JIKAN_UNAVAILABLE_UNTIL = 0.0


async def fetch_html(url: str) -> str:
    try:
        async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=True) as client:
            response = await client.get(url)
            response.raise_for_status()
            return response.text
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 403:
            raise
    return await asyncio.to_thread(fetch_html_with_requests, url)


async def fetch_json(url: str) -> dict[str, object]:
    async with httpx.AsyncClient(headers=HEADERS, timeout=30, follow_redirects=True) as client:
        response = await client.get(url)
        response.raise_for_status()
        payload = response.json()
    if not isinstance(payload, dict):
        raise ValueError("The source returned an unexpected JSON response.")
    return payload


async def post_html(url: str, data: dict[str, str]) -> str:
    return await asyncio.to_thread(post_html_with_requests, url, data)


def page_client() -> httpx.AsyncClient:
    """A client to share between one chapter's page downloads."""
    return httpx.AsyncClient(headers=HEADERS, timeout=60, follow_redirects=True)


async def fetch_bytes(
    url: str,
    *,
    referer: str | None = None,
    client: httpx.AsyncClient | None = None,
) -> tuple[bytes, str]:
    headers = dict(HEADERS)
    headers["Accept"] = "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8"
    if referer:
        headers["Referer"] = referer
    try:
        if client is None:
            async with page_client() as single_use_client:
                response = await single_use_client.get(url, headers=headers)
        else:
            response = await client.get(url, headers=headers)
        response.raise_for_status()
        return response.content, response.headers.get("content-type", "")
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code != 403:
            raise
    return await asyncio.to_thread(fetch_bytes_with_requests, url, referer)


async def resolve_public_addresses(host: str, port: int) -> list[str]:
    """Resolve a host and refuse it when any address is private or reserved."""
    loop = asyncio.get_running_loop()
    try:
        records = await loop.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ValueError("The artwork host could not be found.") from exc
    addresses = list(dict.fromkeys(str(record[4][0]) for record in records))
    if not addresses or not all(address_is_public(address) for address in addresses):
        raise ValueError("The artwork host is not public.")
    # Containers often have no IPv6 route, so try IPv4 first.
    return sorted(addresses, key=lambda address: ":" in address)


def address_is_public(value: str) -> bool:
    try:
        address = ipaddress.ip_address(value)
    except ValueError:
        return False
    mapped = getattr(address, "ipv4_mapped", None)
    address = mapped or address
    return address.is_global and not address.is_multicast


async def fetch_public_image(url: str) -> tuple[bytes, str]:
    """Fetch artwork from the public internet only, and return it with its image type."""
    for headers in (HEADERS, BROWSERLIKE_HEADERS):
        try:
            content = await _fetch_public_bytes(url, headers)
            break
        except httpx.HTTPStatusError as exc:
            if exc.response.status_code != 403 or headers is BROWSERLIKE_HEADERS:
                raise
    extension = image_extension(content)
    if not extension:
        raise ValueError("That address did not return an image.")
    return content, IMAGE_MEDIA_TYPES[extension]


async def _fetch_public_bytes(url: str, headers: dict[str, str]) -> bytes:
    target = httpx.URL(url)
    # Environment proxies would resolve the host again and bypass the address check.
    async with httpx.AsyncClient(headers=headers, timeout=30, trust_env=False) as client:
        for _ in range(MAX_ARTWORK_REDIRECTS + 1):
            if target.scheme not in {"http", "https"} or not target.host:
                raise ValueError("Artwork must use an http or https address.")
            port = target.port or (443 if target.scheme == "https" else 80)
            redirect = None
            addresses = await resolve_public_addresses(target.host, port)
            for index, address in enumerate(addresses):
                # Connect to the address that was checked, so DNS cannot change in between.
                request = client.build_request(
                    "GET",
                    target.copy_with(host=address),
                    headers={"Host": target.netloc.decode("ascii")},
                    extensions={"sni_hostname": target.raw_host.decode("ascii")},
                )
                try:
                    response = await client.send(request, stream=True)
                except (httpx.ConnectError, httpx.ConnectTimeout):
                    if index == len(addresses) - 1:
                        raise
                    continue
                try:
                    if response.is_redirect:
                        redirect = target.join(response.headers["location"])
                        break
                    response.raise_for_status()
                    content = bytearray()
                    async for chunk in response.aiter_bytes():
                        content.extend(chunk)
                        if len(content) > MAX_ARTWORK_BYTES:
                            raise ValueError("The artwork file is too large.")
                    return bytes(content)
                finally:
                    await response.aclose()
            if redirect is not None:
                target = redirect
    raise ValueError("The artwork address redirected too many times.")


def fetch_html_with_requests(url: str) -> str:
    import requests

    response = requests.get(url, headers=BROWSERLIKE_HEADERS, timeout=30, allow_redirects=True)
    response.raise_for_status()
    return response.text


def post_html_with_requests(url: str, data: dict[str, str]) -> str:
    import requests

    headers = dict(BROWSERLIKE_HEADERS)
    headers["HX-Request"] = "true"
    response = requests.post(
        url,
        data=data,
        headers=headers,
        timeout=30,
        allow_redirects=True,
    )
    response.raise_for_status()
    return response.text


def fetch_bytes_with_requests(url: str, referer: str | None = None) -> tuple[bytes, str]:
    import requests

    headers = dict(BROWSERLIKE_HEADERS)
    headers["Accept"] = "image/avif,image/webp,image/apng,image/svg+xml,image/*,*/*;q=0.8"
    if referer:
        headers["Referer"] = referer
    response = requests.get(url, headers=headers, timeout=60, allow_redirects=True)
    response.raise_for_status()
    return response.content, response.headers.get("content-type", "")


def fetch_mangadex_search_with_requests(query: str, limit: int) -> dict[str, object]:
    import requests

    response = requests.get(
        f"{MANGADEX_API_BASE}/manga",
        params=[
            ("title", query),
            ("limit", limit),
            ("includes[]", "cover_art"),
        ],
        timeout=30,
        allow_redirects=True,
    )
    response.raise_for_status()
    return response.json()


def fetch_mangadex_covers_with_requests(manga_id: str, limit: int) -> dict[str, object]:
    import requests

    response = requests.get(
        f"{MANGADEX_API_BASE}/cover",
        params=[
            ("manga[]", manga_id),
            ("limit", min(max(limit, 1), MANGADEX_MAX_COVER_FETCH)),
        ],
        timeout=30,
        allow_redirects=True,
    )
    response.raise_for_status()
    return response.json()


def fetch_anilist_search_with_requests(query: str, limit: int) -> dict[str, object]:
    import requests

    response = requests.post(
        ANILIST_GRAPHQL_URL,
        json={
            "query": """
                query ($search: String, $perPage: Int) {
                  Page(perPage: $perPage) {
                    media(search: $search, type: MANGA, sort: SEARCH_MATCH) {
                      id
                      idMal
                      format
                      status
                      countryOfOrigin
                      isAdult
                      chapters
                      volumes
                      siteUrl
                      title {
                        romaji
                        english
                        native
                        userPreferred
                      }
                      synonyms
                      coverImage {
                        extraLarge
                        large
                        medium
                      }
                      bannerImage
                      description(asHtml: false)
                    }
                  }
                }
            """,
            "variables": {
                "search": query,
                "perPage": max(1, min(limit, 10)),
            },
        },
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": HEADERS["User-Agent"],
        },
        timeout=30,
        allow_redirects=True,
    )
    response.raise_for_status()
    return response.json()


def fetch_anilist_entries_with_requests(ids: list[int]) -> list[dict[str, object]]:
    """Read the publication details of up to 50 known entries in one request."""
    import requests

    response = requests.post(
        ANILIST_GRAPHQL_URL,
        json={
            "query": """
                query ($ids: [Int]) {
                  Page(perPage: 50) {
                    media(id_in: $ids, type: MANGA) {
                      id
                      status
                      format
                      countryOfOrigin
                      isAdult
                    }
                  }
                }
            """,
            "variables": {"ids": ids[:50]},
        },
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": HEADERS["User-Agent"],
        },
        timeout=30,
        allow_redirects=True,
    )
    response.raise_for_status()
    return response.json()["data"]["Page"]["media"]


def fetch_mangaupdates_search_with_requests(query: str, limit: int) -> dict[str, object]:
    import requests

    response = requests.post(
        f"{MANGAUPDATES_API_BASE}/series/search",
        json={
            "search": query,
            "perpage": max(1, min(limit, 25)),
        },
        headers={
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": HEADERS["User-Agent"],
        },
        timeout=30,
        allow_redirects=True,
    )
    response.raise_for_status()
    return response.json()


def fetch_kitsu_search_with_requests(query: str, limit: int) -> dict[str, object]:
    import requests

    response = requests.get(
        f"{KITSU_API_BASE}/manga",
        params={
            "filter[text]": query,
            "page[limit]": max(1, min(limit, 10)),
        },
        headers={
            "Accept": "application/vnd.api+json",
            "User-Agent": HEADERS["User-Agent"],
        },
        timeout=30,
        allow_redirects=True,
    )
    response.raise_for_status()
    return response.json()


def fetch_jikan_json_with_requests(path: str, params: dict[str, object] | None = None) -> dict[str, object]:
    import requests

    response = requests.get(
        f"{JIKAN_API_BASE}{path}",
        params=params or None,
        headers={
            "Accept": "application/json",
            "User-Agent": HEADERS["User-Agent"],
        },
        timeout=JIKAN_TIMEOUT_SECONDS,
        allow_redirects=True,
    )
    response.raise_for_status()
    return response.json()


def list_supported_sources() -> list[dict[str, object]]:
    return [
        {
            "provider": group["provider"],
            "family": group["family"],
            "count": len(group["sites"]),
            "sites": [
                {
                    "name": site["name"],
                    "domain": site["domain"],
                    "url": site.get("url") or f"https://{site['domain']}/",
                    # Whether a series can be looked for there by title.
                    "findable": not site.get("nsfw")
                    and (group["provider"] == "atsumaru" or str(group["provider"]) in SEARCHABLE_PROVIDERS),
                }
                for site in group["sites"]
            ],
        }
        for group in SUPPORTED_SOURCE_GROUPS
    ]


def supported_source_count() -> int:
    return sum(len(group["sites"]) for group in SUPPORTED_SOURCE_GROUPS)


def normalize_artwork_key(value: object) -> str:
    return re.sub(r"[^a-z0-9]+", " ", str(value or "").lower()).strip()


def dedupe_urls(urls: list[str]) -> list[str]:
    seen: set[str] = set()
    ordered: list[str] = []
    for url in urls:
        cleaned = normalize_url(url) if url else ""
        if not cleaned or cleaned in seen:
            continue
        seen.add(cleaned)
        ordered.append(cleaned)
    return ordered


def artwork_query_variants(title: str, source_url: str) -> list[str]:
    variants = [normalize_artwork_key(title)]
    slug = urlparse(source_url).path.rstrip("/").split("/")[-1] if source_url else ""
    slug = re.sub(r"[-_](?:\d+)$", "", slug)
    slug = normalize_artwork_key(slug)
    if slug:
        variants.append(slug)
    return [item for item in dict.fromkeys(variants) if item]


def artwork_match_rank(query_variants: set[str], candidate_titles: list[str]) -> int:
    candidate_keys = {
        normalize_artwork_key(candidate)
        for candidate in candidate_titles
        if normalize_artwork_key(candidate)
    }
    if query_variants & candidate_keys:
        return 2

    for candidate_key in candidate_keys:
        candidate_words = candidate_key.split()
        for query in query_variants:
            query_words = query.split()
            if not query_words or len(candidate_words) <= len(query_words):
                continue
            if candidate_words[: len(query_words)] != query_words:
                continue
            suffix_words = candidate_words[len(query_words) :]
            if suffix_words and all(word in MANGADEX_ARTWORK_VARIANT_WORDS for word in suffix_words):
                return 1
    return 0


def artwork_cache_key(title: str, source_url: str) -> tuple[str, str]:
    return normalize_artwork_key(title), normalize_url(source_url)


def get_cached_artwork(title: str, source_url: str) -> dict[str, object] | None:
    cache_entry = ARTWORK_RESPONSE_CACHE.get(artwork_cache_key(title, source_url))
    if not cache_entry:
        return None
    cached_at, payload = cache_entry
    # Look again sooner for a missing cover, since the lookup may just have failed.
    has_artwork = payload.get("cover_image_url") or payload.get("poster_choices")
    ttl = ARTWORK_CACHE_TTL_SECONDS if has_artwork else ARTWORK_EMPTY_CACHE_TTL_SECONDS
    if monotonic() - cached_at >= ttl:
        ARTWORK_RESPONSE_CACHE.pop(artwork_cache_key(title, source_url), None)
        return None
    return payload


def set_cached_artwork(title: str, source_url: str, payload: dict[str, object]) -> dict[str, object]:
    ARTWORK_RESPONSE_CACHE[artwork_cache_key(title, source_url)] = (monotonic(), payload)
    return payload


def preferred_artwork_url(*values: str) -> str:
    for value in values:
        cleaned = str(value or "").strip()
        if cleaned:
            return cleaned
    return ""


def merge_artwork_choices(*choice_groups: list[str]) -> list[str]:
    merged: list[str] = []
    for group in choice_groups:
        merged.extend(group)
    return dedupe_urls(merged)


def anilist_title_variants(item: dict[str, object]) -> list[str]:
    titles: list[str] = []
    title_block = item.get("title")
    if isinstance(title_block, dict):
        titles.extend(str(value).strip() for value in title_block.values() if str(value).strip())
    synonyms = item.get("synonyms")
    if isinstance(synonyms, list):
        titles.extend(str(value).strip() for value in synonyms if str(value).strip())
    return list(dict.fromkeys(titles))


def anilist_format_rank(value: object) -> int:
    normalized = str(value or "").strip().upper()
    return {
        "MANGA": 0,
        "ONE_SHOT": 1,
        "NOVEL": 8,
    }.get(normalized, 4)


def anilist_cover_url(item: dict[str, object]) -> str:
    cover_block = item.get("coverImage")
    if not isinstance(cover_block, dict):
        return ""
    return preferred_artwork_url(
        str(cover_block.get("extraLarge") or "").strip(),
        str(cover_block.get("large") or "").strip(),
        str(cover_block.get("medium") or "").strip(),
    )


def plain_text(value: object) -> str:
    """Drop the tags AniList puts in its descriptions."""
    return " ".join(BeautifulSoup(str(value or ""), "lxml").get_text(" ").split())


def anilist_catalog_match(item: dict[str, object]) -> dict[str, object]:
    title_block = item.get("title") if isinstance(item.get("title"), dict) else {}
    preferred_title = preferred_artwork_url(
        str(title_block.get("english") or "").strip(),
        str(title_block.get("userPreferred") or "").strip(),
        str(title_block.get("romaji") or "").strip(),
        str(title_block.get("native") or "").strip(),
    )
    item_id = str(item.get("id") or "").strip()
    site_url = str(item.get("siteUrl") or "").strip()
    if not site_url and item_id:
        site_url = f"https://anilist.co/manga/{item_id}"
    return {
        "provider": "anilist",
        "id": item_id,
        "title": preferred_title,
        "url": site_url,
        "format": str(item.get("format") or "").strip(),
        "status": str(item.get("status") or "").strip(),
        "country_of_origin": str(item.get("countryOfOrigin") or "").strip(),
        "nsfw": item.get("isAdult") if isinstance(item.get("isAdult"), bool) else None,
        "chapter_count": item.get("chapters") if isinstance(item.get("chapters"), int) else None,
        "volume_count": item.get("volumes") if isinstance(item.get("volumes"), int) else None,
        "cover_image_url": anilist_cover_url(item),
        "titles": anilist_title_variants(item),
        "description": plain_text(item.get("description")),
    }


async def search_anilist_catalog(query: str, limit: int = 8) -> list[dict[str, object]]:
    cleaned = " ".join(str(query or "").strip().split())
    if len(cleaned) < 2:
        return []
    payload = await asyncio.to_thread(
        fetch_anilist_search_with_requests,
        cleaned,
        max(1, min(limit, 12)),
    )
    media = payload.get("data", {}).get("Page", {}).get("media", [])
    if not isinstance(media, list):
        return []

    query_variants = {normalize_artwork_key(cleaned)}
    ranked: list[tuple[int, int, str, dict[str, object]]] = []
    for item in media:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        match_rank = artwork_match_rank(query_variants, anilist_title_variants(item))
        catalog_item = anilist_catalog_match(item)
        catalog_item["match_score"] = match_rank
        ranked.append(
            (
                -match_rank,
                anilist_format_rank(item.get("format")),
                str(catalog_item.get("title") or "").lower(),
                catalog_item,
            )
        )
    ranked.sort(key=lambda item: item[:3])
    return [item[3] for item in ranked[: max(1, min(limit, 12))]]


def mangaupdates_type_rank(value: object) -> int:
    normalized = str(value or "").strip().lower()
    return {
        "manhwa": 0,
        "manga": 1,
        "manhua": 2,
        "webtoon": 3,
        "novel": 9,
    }.get(normalized, 5)


def mangaupdates_catalog_match(record: dict[str, object]) -> dict[str, object]:
    image = record.get("image") if isinstance(record.get("image"), dict) else {}
    image_urls = image.get("url") if isinstance(image.get("url"), dict) else {}
    item_id = str(record.get("series_id") or "").strip()
    title = str(record.get("title") or "").strip()
    return {
        "provider": "mangaupdates",
        "id": item_id,
        "title": title,
        "url": str(record.get("url") or "").strip(),
        "format": str(record.get("type") or "").strip(),
        "status": "",
        "country_of_origin": "",
        # MangaUpdates does not expose a reliable current chapter total here.
        "chapter_count": None,
        "volume_count": None,
        "cover_image_url": preferred_artwork_url(
            str(image_urls.get("original") or "").strip(),
            str(image_urls.get("thumb") or "").strip(),
        ),
        "titles": [title] if title else [],
    }


async def search_mangaupdates_catalog(query: str, limit: int = 8) -> list[dict[str, object]]:
    cleaned = " ".join(str(query or "").strip().split())
    if len(cleaned) < 2:
        return []
    payload = await asyncio.to_thread(
        fetch_mangaupdates_search_with_requests,
        cleaned,
        max(1, min(limit, 12)),
    )
    results = payload.get("results", [])
    if not isinstance(results, list):
        return []

    query_variants = {normalize_artwork_key(cleaned)}
    ranked: list[tuple[int, int, str, dict[str, object]]] = []
    for result in results:
        record = result.get("record") if isinstance(result, dict) else None
        if not isinstance(record, dict) or not record.get("series_id"):
            continue
        catalog_item = mangaupdates_catalog_match(record)
        match_rank = artwork_match_rank(query_variants, catalog_item["titles"])
        catalog_item["match_score"] = match_rank
        ranked.append(
            (
                -match_rank,
                mangaupdates_type_rank(record.get("type")),
                str(catalog_item.get("title") or "").lower(),
                catalog_item,
            )
        )
    ranked.sort(key=lambda item: item[:3])
    return [item[3] for item in ranked[: max(1, min(limit, 12))]]


def atsumaru_catalog_match(document: dict[str, object]) -> dict[str, object]:
    item_id = str(document.get("id") or "").strip()
    title = str(document.get("title") or "").strip()
    raw_poster = document.get("poster")
    poster_path = str(raw_poster or "").strip()
    poster_url = urljoin(ATSUMARU_CDN_BASE + "/", poster_path.lstrip("/")) if poster_path else ""
    titles = [title]
    other_names = document.get("otherNames")
    if isinstance(other_names, list):
        titles.extend(str(value).strip() for value in other_names if str(value).strip())
    author_names = document.get("authors")
    authors = [str(value).strip() for value in author_names if str(value).strip()] if isinstance(author_names, list) else []
    count = document.get("chapterCount")
    return {
        "provider": "atsumaru",
        "id": item_id,
        "title": title,
        "url": f"{ATSUMARU_BASE}/manga/{item_id}" if item_id else "",
        "format": str(document.get("medium") or "").strip(),
        "status": str(document.get("status") or "").strip(),
        "country_of_origin": "",
        "chapter_count": count if isinstance(count, int) and count > 0 else None,
        "volume_count": None,
        "cover_image_url": poster_url,
        "titles": list(dict.fromkeys(titles)),
        "authors": authors,
        "year": document.get("year") if isinstance(document.get("year"), int) else None,
    }


async def search_atsumaru_catalog(query: str, limit: int = 8) -> list[dict[str, object]]:
    cleaned = " ".join(str(query or "").strip().split())
    if len(cleaned) < 2:
        return []
    bounded_limit = max(1, min(limit, 12))
    payload = await fetch_json(
        f"{ATSUMARU_BASE}/collections/manga/documents/search"
        f"?q={quote_plus(cleaned)}&query_by=title,otherNames&limit={bounded_limit}"
    )
    hits = payload.get("hits", [])
    if not isinstance(hits, list):
        return []

    query_variants = {normalize_artwork_key(cleaned)}
    ranked: list[tuple[int, str, dict[str, object]]] = []
    for hit in hits:
        document = hit.get("document") if isinstance(hit, dict) else None
        if not isinstance(document, dict) or not document.get("id"):
            continue
        catalog_item = atsumaru_catalog_match(document)
        match_rank = artwork_match_rank(query_variants, catalog_item["titles"])
        catalog_item["match_score"] = match_rank
        ranked.append((-match_rank, str(catalog_item.get("title") or "").lower(), catalog_item))
    ranked.sort(key=lambda item: item[:2])
    return [item[2] for item in ranked[:bounded_limit]]


async def search_catalog(provider: str, query: str, limit: int = 8) -> list[dict[str, object]]:
    normalized_provider = str(provider or "anilist").strip().lower()
    if normalized_provider == "anilist":
        return await search_anilist_catalog(query, limit=limit)
    if normalized_provider == "mangaupdates":
        return await search_mangaupdates_catalog(query, limit=limit)
    if normalized_provider == "atsumaru":
        return await search_atsumaru_catalog(query, limit=limit)
    raise ValueError(f"Unsupported catalog provider: {provider}")


def kitsu_title_variants(attributes: dict[str, object]) -> list[str]:
    titles: list[str] = []
    titles.append(str(attributes.get("canonicalTitle") or "").strip())
    titles.append(str(attributes.get("slug") or "").replace("-", " ").strip())
    abbreviated = attributes.get("abbreviatedTitles")
    if isinstance(abbreviated, list):
        titles.extend(str(value).strip() for value in abbreviated if str(value).strip())
    title_block = attributes.get("titles")
    if isinstance(title_block, dict):
        titles.extend(str(value).strip() for value in title_block.values() if str(value).strip())
    return [item for item in dict.fromkeys(titles) if item]


def kitsu_subtype_rank(value: object) -> int:
    normalized = str(value or "").strip().lower()
    return {
        "manga": 0,
        "manhwa": 0,
        "manhua": 0,
        "oel": 0,
        "oneshot": 1,
        "doujin": 2,
        "novel": 8,
    }.get(normalized, 4)


def kitsu_image_url(image_block: object) -> str:
    if not isinstance(image_block, dict):
        return ""
    return preferred_artwork_url(
        str(image_block.get("original") or "").strip(),
        str(image_block.get("large") or "").strip(),
        str(image_block.get("medium") or "").strip(),
        str(image_block.get("small") or "").strip(),
    )


def jikan_title_variants(item: dict[str, object]) -> list[str]:
    titles: list[str] = [
        str(item.get("title") or "").strip(),
        str(item.get("title_english") or "").strip(),
        str(item.get("title_japanese") or "").strip(),
    ]
    variants = item.get("titles")
    if isinstance(variants, list):
        for entry in variants:
            if isinstance(entry, dict):
                titles.append(str(entry.get("title") or "").strip())
    return [item for item in dict.fromkeys(titles) if item]


def jikan_type_rank(value: object) -> int:
    normalized = str(value or "").strip().lower()
    return {
        "manga": 0,
        "manhwa": 0,
        "manhua": 0,
        "one-shot": 1,
        "doujinshi": 2,
        "light novel": 8,
        "novel": 8,
    }.get(normalized, 4)


def jikan_primary_image_url(item: dict[str, object]) -> str:
    images = item.get("images")
    if not isinstance(images, dict):
        return ""
    for key in ("jpg", "webp"):
        image_block = images.get(key)
        if isinstance(image_block, dict):
            resolved = preferred_artwork_url(
                str(image_block.get("large_image_url") or "").strip(),
                str(image_block.get("image_url") or "").strip(),
                str(image_block.get("small_image_url") or "").strip(),
            )
            if resolved:
                return resolved
    return ""


def jikan_picture_urls(payload: dict[str, object], limit: int) -> list[str]:
    urls: list[str] = []
    for item in payload.get("data", []):
        if not isinstance(item, dict):
            continue
        urls.append(
            preferred_artwork_url(
                str(item.get("jpg", {}).get("large_image_url") or "").strip()
                if isinstance(item.get("jpg"), dict)
                else "",
                str(item.get("jpg", {}).get("image_url") or "").strip()
                if isinstance(item.get("jpg"), dict)
                else "",
                str(item.get("webp", {}).get("large_image_url") or "").strip()
                if isinstance(item.get("webp"), dict)
                else "",
                str(item.get("webp", {}).get("image_url") or "").strip()
                if isinstance(item.get("webp"), dict)
                else "",
            )
        )
    return dedupe_urls(urls)[:limit]


def mangadex_title_variants(attributes: dict[str, object]) -> list[str]:
    titles: list[str] = []
    title_block = attributes.get("title")
    if isinstance(title_block, dict):
        titles.extend(str(value).strip() for value in title_block.values() if str(value).strip())
    alt_titles = attributes.get("altTitles")
    if isinstance(alt_titles, list):
        for entry in alt_titles:
            if isinstance(entry, dict):
                titles.extend(str(value).strip() for value in entry.values() if str(value).strip())
    return list(dict.fromkeys(titles))


def mangadex_cover_sort_key(cover: dict[str, object]) -> tuple[int, int, Decimal, str, str]:
    raw_volume = str(cover.get("volume") or "").strip()
    locale = str(cover.get("locale") or "").strip().lower()
    try:
        volume_value = Decimal(raw_volume) if raw_volume else Decimal("9999")
    except InvalidOperation:
        volume_value = Decimal("9999")
    locale_rank = {"en": 0, "ja": 1, "ko": 2, "es": 3}.get(locale, 9)
    volume_rank = 0 if raw_volume == "1" else 1
    return (
        volume_rank,
        locale_rank,
        volume_value,
        locale,
        str(cover.get("file_name") or ""),
    )


def mangadex_cover_urls(manga_id: str, payload: dict[str, object], limit: int) -> list[str]:
    entries: list[dict[str, object]] = []
    for item in payload.get("data", []):
        if not isinstance(item, dict):
            continue
        attributes = item.get("attributes")
        if not isinstance(attributes, dict):
            continue
        file_name = str(attributes.get("fileName") or "").strip()
        if not file_name:
            continue
        entries.append(
            {
                "file_name": file_name,
                "locale": str(attributes.get("locale") or "").strip(),
                "volume": str(attributes.get("volume") or "").strip(),
            }
        )
    entries.sort(key=mangadex_cover_sort_key)
    return [
        f"{MANGADEX_COVERS_BASE}/{manga_id}/{entry['file_name']}.512.jpg"
        for entry in entries[:limit]
    ]


def absolute_image_url(base_url: str, raw_url: str) -> str:
    if not raw_url:
        return ""
    return normalize_url(urljoin(base_url, raw_url))


def is_generic_series_artwork_url(url: str) -> bool:
    parsed = urlparse(url)
    lowered_path = parsed.path.lower()
    file_name = PurePosixPath(lowered_path).name
    stem = PurePosixPath(file_name).stem.lower()

    if lowered_path.endswith((".svg", ".gif")):
        return True

    if re.search(r"/img/ch\d+", lowered_path):
        return True

    blocked_tokens = (
        "logo",
        "favicon",
        "avatar",
        "placeholder",
        "default",
        "sprite",
        "site-icon",
    )
    return any(token in lowered_path or token in stem for token in blocked_tokens)


async def extract_series_page_artwork(source_url: str) -> list[str]:
    # Only supported sites: this address comes straight from the request.
    if detect_provider(source_url) in {None, "tcb"}:
        return []
    if detect_provider(source_url) == "atsumaru":
        return await atsumaru_posters(source_url)
    if detect_provider(source_url) in {"fox", "omega_scans", "hentaihere", "nhentai"}:
        return await catalog_covers(source_url)

    html = await fetch_html(source_url)
    soup = BeautifulSoup(html, "lxml")
    image_urls: list[str] = []

    for selector, attribute in SERIES_ART_META_SELECTORS:
        for node in soup.select(selector):
            value = str(node.get(attribute) or "").strip()
            if value:
                resolved = absolute_image_url(source_url, value)
                if resolved and not is_generic_series_artwork_url(resolved):
                    image_urls.append(resolved)

    for selector in SERIES_ART_IMAGE_SELECTORS:
        for node in soup.select(selector):
            value = str(node.get("data-src") or node.get("src") or "").strip()
            if value:
                resolved = absolute_image_url(source_url, value)
                if resolved and not is_generic_series_artwork_url(resolved):
                    image_urls.append(resolved)

    return dedupe_urls(image_urls)


async def search_anilist_artwork(title: str, source_url: str) -> ArtworkMetadata:
    queries = artwork_query_variants(title, source_url)
    query_variants = set(queries)
    if not query_variants:
        return ArtworkMetadata()

    matches: list[tuple[int, int, dict[str, object]]] = []
    seen_ids: set[str] = set()
    for query in queries:
        payload = await asyncio.to_thread(fetch_anilist_search_with_requests, query, ARTWORK_SEARCH_LIMIT)
        media = payload.get("data", {}).get("Page", {}).get("media", [])
        if not isinstance(media, list):
            continue
        for item in media:
            if not isinstance(item, dict):
                continue
            match_rank = artwork_match_rank(query_variants, anilist_title_variants(item))
            if not match_rank:
                continue
            item_id = str(item.get("id") or "").strip()
            if not item_id or item_id in seen_ids:
                continue
            seen_ids.add(item_id)
            matches.append((match_rank, anilist_format_rank(item.get("format")), item))

    if not matches:
        return ArtworkMetadata()

    matches.sort(key=lambda item: (-item[0], item[1], str(item[2].get("id") or "")))
    best = matches[0][2]
    cover_url = anilist_cover_url(best)
    hero_url = preferred_artwork_url(str(best.get("bannerImage") or "").strip(), cover_url)
    return ArtworkMetadata(
        cover_image_url=cover_url,
        hero_image_url=hero_url,
        poster_choices=dedupe_urls([cover_url]),
    )


async def search_kitsu_artwork(title: str, source_url: str) -> ArtworkMetadata:
    queries = artwork_query_variants(title, source_url)
    query_variants = set(queries)
    if not query_variants:
        return ArtworkMetadata()

    matches: list[tuple[int, int, dict[str, object]]] = []
    seen_ids: set[str] = set()
    for query in queries:
        payload = await asyncio.to_thread(fetch_kitsu_search_with_requests, query, ARTWORK_SEARCH_LIMIT)
        results = payload.get("data", [])
        if not isinstance(results, list):
            continue
        for item in results:
            if not isinstance(item, dict):
                continue
            attributes = item.get("attributes")
            if not isinstance(attributes, dict):
                continue
            match_rank = artwork_match_rank(query_variants, kitsu_title_variants(attributes))
            if not match_rank:
                continue
            item_id = str(item.get("id") or "").strip()
            if not item_id or item_id in seen_ids:
                continue
            seen_ids.add(item_id)
            matches.append((match_rank, kitsu_subtype_rank(attributes.get("subtype")), attributes))

    if not matches:
        return ArtworkMetadata()

    matches.sort(key=lambda item: (-item[0], item[1], str(item[2].get("canonicalTitle") or "")))
    best = matches[0][2]
    poster_url = kitsu_image_url(best.get("posterImage"))
    hero_url = preferred_artwork_url(kitsu_image_url(best.get("coverImage")), poster_url)
    return ArtworkMetadata(
        cover_image_url=poster_url,
        hero_image_url=hero_url,
        poster_choices=dedupe_urls([poster_url, hero_url]),
    )


def get_jikan_request_lock() -> asyncio.Lock:
    global JIKAN_REQUEST_LOCK
    if JIKAN_REQUEST_LOCK is None:
        JIKAN_REQUEST_LOCK = asyncio.Lock()
    return JIKAN_REQUEST_LOCK


async def fetch_jikan_json(path: str, params: dict[str, object] | None = None) -> dict[str, object]:
    global JIKAN_LAST_REQUEST_AT

    for attempt in range(3):
        async with get_jikan_request_lock():
            wait_seconds = JIKAN_REQUEST_GAP_SECONDS - (monotonic() - JIKAN_LAST_REQUEST_AT)
            if wait_seconds > 0:
                await asyncio.sleep(wait_seconds)
            JIKAN_LAST_REQUEST_AT = monotonic()
        try:
            return await asyncio.to_thread(fetch_jikan_json_with_requests, path, params)
        except Exception as exc:
            status_code = getattr(getattr(exc, "response", None), "status_code", None)
            if status_code == 429 and attempt < 2:
                await asyncio.sleep((attempt + 1) * 1.5)
                continue
            if status_code == 404:
                return {}
            raise
    return {}


async def search_jikan_artwork(title: str, source_url: str, limit: int = 8) -> ArtworkMetadata:
    queries = artwork_query_variants(title, source_url)
    query_variants = set(queries)
    if not query_variants:
        return ArtworkMetadata()

    matches: list[tuple[int, int, dict[str, object]]] = []
    seen_ids: set[str] = set()
    for query in queries:
        payload = await fetch_jikan_json(
            "/manga",
            {
                "q": query,
                "limit": ARTWORK_SEARCH_LIMIT,
                "sfw": "true",
            },
        )
        results = payload.get("data", [])
        if not isinstance(results, list):
            continue
        for item in results:
            if not isinstance(item, dict):
                continue
            match_rank = artwork_match_rank(query_variants, jikan_title_variants(item))
            if not match_rank:
                continue
            item_id = str(item.get("mal_id") or "").strip()
            if not item_id or item_id in seen_ids:
                continue
            seen_ids.add(item_id)
            matches.append((match_rank, jikan_type_rank(item.get("type")), item))

    if not matches:
        return ArtworkMetadata()

    matches.sort(key=lambda item: (-item[0], item[1], str(item[2].get("mal_id") or "")))
    best = matches[0][2]
    primary_url = jikan_primary_image_url(best)
    picture_urls: list[str] = []
    mal_id = str(best.get("mal_id") or "").strip()
    if mal_id:
        try:
            pictures_payload = await fetch_jikan_json(f"/manga/{mal_id}/pictures")
            picture_urls = jikan_picture_urls(pictures_payload, max(limit, 1))
        except Exception:
            picture_urls = []

    poster_choices = dedupe_urls([primary_url, *picture_urls])[: max(limit, 1)]
    cover_url = primary_url or (poster_choices[0] if poster_choices else "")
    return ArtworkMetadata(
        cover_image_url=cover_url,
        hero_image_url=cover_url,
        poster_choices=poster_choices,
    )


async def search_mangadex_cover_art(title: str, source_url: str, limit: int = 8) -> list[str]:
    queries = artwork_query_variants(title, source_url)
    query_variants = set(queries)
    if not query_variants:
        return []

    matched_manga_ids: list[tuple[int, str]] = []
    seen_manga_ids: set[str] = set()
    for query in queries:
        payload = await asyncio.to_thread(
            fetch_mangadex_search_with_requests,
            query,
            limit,
        )
        for item in payload.get("data", []):
            if not isinstance(item, dict):
                continue
            attributes = item.get("attributes")
            if not isinstance(attributes, dict):
                continue
            candidate_titles = mangadex_title_variants(attributes)
            match_rank = artwork_match_rank(query_variants, candidate_titles)
            if not match_rank:
                continue
            manga_id = str(item.get("id") or "").strip()
            if not manga_id or manga_id in seen_manga_ids:
                continue
            seen_manga_ids.add(manga_id)
            matched_manga_ids.append((match_rank, manga_id))

    if not matched_manga_ids:
        return []

    matched_manga_ids.sort(key=lambda item: (-item[0], item[1]))
    curated_urls: list[str] = []
    cover_fetch_limit = max(limit * 8, MANGADEX_MAX_COVER_FETCH)
    for index, (_, manga_id) in enumerate(matched_manga_ids[:2]):
        covers_payload = await asyncio.to_thread(
            fetch_mangadex_covers_with_requests,
            manga_id,
            cover_fetch_limit,
        )
        per_series_limit = max(2, limit if index == 0 else limit // 2)
        curated_urls.extend(mangadex_cover_urls(manga_id, covers_payload, per_series_limit))
        if len(dedupe_urls(curated_urls)) >= limit:
            break
    return dedupe_urls(curated_urls)[:limit]


async def resolve_series_artwork(
    title: str,
    source_url: str,
    *,
    more_choices: bool = False,
) -> dict[str, object]:
    """Find a cover. `more_choices` also asks the slower Jikan service for other posters."""
    global JIKAN_UNAVAILABLE_UNTIL

    cached = get_cached_artwork(title, source_url)
    if cached is not None and (cached["lookup_complete"] or not more_choices):
        return cached

    source_choices: list[str] = []
    try:
        source_choices = await extract_series_page_artwork(source_url)
    except Exception:
        source_choices = []

    source_cover = source_choices[0] if source_choices else ""

    anilist_result: ArtworkMetadata
    kitsu_result: ArtworkMetadata
    jikan_result = ArtworkMetadata()

    metadata_results = await asyncio.gather(
        search_anilist_artwork(title, source_url),
        search_kitsu_artwork(title, source_url),
        return_exceptions=True,
    )
    anilist_result = metadata_results[0] if isinstance(metadata_results[0], ArtworkMetadata) else ArtworkMetadata()
    kitsu_result = metadata_results[1] if isinstance(metadata_results[1], ArtworkMetadata) else ArtworkMetadata()

    poster_choices = merge_artwork_choices(
        [source_cover],
        anilist_result.poster_choices,
        kitsu_result.poster_choices,
    )

    has_enough = len(poster_choices) >= (ARTWORK_MIN_POSTER_CHOICES if more_choices else 1)
    lookup_complete = len(poster_choices) >= ARTWORK_MIN_POSTER_CHOICES
    if not has_enough and monotonic() >= JIKAN_UNAVAILABLE_UNTIL:
        try:
            jikan_result = await search_jikan_artwork(
                title,
                source_url,
                limit=max(ARTWORK_MIN_POSTER_CHOICES, 8),
            )
            lookup_complete = True
        except Exception:
            jikan_result = ArtworkMetadata()
            JIKAN_UNAVAILABLE_UNTIL = monotonic() + JIKAN_RETRY_AFTER_SECONDS
        poster_choices = merge_artwork_choices(
            [source_cover],
            anilist_result.poster_choices,
            kitsu_result.poster_choices,
            jikan_result.poster_choices,
        )

    cover_image_url = preferred_artwork_url(
        source_cover,
        anilist_result.cover_image_url,
        kitsu_result.cover_image_url,
        jikan_result.cover_image_url,
    )
    hero_image_url = preferred_artwork_url(
        anilist_result.hero_image_url,
        kitsu_result.hero_image_url,
        cover_image_url,
        jikan_result.hero_image_url,
    )

    return set_cached_artwork(title, source_url, {
        "cover_image_url": cover_image_url,
        "hero_image_url": hero_image_url or cover_image_url,
        "poster_choices": poster_choices,
        "lookup_complete": lookup_complete,
    })


def searchable_sites() -> list[tuple[dict[str, object], dict[str, object]]]:
    """Every site that can be searched by title, with its group."""
    return [
        (group, site)
        for group in SUPPORTED_SOURCE_GROUPS
        if str(group["provider"]) in SEARCHABLE_PROVIDERS
        for site in group["sites"]
    ]


def url_site(url: object) -> str:
    return (urlparse(str(url)).hostname or "").removeprefix("www.")


async def search_supported_series(query: str, limit: int = 12) -> list[dict[str, object]]:
    cleaned = " ".join(str(query or "").strip().split())
    if len(cleaned) < 2:
        return []

    semaphore = asyncio.Semaphore(6)

    async def run_site_search(group: dict[str, object], site: dict[str, object]) -> list[SourceSearchCandidate]:
        async with semaphore:
            try:
                return await search_supported_site(
                    cleaned,
                    provider=str(group["provider"]),
                    family=str(group["family"]),
                    site=site,
                )
            except Exception:
                return []

    all_sites = searchable_sites()
    primary_sites = [
        (group, site)
        for group, site in all_sites
        if str(site["domain"]) in PRIMARY_SOURCE_SEARCH_DOMAINS
    ]
    fallback_sites = [
        (group, site)
        for group, site in all_sites
        if str(site["domain"]) not in PRIMARY_SOURCE_SEARCH_DOMAINS and not site.get("nsfw")
    ]
    # Adult sites are full of works named after other series, so they only answer when nothing else does.
    nsfw_sites = [(group, site) for group, site in all_sites if site.get("nsfw")]

    primary_tasks = [run_site_search(group, site) for group, site in primary_sites]
    results = await asyncio.gather(*primary_tasks) if primary_tasks else []
    if not any(results):
        fallback_tasks = [run_site_search(group, site) for group, site in fallback_sites]
        results.extend(await asyncio.gather(*fallback_tasks) if fallback_tasks else [])
    if not any(results):
        results.extend(await asyncio.gather(*(run_site_search(group, site) for group, site in nsfw_sites)))

    deduped: dict[str, SourceSearchCandidate] = {}
    for batch in results:
        for candidate in batch:
            existing = deduped.get(candidate.url)
            if existing is None or candidate.score > existing.score:
                deduped[candidate.url] = candidate

    ranked = sorted(
        deduped.values(),
        key=lambda item: (-item.score, item.title.lower(), item.site_name.lower(), item.url),
    )
    return [
        {
            "title": item.title,
            "url": item.url,
            "site_name": item.site_name,
            "site_domain": item.site_domain,
            "provider": item.provider,
            "family": item.family,
        }
        for item in ranked[: max(1, limit)]
    ]


async def search_primary_supported_series(query: str, limit: int = 5) -> list[dict[str, object]]:
    """Search only the two preferred source domains for fast source matching."""
    cleaned = " ".join(str(query or "").strip().split())
    if len(cleaned) < 2:
        return []
    searchable_sites = [
        (group, site)
        for group in SUPPORTED_SOURCE_GROUPS
        if str(group["provider"]) in SEARCHABLE_PROVIDERS
        for site in group["sites"]
        if str(site["domain"]) in PRIMARY_SOURCE_SEARCH_DOMAINS
    ]

    async def run_site_search(group: dict[str, object], site: dict[str, object]) -> list[SourceSearchCandidate]:
        try:
            return await search_supported_site(
                cleaned,
                provider=str(group["provider"]),
                family=str(group["family"]),
                site=site,
            )
        except Exception:
            return []

    batches = await asyncio.gather(*(run_site_search(group, site) for group, site in searchable_sites))
    deduped: dict[str, SourceSearchCandidate] = {}
    for batch in batches:
        for candidate in batch:
            previous = deduped.get(candidate.url)
            if previous is None or candidate.score > previous.score:
                deduped[candidate.url] = candidate
    ranked = sorted(
        deduped.values(),
        key=lambda item: (-item.score, item.title.casefold(), item.site_name.casefold(), item.url),
    )
    return [
        {
            "title": item.title,
            "url": item.url,
            "site_name": item.site_name,
            "site_domain": item.site_domain,
            "provider": item.provider,
            "family": item.family,
        }
        for item in ranked[: max(1, min(int(limit), 10))]
    ]


async def search_supported_site(
    query: str,
    *,
    provider: str,
    family: str,
    site: dict[str, object],
) -> list[SourceSearchCandidate]:
    base_url = site_home_url(site)
    if provider == "wordpress_manga":
        search_url = f"{base_url}?s={quote_plus(query)}&post_type=wp-manga"
        html = await fetch_html(search_url)
        return parse_wordpress_search_candidates(html, search_url, site, query, provider, family)
    if provider == "webtoon_portal":
        search_url = f"{base_url}?s={quote_plus(query)}"
        html = await fetch_html(search_url)
        return parse_webtoon_portal_search_candidates(html, search_url, site, query, provider, family)
    if provider == "kuramanga":
        search_url = f"{base_url}?s={quote_plus(query)}"
        html = await fetch_html(search_url)
        return parse_kuramanga_search_candidates(html, search_url, site, query, provider, family)
    if provider == "weebcentral":
        search_url = f"{base_url}search/simple?location=main"
        html = await post_html(search_url, {"text": query})
        return parse_weebcentral_search_candidates(html, search_url, site, query, provider, family)
    if provider == "fox":
        search_url = f"{base_url}search?title={quote_plus(query)}"
        html = await fetch_html(search_url)
        return parse_fox_search_candidates(html, search_url, site, query, provider, family)
    if provider == "omega_scans":
        payload = await fetch_json(
            f"{OMEGA_API_BASE}/query?query_string={quote_plus(query)}"
            "&series_type=Comic&page=1&perPage=10&adult=true"
        )
        return parse_omega_search_candidates(payload, site, query, provider, family)
    if provider == "hentaihere":
        search_url = f"{base_url}search?q={quote_plus(query)}"
        html = await fetch_html(search_url)
        return parse_hentaihere_search_candidates(html, search_url, site, query, provider, family)
    if provider == "nhentai":
        wanted = quote_plus(f"{query} -lolicon -shotacon")
        payload = await fetch_json(f"{NHENTAI_API_BASE}/search?query={wanted}&page=1")
        return parse_nhentai_search_candidates(payload, site, query, provider, family)
    return []


async def discover_chapters(
    source_url: str,
    *,
    request_delay: float = 0.0,
    preferred_translator: str | None = None,
) -> tuple[str, list[dict[str, object]]]:
    resolved_url, chapters = await _discover_provider_chapters(
        source_url,
        request_delay=request_delay,
        preferred_translator=preferred_translator,
    )
    return resolved_url, separate_restarted_seasons(chapters)


async def _discover_provider_chapters(
    source_url: str,
    *,
    request_delay: float = 0.0,
    preferred_translator: str | None = None,
) -> tuple[str, list[dict[str, object]]]:
    provider = detect_provider(source_url)
    if provider == "tcb":
        return await discover_tcb_chapters(source_url, request_delay=request_delay)
    if provider == "wordpress_manga":
        return await discover_wordpress_chapters(source_url, request_delay=request_delay)
    if provider == "today_book":
        return await discover_today_book_chapters(source_url, request_delay=request_delay)
    if provider == "serialized_comic":
        return await discover_serialized_comic_chapters(source_url, request_delay=request_delay)
    if provider == "next_series":
        return await discover_next_series_chapters(source_url, request_delay=request_delay)
    if provider == "webtoon_portal":
        return await discover_webtoon_portal_chapters(source_url, request_delay=request_delay)
    if provider == "kuramanga":
        return await discover_kuramanga_chapters(source_url, request_delay=request_delay)
    if provider == "weebcentral":
        return await discover_weebcentral_chapters(source_url, request_delay=request_delay)
    if provider == "atsumaru":
        return await discover_atsumaru_chapters(
            source_url,
            preferred_translator=preferred_translator,
            request_delay=request_delay,
        )
    if provider == "fox":
        return await discover_fox_chapters(source_url)
    if provider == "omega_scans":
        return await discover_omega_chapters(source_url, request_delay=request_delay)
    if provider == "hentaihere":
        return await discover_hentaihere_chapters(source_url)
    if provider == "nhentai":
        return await discover_nhentai_chapters(source_url)
    raise ValueError("This site is not in the current supported source list.")


async def discover_page_images(
    chapter_url: str,
    *,
    request_delay: float = 0.0,
) -> list[dict[str, object]]:
    if detect_provider(chapter_url) == "atsumaru":
        return await discover_atsumaru_page_images(chapter_url, request_delay=request_delay)
    if detect_provider(chapter_url) == "fox":
        return await discover_fox_page_images(chapter_url)
    if detect_provider(chapter_url) == "omega_scans":
        return await discover_omega_page_images(chapter_url)
    if detect_provider(chapter_url) == "nhentai":
        return await discover_nhentai_page_images(chapter_url)
    html = await fetch_html(chapter_url)
    if detect_provider(chapter_url) == "weebcentral":
        images_url = derive_weebcentral_images_url(chapter_url)
        if not images_url:
            return []
        if request_delay > 0:
            await asyncio.sleep(request_delay)
        html = await fetch_html(images_url)
    return parse_page_images(html, chapter_url)


def parse_page_images(html: str, base_url: str) -> list[dict[str, object]]:
    provider = detect_provider(base_url)
    if provider == "tcb":
        return parse_tcb_page_images(html, base_url)
    if provider == "wordpress_manga":
        return parse_wordpress_page_images(html, base_url)
    if provider == "today_book":
        return parse_today_book_page_images(html, base_url)
    if provider == "serialized_comic":
        return parse_serialized_comic_page_images(html, base_url)
    if provider == "next_series":
        return parse_next_series_page_images(html, base_url)
    if provider == "webtoon_portal":
        return parse_webtoon_portal_page_images(html, base_url)
    if provider == "kuramanga":
        return parse_kuramanga_page_images(html, base_url)
    if provider == "weebcentral":
        return parse_weebcentral_page_images(html, base_url)
    if provider == "hentaihere":
        return parse_hentaihere_page_images(html, base_url)
    raise ValueError("This chapter source is not supported.")


def atsumaru_manga_id(source_url: str) -> str:
    parts = [part for part in urlparse(source_url).path.split("/") if part]
    if not parts or parts[0].lower() not in {"manga", "read"} or len(parts) < 2:
        raise ValueError("Use an Atsumaru manga URL such as https://atsu.moe/manga/4xYnd.")
    if parts[0].lower() == "read" and len(parts) < 3:
        raise ValueError("Use a complete Atsumaru reader URL to resolve a chapter link.")
    return parts[1]


async def atsumaru_source_data(source_url: str) -> tuple[str, dict[str, object], dict[str, object]]:
    manga_id = atsumaru_manga_id(source_url)
    encoded_id = quote(manga_id, safe="")
    page_payload, info_payload = await asyncio.gather(
        fetch_json(f"{ATSUMARU_BASE}/api/manga/page?id={encoded_id}"),
        fetch_json(f"{ATSUMARU_BASE}/api/manga/info?mangaId={encoded_id}"),
    )
    manga = page_payload.get("mangaPage")
    info = info_payload
    if not isinstance(manga, dict) or not isinstance(info.get("chapters"), list):
        raise ValueError("Atsumaru did not return a manga page or chapter list.")
    return manga_id, manga, info


async def atsumaru_posters(source_url: str) -> list[str]:
    """Read the poster from the site's data. The page's share image is a wide card with text on it."""
    encoded_id = quote(atsumaru_manga_id(source_url), safe="")
    payload = await fetch_json(f"{ATSUMARU_BASE}/api/manga/page?id={encoded_id}")
    manga = payload.get("mangaPage")
    poster = manga.get("poster") if isinstance(manga, dict) else None
    if not isinstance(poster, dict):
        return []
    # The original can be several megabytes, so the site's own poster-shaped copy comes first.
    path = preferred_artwork_url(poster.get("largeImage"), poster.get("image"))
    return [urljoin(f"{ATSUMARU_CDN_BASE}/static/", path)] if path else []


async def atsumaru_source_options(source_url: str) -> list[dict[str, str]]:
    _, manga, _ = await atsumaru_source_data(source_url)
    scanlators = manga.get("scanlators")
    if not isinstance(scanlators, list):
        return []
    return [
        {"id": str(item.get("id") or ""), "name": str(item.get("name") or "").strip()}
        for item in scanlators
        if isinstance(item, dict) and item.get("id") and str(item.get("name") or "").strip()
    ]


async def discover_atsumaru_chapters(
    source_url: str,
    *,
    preferred_translator: str | None = None,
    request_delay: float = 0.0,
) -> tuple[str, list[dict[str, object]]]:
    manga_id, manga, info = await atsumaru_source_data(source_url)
    if request_delay > 0:
        await asyncio.sleep(request_delay)

    scanlators = manga.get("scanlators")
    scanlator_rows = scanlators if isinstance(scanlators, list) else []
    scanlator_by_name = {
        str(item.get("name") or "").strip().casefold(): str(item.get("id") or "").strip()
        for item in scanlator_rows
        if isinstance(item, dict) and item.get("id") and item.get("name")
    }
    source_preference = manga.get("sourcePreference")
    default_scanlator_id = (
        str(source_preference.get("scanlationMangaId") or "").strip()
        if isinstance(source_preference, dict)
        else ""
    )
    if not default_scanlator_id and scanlator_rows and isinstance(scanlator_rows[0], dict):
        default_scanlator_id = str(scanlator_rows[0].get("id") or "").strip()

    requested_name = str(preferred_translator or "").strip()
    requested_id = scanlator_by_name.get(requested_name.casefold(), "")
    rows = info.get("chapters", [])
    source_chapter_count = manga.get("totalChapterCount")
    source_chapter_count = (
        source_chapter_count if isinstance(source_chapter_count, int) and source_chapter_count > 0 else None
    )
    numbered_rows: list[dict[str, object]] = []
    for row in rows:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        chapter_title = str(row.get("title") or "").strip()
        chapter_key, sort_key = parse_chapter_key(chapter_title, str(row.get("id")))
        numbered_rows.append(
            {**row, "title": chapter_title, "chapter_key": chapter_key, "sort_key": sort_key}
        )

    numbered_rows = keep_one_numbering(numbered_rows, (requested_id, default_scanlator_id))
    by_chapter: dict[str, list[dict[str, object]]] = {}
    # Groups label seasons differently, so only a restart within one group counts.
    for row in separate_restarted_seasons(numbered_rows, group_by="scanId"):
        chapter_key, sort_key = str(row.pop("chapter_key")), row.pop("sort_key")
        by_chapter.setdefault(chapter_key, []).append({**row, "_chapter_key": chapter_key, "_sort_key": sort_key})

    chapters: list[dict[str, object]] = []
    for chapter_key, versions in by_chapter.items():
        selected = next(
            (row for row in versions if requested_id and str(row.get("scanId") or "") == requested_id),
            None,
        )
        if selected is None:
            selected = next(
                (row for row in versions if default_scanlator_id and str(row.get("scanId") or "") == default_scanlator_id),
                versions[0],
            )
        chosen_scanlator_id = str(selected.get("scanId") or "")
        chosen_scanlator = next(
            (
                str(item.get("name") or "").strip()
                for item in scanlator_rows
                if isinstance(item, dict) and str(item.get("id") or "") == chosen_scanlator_id
            ),
            "",
        )
        title = str(selected.get("title") or f"Chapter {chapter_key}").strip()
        chapters.append(
            {
                "url": f"{ATSUMARU_BASE}/read/{quote(manga_id, safe='')}/{quote(str(selected['id']), safe='')}",
                "title": title,
                "chapter_key": chapter_key,
                "sort_key": float(selected.get("_sort_key") or 0),
                "translator": chosen_scanlator,
                "preferred_translator": requested_name or "auto",
                "page_count": selected.get("pageCount") if isinstance(selected.get("pageCount"), int) else 0,
                "source_chapter_count": source_chapter_count,
            }
        )

    chapters.sort(key=lambda item: (float(item.get("sort_key") or 0), str(item.get("url") or "")))
    if not chapters:
        raise ValueError("No chapters were found in this Atsumaru series.")
    return f"{ATSUMARU_BASE}/manga/{quote(manga_id, safe='')}", chapters


async def discover_atsumaru_page_images(
    chapter_url: str,
    *,
    request_delay: float = 0.0,
) -> list[dict[str, object]]:
    parts = [part for part in urlparse(chapter_url).path.split("/") if part]
    if len(parts) < 3 or parts[0].lower() != "read":
        raise ValueError("Use an Atsumaru reader URL for a chapter source.")
    manga_id, chapter_id = quote(parts[1], safe=""), quote(parts[2], safe="")
    if request_delay > 0:
        await asyncio.sleep(request_delay)
    payload = await fetch_json(
        f"{ATSUMARU_BASE}/api/read/chapter?mangaId={manga_id}&chapterId={chapter_id}"
    )
    read_chapter = payload.get("readChapter")
    pages = read_chapter.get("pages") if isinstance(read_chapter, dict) else None
    if not isinstance(pages, list):
        raise ValueError("Atsumaru did not return chapter pages.")
    images: list[dict[str, object]] = []
    for page in pages:
        if not isinstance(page, dict) or not page.get("image"):
            continue
        images.append(
            {
                "url": urljoin(ATSUMARU_CDN_BASE + "/", str(page["image"]).lstrip("/")),
                "index": page.get("number") if isinstance(page.get("number"), int) else len(images),
                "filename": f"{len(images) + 1:03}.avif",
            }
        )
    return sorted(images, key=lambda item: int(item.get("index") or 0))


def path_parts(url: str) -> list[str]:
    return [part for part in urlparse(url).path.split("/") if part]


def fox_address(url: str) -> tuple[str, str, list[str]]:
    """Split a MangaHere or FanFox link into its phone site, series and chapter folders.

    The phone sites are read because the desktop readers hide their pages in packed scripts.
    """
    host = urlparse(url).netloc
    origin = next((origin for domain, origin in FOX_READER_ORIGINS.items() if host_matches(host, domain)), "")
    parts = path_parts(url)
    if not origin or len(parts) < 2 or parts[0].lower() not in {"manga", "roll_manga"}:
        raise ValueError("Use a series link such as https://m.mangahere.cc/manga/series_name/.")
    chapter = [part.lower() for part in parts[2:] if not part.lower().endswith(".html")]
    return origin, parts[1], chapter


async def discover_fox_chapters(source_url: str) -> tuple[str, list[dict[str, object]]]:
    origin, slug, _ = fox_address(source_url)
    series_url = f"{origin}/manga/{slug}/"
    chapters = parse_fox_chapter_links(await fetch_html(series_url), series_url)
    if not chapters:
        raise ValueError("No chapter links were found on that page.")
    return normalize_url(series_url), chapters


def parse_fox_chapter_links(html: str, base_url: str) -> list[dict[str, object]]:
    slug = fox_address(base_url)[1].lower()
    found: dict[str, ChapterLink] = {}
    for anchor in BeautifulSoup(html, "lxml").select(".manga-chapters a[href], .chlist a[href]"):
        url = normalize_url(urljoin(base_url, str(anchor["href"]).strip()))
        parts = path_parts(url)
        if len(parts) < 3 or parts[1].lower() != slug:
            continue
        # The link names the chapter exactly, such as /v12/c088/. Its text is only a short label.
        number = next((match for part in parts[2:] if (match := FOX_CHAPTER_PART.fullmatch(part))), None)
        if number is None:
            continue
        chapter_key, sort_key = numbered_key(number.group(1))
        found[url] = ChapterLink(url, f"Chapter {chapter_key}", chapter_key, sort_key)
    return [link.__dict__ for link in sorted(found.values(), key=lambda item: (item.sort_key, item.url))]


async def discover_fox_page_images(chapter_url: str) -> list[dict[str, object]]:
    origin, slug, chapter = fox_address(chapter_url)
    if not chapter:
        raise ValueError("That link is a series, not a chapter.")
    # This view lists every page at once. FanFox needs the page name at the end, MangaHere does not.
    ending = "1.html" if "fanfox" in origin else ""
    reader_url = f"{origin}/roll_manga/{slug}/{'/'.join(chapter)}/{ending}"
    return parse_fox_page_images(await fetch_html(reader_url), reader_url)


def parse_fox_page_images(html: str, base_url: str) -> list[dict[str, object]]:
    nodes = BeautifulSoup(html, "lxml").select("img[data-original]")
    return numbered_pages(
        [
            url
            for node in nodes
            if "/store/manga/" in (url := urljoin(base_url, str(node["data-original"]).strip()))
        ]
    )


def numbered_pages(urls: list[str]) -> list[dict[str, object]]:
    """Pages in the order the site lists them."""
    return [
        PageImage(url, number, extension_from_url(url)).__dict__
        for number, url in enumerate(dict.fromkeys(urls), start=1)
    ]


def parse_fox_search_candidates(
    html: str, base_url: str, site: dict[str, object], query: str, provider: str, family: str
) -> list[SourceSearchCandidate]:
    found: dict[str, SourceSearchCandidate] = {}
    for anchor in BeautifulSoup(html, "lxml").select("a[href][title]"):
        url = urljoin(base_url, str(anchor["href"]).strip())
        try:
            origin, slug, chapter = fox_address(url)
        except ValueError:
            continue
        title = " ".join(str(anchor["title"]).split())
        if chapter or not title:
            continue
        url = f"{origin}/manga/{slug}/"
        score = search_candidate_score(query, title, url)
        if score >= 24:
            found[url] = build_source_search_candidate(site, title, url, score, provider, family)
    return list(found.values())


def omega_series_slug(url: str) -> str:
    parts = path_parts(url)
    if len(parts) < 2 or parts[0].lower() != "series":
        raise ValueError("Use an Omega Scans series link such as https://omegascans.org/series/series-name.")
    return parts[1]


async def omega_series(url: str) -> dict[str, object]:
    series = await fetch_json(f"{OMEGA_API_BASE}/series/{quote(omega_series_slug(url), safe='')}")
    tags = series.get("tags")
    if names_minors([tag.get("name") for tag in tags if isinstance(tag, dict)] if isinstance(tags, list) else []):
        raise ValueError(MINORS_REFUSED)
    return series


def parse_omega_search_candidates(
    payload: dict[str, object], site: dict[str, object], query: str, provider: str, family: str
) -> list[SourceSearchCandidate]:
    found: list[SourceSearchCandidate] = []
    rows = payload.get("data")
    for row in rows if isinstance(rows, list) else []:
        title = " ".join(str(row.get("title") or "").split())
        if not title or not row.get("series_slug"):
            continue
        url = f"{OMEGA_BASE}/series/{row['series_slug']}"
        score = search_candidate_score(query, title, url)
        if score >= 24:
            found.append(build_source_search_candidate(site, title, url, score, provider, family))
    return found


async def discover_omega_chapters(
    source_url: str, *, request_delay: float = 0.0
) -> tuple[str, list[dict[str, object]]]:
    slug = omega_series_slug(source_url)
    series = await omega_series(source_url)
    if not series.get("id"):
        raise ValueError("Omega Scans did not return that series.")
    rows: list[dict[str, object]] = []
    page, last_page = 1, 1
    while page <= last_page:
        if page > 1:
            await asyncio.sleep(request_delay)
        payload = await fetch_json(
            f"{OMEGA_API_BASE}/chapter/query?page={page}&perPage=30&series_id={quote(str(series['id']), safe='')}"
        )
        data, meta = payload.get("data"), payload.get("meta")
        # A list cut short would look like chapters that the site took down.
        if not isinstance(data, list) or not isinstance(meta, dict):
            raise ValueError("Omega Scans did not return its whole chapter list.")
        rows.extend(row for row in data if isinstance(row, dict))
        last_page = int(meta.get("last_page") or 1)
        page += 1
    series_url = f"{OMEGA_BASE}/series/{slug}"
    chapters = omega_chapter_links(rows, series_url)
    if not chapters:
        raise ValueError("Omega Scans lists no free chapters for that series.")
    return series_url, chapters


def omega_chapter_links(rows: list[dict[str, object]], series_url: str) -> list[dict[str, object]]:
    found: dict[str, ChapterLink] = {}
    for row in rows:
        slug = str(row.get("chapter_slug") or "").strip()
        if not slug or omega_chapter_is_paid(row):
            continue
        url = f"{series_url}/{slug}"
        title = " ".join(str(row.get("chapter_name") or "").split()) or title_from_url(url)
        chapter_key, sort_key = parse_chapter_key(title, url)
        found[url] = ChapterLink(url, title, chapter_key, sort_key)
    return [link.__dict__ for link in sorted(found.values(), key=lambda item: (item.sort_key, item.url))]


def omega_chapter_is_paid(row: dict[str, object]) -> bool:
    """New chapters cost coins until a set time. They are listed once they are free."""
    if not float(row.get("price") or 0):
        return False
    try:
        free_at = datetime.fromisoformat(str(row.get("free_at") or "").replace("Z", "+00:00"))
    except ValueError:
        return True
    if free_at.tzinfo is None:
        free_at = free_at.replace(tzinfo=timezone.utc)
    return free_at > datetime.now(timezone.utc)


async def discover_omega_page_images(chapter_url: str) -> list[dict[str, object]]:
    parts = path_parts(chapter_url)
    if len(parts) < 3 or parts[0].lower() != "series":
        raise ValueError("That link is a series, not a chapter.")
    return parse_omega_page_images(
        await fetch_json(f"{OMEGA_API_BASE}/chapter/{quote(parts[1], safe='')}/{quote(parts[2], safe='')}")
    )


def parse_omega_page_images(payload: dict[str, object]) -> list[dict[str, object]]:
    if payload.get("paywall"):
        raise ValueError("This chapter is not free on Omega Scans yet.")
    chapter = payload.get("chapter")
    data = chapter.get("chapter_data") if isinstance(chapter, dict) else None
    images = data.get("images") if isinstance(data, dict) else None
    return numbered_pages(
        [urljoin(f"{OMEGA_API_BASE}/", str(url)) for url in images if url] if isinstance(images, list) else []
    )


def names_minors(labels: list[object]) -> bool:
    """Whether a work's own labels say that it sexualizes children. Those are never listed or saved."""
    return any(MINOR_LABELS.search(str(label or "")) for label in labels)


MINORS_REFUSED = "Sakurarr does not download works that sexualize minors."


async def hentaihere_book(url: str) -> tuple[str, str]:
    """The address and HTML of a book, also when the link is to one of its reader pages."""
    parts = path_parts(url)
    if len(parts) >= 2 and parts[0].lower() == "reader":
        book_id = parts[1].split("-")[0]
        reader = BeautifulSoup(await fetch_html(url), "lxml")
        links = [normalize_url(urljoin(url, str(anchor["href"]))) for anchor in reader.select("a[href]")]
        book_url = next((link for link in links if hentaihere_book_id(link) == book_id), "")
    else:
        book_url = "https://hentaihere.com/" + "/".join(parts[:2]) if hentaihere_book_id(url) else ""
    if not book_url:
        raise ValueError("Use a HentaiHere book link such as https://hentaihere.com/doujinshi/123-book-name.")
    html = await fetch_html(book_url)
    if names_minors(hentaihere_labels(html)):
        raise ValueError(MINORS_REFUSED)
    return book_url, html


def hentaihere_book_id(url: str) -> str:
    parts = path_parts(url)
    if len(parts) < 2 or parts[0].lower() not in {"doujinshi", "original"}:
        return ""
    match = re.match(r"\d+(?=-|$)", parts[1])
    return match.group(0) if match and host_matches(urlparse(url).netloc, "hentaihere.com") else ""


def hentaihere_labels(html: str) -> list[object]:
    soup = BeautifulSoup(html, "lxml")
    title = soup.select_one("#book-title")
    labels: list[object] = [title.get_text(" ", strip=True) if title else ""]
    # The menus link to every category, so only the book's own part of the page counts.
    for outside in soup.select("nav, header, footer, aside, [data-card]"):
        outside.decompose()
    for anchor in soup.select("a[href*='/category/'], a[href*='/tag/'], a[href*='/content/']"):
        labels.extend((anchor.get_text(" ", strip=True), anchor["href"]))
    labels.extend(node.get_text() for node in soup.select("script[type='application/ld+json']"))
    return labels


async def discover_hentaihere_chapters(source_url: str) -> tuple[str, list[dict[str, object]]]:
    book_url, html = await hentaihere_book(source_url)
    chapters = parse_hentaihere_chapter_links(html, book_url)
    if not chapters:
        raise ValueError("No chapter links were found on that page.")
    return book_url, chapters


def parse_hentaihere_chapter_links(html: str, base_url: str) -> list[dict[str, object]]:
    found: dict[str, ChapterLink] = {}
    for option in BeautifulSoup(html, "lxml").select("#preview-chapter option[data-read]"):
        url = normalize_url(urljoin(base_url, str(option["data-read"]).strip()))
        # The newest chapter's label ends in "(latest)", which stops being true at the next one.
        label = " ".join(option.get_text(" ", strip=True).split())
        title = re.sub(r"\s*\(latest\)$", "", label, flags=re.IGNORECASE) or "Chapter 1"
        chapter_key, sort_key = parse_chapter_key(title, title)
        found[url] = ChapterLink(url, title, chapter_key, sort_key)
    return [link.__dict__ for link in sorted(found.values(), key=lambda item: (item.sort_key, item.url))]


def parse_hentaihere_page_images(html: str, base_url: str) -> list[dict[str, object]]:
    node = BeautifulSoup(html, "lxml").select_one("script[data-reader-data]")
    try:
        payload = json.loads(node.get_text()) if node else {}
    except json.JSONDecodeError:
        payload = {}
    images = payload.get("images") if isinstance(payload, dict) else None
    return numbered_pages(
        [urljoin(base_url, str(url)) for url in images if url] if isinstance(images, list) else []
    )


def parse_hentaihere_search_candidates(
    html: str, base_url: str, site: dict[str, object], query: str, provider: str, family: str
) -> list[SourceSearchCandidate]:
    found: dict[str, SourceSearchCandidate] = {}
    for card in BeautifulSoup(html, "lxml").select("[data-card]"):
        heading = card.select_one("h3")
        links = [normalize_url(urljoin(base_url, str(anchor["href"]))) for anchor in card.select("a[href]")]
        url = next((link for link in links if hentaihere_book_id(link)), "")
        title = " ".join(heading.get_text(" ", strip=True).split()) if heading else ""
        if not url or not title or names_minors([title, *links]):
            continue
        score = search_candidate_score(query, title, url)
        if score >= 24:
            found[url] = build_source_search_candidate(site, title, url, score, provider, family)
    return list(found.values())


def nhentai_gallery_id(url: str) -> str:
    parts = path_parts(url)
    if len(parts) < 2 or parts[0].lower() != "g" or not parts[1].isdigit():
        raise ValueError("Use an nhentai gallery link such as https://nhentai.net/g/123456/.")
    return parts[1]


async def nhentai_gallery(url: str) -> dict[str, object]:
    gallery = await fetch_json(f"{NHENTAI_API_BASE}/galleries/{nhentai_gallery_id(url)}")
    tags = gallery.get("tags")
    if not isinstance(tags, list) or not isinstance(gallery.get("pages"), list):
        raise ValueError("nhentai did not return that gallery.")
    if names_minors([tag.get("name") for tag in tags if isinstance(tag, dict)] + [nhentai_title(gallery)]):
        raise ValueError(MINORS_REFUSED)
    return gallery


def nhentai_title(gallery: dict[str, object]) -> str:
    title = gallery.get("title")
    names = title if isinstance(title, dict) else {}
    return str(names.get("pretty") or names.get("english") or names.get("japanese") or "").strip()


async def discover_nhentai_chapters(source_url: str) -> tuple[str, list[dict[str, object]]]:
    await nhentai_gallery(source_url)
    url = f"https://nhentai.net/g/{nhentai_gallery_id(source_url)}"
    # A gallery is one complete work, so it becomes a series with a single chapter.
    return url, [ChapterLink(url, "Chapter 1", "1", 1.0).__dict__]


async def discover_nhentai_page_images(chapter_url: str) -> list[dict[str, object]]:
    gallery = await nhentai_gallery(chapter_url)
    return parse_nhentai_page_images(gallery, await nhentai_image_server())


async def nhentai_image_server() -> str:
    servers = (await fetch_json(f"{NHENTAI_API_BASE}/cdn")).get("image_servers")
    if not isinstance(servers, list) or not servers:
        raise ValueError("nhentai did not say where its images are.")
    return str(servers[0]).rstrip("/")


def parse_nhentai_page_images(gallery: dict[str, object], server: str) -> list[dict[str, object]]:
    pages = [page for page in gallery["pages"] if isinstance(page, dict) and page.get("path")]
    pages.sort(key=lambda page: int(page.get("number") or 0))
    return numbered_pages([f"{server}/{str(page['path']).lstrip('/')}" for page in pages])


def parse_nhentai_search_candidates(
    payload: dict[str, object], site: dict[str, object], query: str, provider: str, family: str
) -> list[SourceSearchCandidate]:
    found: list[SourceSearchCandidate] = []
    results = payload.get("result")
    for item in results if isinstance(results, list) else []:
        title = " ".join(str(item.get("english_title") or item.get("japanese_title") or "").split())
        if not item.get("id") or not title or names_minors([title]):
            continue
        url = f"https://nhentai.net/g/{item['id']}"
        score = search_candidate_score(query, title, url)
        if score >= 24:
            found.append(build_source_search_candidate(site, title, url, score, provider, family))
    return found


async def linked_series_title(url: str) -> str:
    """Ask a site for a series' title where the link itself does not spell it out."""
    provider = detect_provider(url)
    if provider == "fox":
        origin, slug, _ = fox_address(url)
        page = BeautifulSoup(await fetch_html(f"{origin}/manga/{slug}/"), "lxml")
        title = page.select_one(".manga-detail-top .title")
    elif provider == "hentaihere":
        title = BeautifulSoup((await hentaihere_book(url))[1], "lxml").select_one("#book-title")
    elif provider == "omega_scans":
        return str((await omega_series(url)).get("title") or "").strip()
    elif provider == "nhentai":
        return nhentai_title(await nhentai_gallery(url))
    else:
        return ""
    return " ".join(title.get_text(" ", strip=True).split()) if title else ""


async def catalog_covers(url: str) -> list[str]:
    """Covers from the sites that give them as data."""
    provider = detect_provider(url)
    cover = ""
    if provider == "omega_scans":
        cover = str((await omega_series(url)).get("thumbnail") or "")
        cover = urljoin(f"{OMEGA_API_BASE}/", cover) if cover else ""
    elif provider == "nhentai":
        details = (await nhentai_gallery(url)).get("cover")
        path = str(details.get("path") or "") if isinstance(details, dict) else ""
        cover = f"{NHENTAI_THUMBNAIL_BASE}/{path.lstrip('/')}" if path else ""
    elif provider == "hentaihere":
        book_url, html = await hentaihere_book(url)
        image = BeautifulSoup(html, "lxml").select_one("[data-book-cover] img")
        source = first_present(image.get("data-src"), image.get("src")) if image else None
        cover = urljoin(book_url, source) if source else ""
    # MangaHere and FanFox covers expire and are refused outside their own pages, so none are used.
    return [cover] if cover else []


async def discover_tcb_chapters(
    source_url: str,
    *,
    request_delay: float = 0.0,
) -> tuple[str, list[dict[str, object]]]:
    html = await fetch_html(source_url)
    page_url = source_url
    if is_tcb_chapter_url(source_url):
        all_chapters_url = find_tcb_all_chapters_url(html, source_url)
        if all_chapters_url:
            if request_delay > 0:
                await asyncio.sleep(request_delay)
            page_url = all_chapters_url
            html = await fetch_html(all_chapters_url)

    chapters = parse_tcb_chapter_links(html, page_url)
    if chapters:
        return page_url, chapters

    if is_tcb_chapter_url(source_url):
        title = parse_chapter_title(html, source_url)
        chapter_key, sort_key = parse_chapter_key(title, source_url)
        return source_url, [
            {
                "url": source_url,
                "title": title,
                "chapter_key": chapter_key,
                "sort_key": sort_key,
            }
        ]

    raise ValueError("No chapter links were found on that page.")


async def discover_wordpress_chapters(
    source_url: str,
    *,
    request_delay: float = 0.0,
) -> tuple[str, list[dict[str, object]]]:
    html = await fetch_html(source_url)
    page_url = source_url

    if is_wordpress_chapter_url(source_url):
        series_url = find_wordpress_series_url(html, source_url)
        if series_url and normalize_url(series_url) != normalize_url(source_url):
            if request_delay > 0:
                await asyncio.sleep(request_delay)
            page_url = series_url
            html = await fetch_html(series_url)

    chapters = parse_wordpress_chapter_links(html, page_url)
    if chapters:
        return page_url, chapters

    if is_wordpress_chapter_url(source_url):
        title = parse_chapter_title(html, source_url)
        chapter_key, sort_key = parse_chapter_key(title, source_url)
        return source_url, [
            {
                "url": source_url,
                "title": title,
                "chapter_key": chapter_key,
                "sort_key": sort_key,
            }
        ]

    raise ValueError("No chapter links were found on that page.")


async def discover_next_series_chapters(
    source_url: str,
    *,
    request_delay: float = 0.0,
) -> tuple[str, list[dict[str, object]]]:
    html = await fetch_html(source_url)
    page_url = source_url
    if is_next_series_chapter_url(source_url):
        series_url = derive_next_series_url(source_url)
        if series_url and normalize_url(series_url) != normalize_url(source_url):
            if request_delay > 0:
                await asyncio.sleep(request_delay)
            page_url = series_url
            html = await fetch_html(series_url)

    props = parse_next_data_page_props(html)
    series = props.get("series") if isinstance(props, dict) else None
    chapters = props.get("chapters") if isinstance(props, dict) else None
    if isinstance(series, dict) and isinstance(chapters, list):
        built = build_next_series_chapter_links(chapters, series, page_url)
        if built:
            return page_url, built

    if is_next_series_chapter_url(source_url):
        chapter_props = parse_next_data_page_props(html)
        chapter = chapter_props.get("chapter") if isinstance(chapter_props, dict) else None
        if isinstance(chapter, dict):
            series_title = str(chapter.get("title") or "Chapter").strip()
            chapter_number = normalize_decimal_label(str(chapter.get("chapter") or ""))
            chapter_title = build_series_chapter_title(
                series_title,
                chapter_number,
                str(chapter.get("chapter_title") or ""),
            )
            chapter_key, sort_key = parse_chapter_key(chapter_title, source_url)
            return source_url, [
                {
                    "url": source_url,
                    "title": chapter_title,
                    "chapter_key": chapter_key,
                    "sort_key": sort_key,
                }
            ]

    raise ValueError("No chapter links were found on that page.")


async def discover_today_book_chapters(
    source_url: str,
    *,
    request_delay: float = 0.0,
) -> tuple[str, list[dict[str, object]]]:
    html = await fetch_html(source_url)
    page_url = source_url

    series_url = derive_today_book_series_url(source_url)
    if series_url and normalize_url(series_url) != normalize_url(source_url):
        if request_delay > 0:
            await asyncio.sleep(request_delay)
        page_url = series_url
        html = await fetch_html(series_url)

    chapters = parse_today_book_chapter_links(html, page_url)
    if chapters:
        return page_url, chapters

    if is_today_book_chapter_url(source_url):
        title = parse_chapter_title(html, source_url)
        chapter_key, sort_key = parse_chapter_key(title, source_url)
        return source_url, [
            {
                "url": source_url,
                "title": title,
                "chapter_key": chapter_key,
                "sort_key": sort_key,
            }
        ]

    raise ValueError("No chapter links were found on that page.")


async def discover_serialized_comic_chapters(
    source_url: str,
    *,
    request_delay: float = 0.0,
) -> tuple[str, list[dict[str, object]]]:
    html = await fetch_html(source_url)
    page_url = source_url

    if is_serialized_comic_chapter_url(source_url):
        series_url = derive_serialized_comic_series_url(source_url)
        if series_url and normalize_url(series_url) != normalize_url(source_url):
            if request_delay > 0:
                await asyncio.sleep(request_delay)
            page_url = series_url
            html = await fetch_html(series_url)

    chapters = parse_serialized_comic_chapter_links(html, page_url)
    if chapters:
        return page_url, chapters

    if is_serialized_comic_chapter_url(source_url):
        title = parse_chapter_title(html, source_url)
        chapter_key, sort_key = parse_chapter_key(title, source_url)
        return source_url, [
            {
                "url": source_url,
                "title": title,
                "chapter_key": chapter_key,
                "sort_key": sort_key,
            }
        ]

    raise ValueError("No chapter links were found on that page.")


async def discover_webtoon_portal_chapters(
    source_url: str,
    *,
    request_delay: float = 0.0,
) -> tuple[str, list[dict[str, object]]]:
    html = await fetch_html(source_url)
    page_url = source_url

    if is_webtoon_portal_chapter_url(source_url):
        series_url = derive_webtoon_portal_series_url(source_url)
        if series_url and normalize_url(series_url) != normalize_url(source_url):
            if request_delay > 0:
                await asyncio.sleep(request_delay)
            page_url = series_url
            html = await fetch_html(series_url)

    chapters = parse_webtoon_portal_chapter_links(html, page_url)
    if chapters:
        return page_url, chapters

    if is_webtoon_portal_chapter_url(source_url):
        title = parse_chapter_title(html, source_url)
        chapter_key, sort_key = parse_chapter_key(title, source_url)
        return source_url, [
            {
                "url": source_url,
                "title": title,
                "chapter_key": chapter_key,
                "sort_key": sort_key,
            }
        ]

    raise ValueError("No chapter links were found on that page.")


async def discover_kuramanga_chapters(
    source_url: str,
    *,
    request_delay: float = 0.0,
) -> tuple[str, list[dict[str, object]]]:
    html = await fetch_html(source_url)
    page_url = source_url

    if is_kuramanga_chapter_url(source_url):
        series_url = derive_kuramanga_series_url(source_url)
        if series_url and normalize_url(series_url) != normalize_url(source_url):
            if request_delay > 0:
                await asyncio.sleep(request_delay)
            page_url = series_url
            html = await fetch_html(series_url)

    chapters = parse_kuramanga_chapter_links(html, page_url)
    if chapters:
        return page_url, chapters

    if is_kuramanga_chapter_url(source_url):
        title = parse_chapter_title(html, source_url)
        chapter_key, sort_key = parse_chapter_key(title, source_url)
        return source_url, [
            {
                "url": source_url,
                "title": title,
                "chapter_key": chapter_key,
                "sort_key": sort_key,
            }
        ]

    raise ValueError("No chapter links were found on that page.")


async def discover_weebcentral_chapters(
    source_url: str,
    *,
    request_delay: float = 0.0,
) -> tuple[str, list[dict[str, object]]]:
    html = await fetch_html(source_url)
    page_url = source_url

    if is_weebcentral_chapter_url(source_url):
        series_url = find_weebcentral_series_url(html, source_url)
        if series_url:
            page_url = series_url

    full_list_url = derive_weebcentral_full_list_url(page_url)
    if full_list_url:
        if request_delay > 0:
            await asyncio.sleep(request_delay)
        chapter_html = await fetch_html(full_list_url)
        chapters = parse_weebcentral_chapter_links(chapter_html, page_url)
        if chapters:
            return page_url, chapters

    if is_weebcentral_chapter_url(source_url):
        title = parse_chapter_title(html, source_url)
        chapter_key, sort_key = parse_chapter_key(title, source_url)
        return source_url, [
            {
                "url": source_url,
                "title": title,
                "chapter_key": chapter_key,
                "sort_key": sort_key,
            }
        ]

    raise ValueError("No chapter links were found on that page.")


def parse_tcb_chapter_links(html: str, base_url: str) -> list[dict[str, object]]:
    soup = BeautifulSoup(html, "lxml")
    found: dict[str, ChapterLink] = {}
    for anchor in soup.find_all("a", href=True):
        href = str(anchor.get("href") or "")
        if "/chapters/" not in href:
            continue
        url = normalize_url(urljoin(base_url, href))
        title = " ".join(anchor.get_text(" ", strip=True).split())
        if not title or title.lower() in {"prev", "next"}:
            title = title_from_url(url)
        chapter_key, sort_key = parse_chapter_key(title, url)
        found[url] = ChapterLink(url, title, chapter_key, sort_key)
    return [
        link.__dict__
        for link in sorted(
            only_series_links(list(found.values()), base_url),
            key=lambda item: (item.sort_key, item.url),
        )
    ]


def chapter_link_series(url: str) -> tuple[str, str]:
    """Return the series folder and the title slug that a chapter link names."""
    parts = [part.lower() for part in urlparse(url).path.split("/") if part]
    if "manga" in parts[:-1]:
        position = parts.index("manga")
        if position + 1 < len(parts) - 1:
            return parts[position + 1], ""
    slug = re.split(r"(?:^|[-_])(?:chapter|ch)[-_ ]*\d", parts[-1] if parts else "")[0]
    return "", slug.strip("-_")


def only_series_links(links: list[ChapterLink], base_url: str) -> list[ChapterLink]:
    """Drop chapter links to other series, such as "popular" and "latest" lists."""
    base_parts = [part.lower() for part in urlparse(normalize_url(base_url)).path.split("/") if part]
    if not base_parts:
        return links
    named = [(link, *chapter_link_series(link.url)) for link in links]

    folders = Counter(folder for _, folder, _ in named if folder)
    if folders:
        target = next(
            (part for part in base_parts if part in folders),
            folders.most_common(1)[0][0],
        )
        named = [item for item in named if not item[1] or item[1] == target]

    # Some themes put chapters at the site root, named after the series.
    target_slug = chapter_link_series(base_url)[1] or base_parts[-1]

    def related(slug: str) -> bool:
        return (
            slug == target_slug
            or slug.startswith(f"{target_slug}-")
            or target_slug.startswith(f"{slug}-")
        )

    slugs = {slug for _, folder, slug in named if not folder and slug}
    if any(related(slug) for slug in slugs):
        target_title = normalize_artwork_key(target_slug)
        named = [
            (link, folder, slug)
            for link, folder, slug in named
            if folder or not slug or related(slug) or target_title in normalize_artwork_key(link.title)
        ]
    return [link for link, _, _ in named]


def parse_wordpress_chapter_links(html: str, base_url: str) -> list[dict[str, object]]:
    soup = BeautifulSoup(html, "lxml")
    base_host = clean_host(urlparse(base_url).netloc)
    # Prefer the theme's own chapter list; the rest of the page can link anywhere.
    for selector in WORDPRESS_CHAPTER_LIST_SELECTORS:
        listed = _wordpress_links(soup.select(selector), base_url, base_host)
        if listed:
            links = listed
            break
    else:
        links = only_series_links(
            _wordpress_links(soup.find_all("a", href=True), base_url, base_host),
            base_url,
        )
    return [
        link.__dict__
        for link in sorted(links, key=lambda item: (item.sort_key, item.url))
    ]


def _wordpress_links(anchors: list[object], base_url: str, base_host: str) -> list[ChapterLink]:
    found: dict[str, ChapterLink] = {}
    for anchor in anchors:
        raw_href = str(anchor.get("href") or "").strip()
        if not raw_href or raw_href.startswith("#") or "{" in raw_href:
            continue

        url = normalize_url(urljoin(base_url, raw_href))
        parsed = urlparse(url)
        if not host_matches(base_host, parsed.netloc):
            continue
        if parsed.query:
            continue
        if not looks_like_wordpress_chapter_path(parsed.path):
            continue

        title = " ".join(anchor.get_text(" ", strip=True).split())
        if not title or title.lower() in {"prev", "next", "previous"}:
            title = title_from_url(url)
        chapter_key, sort_key = parse_chapter_key(title, url)
        found[url] = ChapterLink(url, title, chapter_key, sort_key)
    return list(found.values())


def parse_today_book_chapter_links(html: str, base_url: str) -> list[dict[str, object]]:
    soup = BeautifulSoup(html, "lxml")
    target_slug = today_book_slug(base_url)
    found: dict[str, ChapterLink] = {}
    base_reference = f"{normalize_url(base_url).rstrip('/')}/"

    for anchor in soup.find_all("a", href=True):
        raw_href = str(anchor.get("href") or "").strip()
        if not raw_href or raw_href.startswith("#") or "{" in raw_href:
            continue

        url = normalize_url(urljoin(base_reference, raw_href))
        parsed = urlparse(url)
        if parsed.query or not is_today_book_chapter_url(url):
            continue
        if target_slug and today_book_slug(url) != target_slug:
            continue

        title = " ".join(anchor.get_text(" ", strip=True).split())
        if not title or title.lower() in {"prev", "next", "previous"}:
            title = title_from_url(url)
        chapter_key, sort_key = parse_chapter_key(title, url)
        found[url] = ChapterLink(url, title, chapter_key, sort_key)

    return [
        link.__dict__
        for link in sorted(found.values(), key=lambda item: (item.sort_key, item.url))
    ]


def parse_serialized_comic_chapter_links(html: str, base_url: str) -> list[dict[str, object]]:
    soup = BeautifulSoup(html, "lxml")
    target_series = derive_serialized_comic_series_url(base_url) or normalize_url(base_url)
    found: dict[str, ChapterLink] = {}
    base_reference = f"{normalize_url(base_url).rstrip('/')}/"
    target_parts = [part for part in urlparse(target_series).path.split("/") if part]
    target_slug = target_parts[-1] if target_parts else ""
    target_origin = origin_from_url(target_series)

    for anchor in soup.find_all("a", href=True):
        raw_href = str(anchor.get("href") or "").strip()
        if not raw_href or raw_href.startswith("#") or "{" in raw_href:
            continue

        url = normalize_url(urljoin(base_reference, raw_href))
        if (
            not is_serialized_comic_chapter_url(url)
            and target_parts[:1] == ["comic"]
            and target_slug
            and raw_href.startswith(f"{target_slug}/")
        ):
            url = normalize_url(urljoin(f"{target_origin}/", f"/comic/{raw_href}"))
        parsed = urlparse(url)
        if parsed.query or not is_serialized_comic_chapter_url(url):
            continue
        if derive_serialized_comic_series_url(url) != target_series:
            continue

        title = " ".join(anchor.get_text(" ", strip=True).split())
        if not title or title.lower() in {"prev", "next", "previous"}:
            title = title_from_url(url)
        chapter_key, sort_key = parse_chapter_key(title, url)
        found[url] = ChapterLink(url, title, chapter_key, sort_key)

    return [
        link.__dict__
        for link in sorted(found.values(), key=lambda item: (item.sort_key, item.url))
    ]


def parse_webtoon_portal_chapter_links(html: str, base_url: str) -> list[dict[str, object]]:
    soup = BeautifulSoup(html, "lxml")
    target_series = derive_webtoon_portal_series_url(base_url) or normalize_url(base_url)
    found: dict[str, ChapterLink] = {}
    base_reference = f"{normalize_url(base_url).rstrip('/')}/"

    for anchor in soup.find_all("a", href=True):
        raw_href = str(anchor.get("href") or "").strip()
        if not raw_href or raw_href.startswith("#") or "{" in raw_href:
            continue

        url = normalize_url(urljoin(base_reference, raw_href))
        parsed = urlparse(url)
        if parsed.query or not is_webtoon_portal_chapter_url(url):
            continue
        if derive_webtoon_portal_series_url(url) != target_series:
            continue

        title = " ".join(anchor.get_text(" ", strip=True).split())
        if not title or title.lower() in {"prev", "next", "previous"}:
            title = title_from_url(url)
        chapter_key, sort_key = parse_chapter_key(title, url)
        found[url] = ChapterLink(url, title, chapter_key, sort_key)

    return [
        link.__dict__
        for link in sorted(found.values(), key=lambda item: (item.sort_key, item.url))
    ]


def parse_kuramanga_chapter_links(html: str, base_url: str) -> list[dict[str, object]]:
    soup = BeautifulSoup(html, "lxml")
    target_series = derive_kuramanga_series_url(base_url) or normalize_url(base_url)
    found: dict[str, ChapterLink] = {}
    base_reference = f"{normalize_url(base_url).rstrip('/')}/"

    for anchor in soup.find_all("a", href=True):
        raw_href = str(anchor.get("href") or "").strip()
        if not raw_href or raw_href.startswith("#") or "{" in raw_href:
            continue

        url = normalize_url(urljoin(base_reference, raw_href))
        parsed = urlparse(url)
        if parsed.query or not is_kuramanga_chapter_url(url):
            continue
        if derive_kuramanga_series_url(url) != target_series:
            continue

        title = " ".join(anchor.get_text(" ", strip=True).split())
        if not title or title.lower() in {"prev", "next", "previous"}:
            title = title_from_url(url)
        chapter_key, sort_key = parse_chapter_key(title, url)
        found[url] = ChapterLink(url, title, chapter_key, sort_key)

    return [
        link.__dict__
        for link in sorted(found.values(), key=lambda item: (item.sort_key, item.url))
    ]


def parse_weebcentral_chapter_links(html: str, base_url: str) -> list[dict[str, object]]:
    soup = BeautifulSoup(html, "lxml")
    found: dict[str, ChapterLink] = {}

    for anchor in soup.find_all("a", href=True):
        url = normalize_url(urljoin(base_url, str(anchor.get("href") or "").strip()))
        if not is_weebcentral_chapter_url(url):
            continue
        title_node = anchor.select_one("span.grow > span")
        title = " ".join(
            (title_node.get_text(" ", strip=True) if title_node else anchor.get_text(" ", strip=True)).split()
        )
        if not title:
            title = title_from_url(url)
        chapter_key, sort_key = parse_chapter_key(title, url)
        found[url] = ChapterLink(url, title, chapter_key, sort_key)

    return [
        link.__dict__
        for link in sorted(found.values(), key=lambda item: (item.sort_key, item.url))
    ]


def parse_wordpress_search_candidates(
    html: str,
    base_url: str,
    site: dict[str, object],
    query: str,
    provider: str,
    family: str,
) -> list[SourceSearchCandidate]:
    soup = BeautifulSoup(html, "lxml")
    base_host = clean_host(urlparse(base_url).netloc or str(site["domain"]))
    found: dict[str, SourceSearchCandidate] = {}

    for anchor in soup.find_all("a", href=True):
        raw_href = str(anchor.get("href") or "").strip()
        if not raw_href or raw_href.startswith("#") or "{" in raw_href:
            continue

        url = normalize_url(urljoin(base_url, raw_href))
        parsed = urlparse(url)
        if not host_matches(base_host, parsed.netloc) or parsed.query:
            continue
        if not looks_like_wordpress_series_path(parsed.path):
            continue

        title = extract_search_result_title(anchor, url)
        score = search_candidate_score(query, title, url)
        if score < 24:
            continue
        candidate = build_source_search_candidate(site, title, url, score, provider, family)
        existing = found.get(url)
        if existing is None or candidate.score > existing.score:
            found[url] = candidate

    return list(found.values())


def parse_webtoon_portal_search_candidates(
    html: str,
    base_url: str,
    site: dict[str, object],
    query: str,
    provider: str,
    family: str,
) -> list[SourceSearchCandidate]:
    soup = BeautifulSoup(html, "lxml")
    base_host = clean_host(urlparse(base_url).netloc or str(site["domain"]))
    found: dict[str, SourceSearchCandidate] = {}

    for anchor in soup.find_all("a", href=True):
        raw_href = str(anchor.get("href") or "").strip()
        if not raw_href or raw_href.startswith("#") or "{" in raw_href:
            continue

        url = normalize_url(urljoin(base_url, raw_href))
        parsed = urlparse(url)
        if not host_matches(base_host, parsed.netloc) or parsed.query:
            continue
        if not is_webtoon_portal_series_url(url):
            continue

        title = extract_search_result_title(anchor, url)
        score = search_candidate_score(query, title, url)
        if score < 18:
            continue
        candidate = build_source_search_candidate(site, title, url, score, provider, family)
        existing = found.get(url)
        if existing is None or candidate.score > existing.score:
            found[url] = candidate

    return list(found.values())


def parse_kuramanga_search_candidates(
    html: str,
    base_url: str,
    site: dict[str, object],
    query: str,
    provider: str,
    family: str,
) -> list[SourceSearchCandidate]:
    soup = BeautifulSoup(html, "lxml")
    base_host = clean_host(urlparse(base_url).netloc or str(site["domain"]))
    found: dict[str, SourceSearchCandidate] = {}

    for anchor in soup.find_all("a", href=True):
        raw_href = str(anchor.get("href") or "").strip()
        if not raw_href or raw_href.startswith("#") or "{" in raw_href:
            continue

        url = normalize_url(urljoin(base_url, raw_href))
        parsed = urlparse(url)
        if not host_matches(base_host, parsed.netloc):
            continue
        if not is_kuramanga_series_url(url):
            continue

        title = extract_search_result_title(anchor, url)
        score = search_candidate_score(query, title, url)
        if score < 16:
            continue
        candidate = build_source_search_candidate(site, title, url, score, provider, family)
        existing = found.get(url)
        if existing is None or candidate.score > existing.score:
            found[url] = candidate

    return list(found.values())


def parse_weebcentral_search_candidates(
    html: str,
    base_url: str,
    site: dict[str, object],
    query: str,
    provider: str,
    family: str,
) -> list[SourceSearchCandidate]:
    soup = BeautifulSoup(html, "lxml")
    found: dict[str, SourceSearchCandidate] = {}

    for anchor in soup.find_all("a", href=True):
        url = normalize_url(urljoin(base_url, str(anchor.get("href") or "").strip()))
        if not is_weebcentral_series_url(url):
            continue
        title = extract_search_result_title(anchor, url)
        score = search_candidate_score(query, title, url)
        if score < 18:
            continue
        candidate = build_source_search_candidate(site, title, url, score, provider, family)
        existing = found.get(url)
        if existing is None or candidate.score > existing.score:
            found[url] = candidate

    return list(found.values())


def find_tcb_all_chapters_url(html: str, base_url: str) -> str | None:
    soup = BeautifulSoup(html, "lxml")
    for anchor in soup.find_all("a", href=True):
        text = " ".join(anchor.get_text(" ", strip=True).split()).lower()
        href = str(anchor.get("href") or "")
        if "view all chapters" in text or "/mangas/" in href:
            return normalize_url(urljoin(base_url, href))
    return None


def find_wordpress_series_url(html: str, base_url: str) -> str | None:
    derived = derive_wordpress_series_url(base_url)
    if derived:
        return derived

    soup = BeautifulSoup(html, "lxml")
    base_host = clean_host(urlparse(base_url).netloc)
    target_tokens = series_slug_tokens(base_url)
    candidates: list[tuple[int, int, int, str]] = []
    for anchor in soup.find_all("a", href=True):
        raw_href = str(anchor.get("href") or "").strip()
        if not raw_href or raw_href.startswith("#") or "{" in raw_href:
            continue

        url = normalize_url(urljoin(base_url, raw_href))
        parsed = urlparse(url)
        if not host_matches(base_host, parsed.netloc):
            continue
        if parsed.query or not looks_like_wordpress_series_path(parsed.path):
            continue

        parts = [part for part in parsed.path.split("/") if part]
        candidate_tokens = series_slug_tokens(url)
        overlap = len(target_tokens & candidate_tokens)
        exact = int(candidate_tokens == target_tokens and bool(candidate_tokens))
        candidates.append((-exact, -overlap, len(parts), url))

    if not candidates:
        return None
    candidates.sort()
    return candidates[0][3]


def find_weebcentral_series_url(html: str, base_url: str) -> str | None:
    soup = BeautifulSoup(html, "lxml")
    for anchor in soup.find_all("a", href=True):
        url = normalize_url(urljoin(base_url, str(anchor.get("href") or "").strip()))
        if is_weebcentral_series_url(url):
            return url
    return None


def parse_chapter_title(html: str, fallback_url: str) -> str:
    soup = BeautifulSoup(html, "lxml")
    heading = soup.find("h1")
    if heading:
        title = " ".join(heading.get_text(" ", strip=True).split())
        if title:
            return title
    if soup.title and soup.title.string:
        return " ".join(soup.title.string.split())
    return title_from_url(fallback_url)


def parse_tcb_page_images(html: str, base_url: str) -> list[dict[str, object]]:
    soup = BeautifulSoup(html, "lxml")
    images: list[PageImage] = []
    seen: set[str] = set()
    for image in soup.find_all("img"):
        raw_url = first_present(
            image.get("data-src"),
            image.get("data-lazy-src"),
            image.get("src"),
            first_srcset_url(image.get("data-srcset")),
            first_srcset_url(image.get("srcset")),
        )
        if not raw_url:
            continue
        url = normalize_url(urljoin(base_url, str(raw_url)))
        if url in seen:
            continue
        alt = " ".join(str(image.get("alt") or image.get("title") or "").split())
        if not looks_like_tcb_page_image(url, alt):
            continue
        page_number = parse_page_number(alt) or len(images) + 1
        images.append(PageImage(url, page_number, extension_from_url(url)))
        seen.add(url)
    return [
        page.__dict__
        for page in sorted(images, key=lambda item: (item.page_number, item.url))
    ]


def parse_wordpress_page_images(html: str, base_url: str) -> list[dict[str, object]]:
    if host_matches(urlparse(base_url).netloc, "opchapters.com"):
        reader_images = parse_opchapters_reader_images(html, base_url)
        if reader_images:
            return reader_images

    soup = BeautifulSoup(html, "lxml")
    selector = ", ".join(WORDPRESS_IMAGE_SELECTORS)
    image_nodes = soup.select(selector) or soup.find_all("img")
    images: list[PageImage] = []
    seen: set[str] = set()

    for image in image_nodes:
        raw_url = first_present(
            image.get("data-src"),
            image.get("data-lazy-src"),
            image.get("data-pagespeed-lazy-src"),
            image.get("data-cfsrc"),
            image.get("src"),
            first_srcset_url(image.get("data-srcset")),
            first_srcset_url(image.get("srcset")),
        )
        if not raw_url:
            continue

        url = normalize_url(urljoin(base_url, str(raw_url).strip()))
        if url in seen:
            continue

        alt = " ".join(str(image.get("alt") or image.get("title") or "").split())
        if not looks_like_wordpress_page_image(url, alt):
            continue

        page_number = (
            parse_page_number(alt)
            or parse_page_number_from_url(url)
            or len(images) + 1
        )
        images.append(PageImage(url, page_number, extension_from_url(url)))
        seen.add(url)

    if len(images) < 3:
        for url in extract_embedded_image_urls(html, base_url):
            if url in seen or not looks_like_wordpress_page_image(url, ""):
                continue
            page_number = parse_page_number_from_url(url) or len(images) + 1
            images.append(PageImage(url, page_number, extension_from_url(url)))
            seen.add(url)

    images = prune_page_images_by_bucket(images)
    return [
        page.__dict__
        for page in sorted(images, key=lambda item: (item.page_number, item.url))
    ]


def parse_opchapters_reader_images(html: str, base_url: str) -> list[dict[str, object]]:
    match = re.search(
        r"ts_reader\.run\((\{.*?\})\);\s*</script>",
        html,
        re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return []
    try:
        payload = json.loads(match.group(1))
    except json.JSONDecodeError:
        return []

    for source in payload.get("sources", []):
        if not isinstance(source, dict) or not isinstance(source.get("images"), list):
            continue
        pages: list[dict[str, object]] = []
        seen: set[str] = set()
        for page_number, raw_url in enumerate(source["images"], start=1):
            url = normalize_url(urljoin(base_url, str(raw_url or "").strip()))
            if not url or url in seen:
                continue
            path = urlparse(url).path.lower()
            if not re.search(r"\.(?:jpg|jpeg|png|webp|gif)$", path):
                continue
            seen.add(url)
            pages.append(
                PageImage(url, page_number, extension_from_url(url)).__dict__
            )
        if pages:
            return pages
    return []


def parse_today_book_page_images(html: str, base_url: str) -> list[dict[str, object]]:
    soup = BeautifulSoup(html, "lxml")
    images: list[PageImage] = []
    seen: set[str] = set()

    for image in soup.find_all("img"):
        raw_url = first_present(
            image.get("data-src"),
            image.get("data-lazy-src"),
            image.get("src"),
            first_srcset_url(image.get("data-srcset")),
            first_srcset_url(image.get("srcset")),
        )
        if not raw_url:
            continue

        url = normalize_url(urljoin(base_url, str(raw_url).strip()))
        if url in seen:
            continue

        alt = " ".join(str(image.get("alt") or image.get("title") or "").split())
        if not looks_like_today_book_page_image(url, alt):
            continue

        page_number = (
            parse_page_number(alt)
            or parse_page_number_from_url(url)
            or len(images) + 1
        )
        images.append(PageImage(url, page_number, extension_from_url(url)))
        seen.add(url)

    return [
        page.__dict__
        for page in sorted(images, key=lambda item: (item.page_number, item.url))
    ]


def parse_serialized_comic_page_images(html: str, base_url: str) -> list[dict[str, object]]:
    images: list[PageImage] = []
    seen: set[str] = set()

    for url in extract_embedded_image_urls(html, base_url):
        if url in seen or not looks_like_serialized_comic_page_image(url):
            continue
        page_number = parse_page_number_from_url(url) or len(images) + 1
        images.append(PageImage(url, page_number, extension_from_url(url)))
        seen.add(url)

    all_images = list(images)
    images = prune_page_images_by_bucket(images)
    if images:
        lowest_page = min(page.page_number for page in images)
        if lowest_page > 1:
            prefix_pages = [
                page
                for page in sorted(all_images, key=lambda item: (item.page_number, item.url))
                if page.page_number < lowest_page
                and page.url not in {existing.url for existing in images}
            ]
            if prefix_pages:
                images = prefix_pages + images
    return [
        page.__dict__
        for page in sorted(images, key=lambda item: (item.page_number, item.url))
    ]


def parse_next_series_page_images(html: str, base_url: str) -> list[dict[str, object]]:
    props = parse_next_data_page_props(html)
    chapter = props.get("chapter") if isinstance(props, dict) else None
    token = props.get("token") if isinstance(props, dict) else None
    if not isinstance(chapter, dict):
        return []

    series_id = chapter.get("series_id")
    image_map = chapter.get("images")
    if not series_id or not isinstance(image_map, dict):
        return []

    base_prefix = f"https://cdn.flamecomics.xyz/uploads/images/series/{series_id}/{token or chapter.get('token', '')}"
    revision = chapter.get("edit_time") or chapter.get("release_date") or ""
    pages: list[PageImage] = []
    for index_key, payload in sorted(image_map.items(), key=lambda item: int(item[0])):
        if not isinstance(payload, dict) or not payload.get("name"):
            continue
        image_url = f"{base_prefix}/{payload['name']}"
        if revision:
            image_url = f"{image_url}?{revision}"
        page_number = int(index_key) + 1
        pages.append(
            PageImage(
                image_url,
                page_number,
                extension_from_url(image_url),
            )
        )
    return [page.__dict__ for page in pages]


def parse_webtoon_portal_page_images(html: str, base_url: str) -> list[dict[str, object]]:
    soup = BeautifulSoup(html, "lxml")
    image_nodes = soup.select(".reading-content img, #chapter_content img, .page-break img")
    images: list[PageImage] = []
    seen: set[str] = set()

    for image in image_nodes:
        raw_url = first_present(
            image.get("data-src"),
            image.get("data-lazy-src"),
            image.get("src"),
            first_srcset_url(image.get("data-srcset")),
            first_srcset_url(image.get("srcset")),
        )
        if not raw_url:
            continue

        url = normalize_url(urljoin(base_url, str(raw_url).strip()))
        if url in seen or not looks_like_webtoon_portal_page_image(url):
            continue

        alt = " ".join(str(image.get("alt") or image.get("title") or "").split())
        page_number = (
            parse_page_number(alt)
            or parse_page_number_from_url(url)
            or len(images) + 1
        )
        images.append(PageImage(url, page_number, extension_from_url(url)))
        seen.add(url)

    if len(images) < 3:
        for url in extract_embedded_image_urls(html, base_url):
            if url in seen or not looks_like_webtoon_portal_page_image(url):
                continue
            page_number = parse_page_number_from_url(url) or len(images) + 1
            images.append(PageImage(url, page_number, extension_from_url(url)))
            seen.add(url)

    images = prune_page_images_by_bucket(images)
    return [
        page.__dict__
        for page in sorted(images, key=lambda item: (item.page_number, item.url))
    ]


def parse_kuramanga_page_images(html: str, base_url: str) -> list[dict[str, object]]:
    images: list[PageImage] = []
    seen: set[str] = set()

    for url in extract_embedded_image_urls(html, base_url):
        if url in seen or not looks_like_kuramanga_page_image(url):
            continue
        page_number = parse_page_number_from_url(url) or len(images) + 1
        images.append(PageImage(url, page_number, extension_from_url(url)))
        seen.add(url)

    return [
        page.__dict__
        for page in sorted(images, key=lambda item: (item.page_number, item.url))
    ]


def parse_weebcentral_page_images(html: str, base_url: str) -> list[dict[str, object]]:
    soup = BeautifulSoup(html, "lxml")
    image_nodes = soup.select("#chapter-images img") or soup.find_all("img")
    images: list[PageImage] = []
    seen: set[str] = set()

    for image in image_nodes:
        raw_url = str(image.get("src") or "").strip()
        if not raw_url:
            continue
        url = normalize_url(urljoin(base_url, raw_url))
        alt = " ".join(str(image.get("alt") or "").split())
        if url in seen or not looks_like_weebcentral_page_image(url, alt):
            continue
        page_number = parse_page_number(alt) or parse_page_number_from_url(url) or len(images) + 1
        images.append(PageImage(url, page_number, extension_from_url(url)))
        seen.add(url)

    return [
        page.__dict__
        for page in sorted(images, key=lambda item: (item.page_number, item.url))
    ]


CHAPTER_NUMBER = re.compile(
    r"\b(?:chapter|ch\.?|episode|ep\.?|punch)\s*[-:#]?\s*(\d+(?:\.\d+)?)\b",
    re.IGNORECASE,
)
SEASON_NUMBER = re.compile(r"(?:\bseason[\s._-]*|\bs)(\d{1,2})(?!\d|\.\d)", re.IGNORECASE)
# Extras are numbered separately, so "Side Story 3" must not become chapter 3.
EXTRA_CHAPTER = re.compile(
    r"\b(?:side[\s-]*stor(?:y|ies)|extras?|bonus|specials?|prologue|epilogue|omake|"
    r"one[\s-]*shot|interlude|afterword|notice|announcement|hiatus)\b",
    re.IGNORECASE,
)


def parse_chapter_key(title: str, url: str) -> tuple[str, float]:
    """Read a chapter's number, falling back to a text label for unnumbered chapters."""
    title = str(title or "").strip()
    for candidate in (title, url.replace("-", " ").replace("/", " ")):
        match = CHAPTER_NUMBER.search(candidate)
        if match:
            return numbered_key(match.group(1))

    path_name = PurePosixPath(urlparse(url).path).name.replace("-", " ").strip()
    # A title without its own number must not take digits from an opaque chapter id.
    label = title or path_name
    if not EXTRA_CHAPTER.search(label):
        match = re.search(r"(?<![A-Za-z0-9.])(\d+(?:\.\d+)?)(?![A-Za-z0-9])", label)
        if not match and label.casefold() in {url.strip().casefold(), path_name.casefold()}:
            match = re.search(r"(\d+(?:\.\d+)?)", label)
        if match:
            return numbered_key(match.group(1))
    slug = re.sub(r"[^\w.]+", "-", label.casefold()).strip("-._")
    return slug or "chapter", 0.0


def numbered_key(raw: str) -> tuple[str, float]:
    whole, dot, decimal = raw.partition(".")
    return f"{whole.lstrip('0') or '0'}{dot}{decimal}", decimal_to_float(raw)


def separate_restarted_seasons(
    chapters: list[dict[str, object]],
    *,
    group_by: str | None = None,
) -> list[dict[str, object]]:
    """Give a season its own keys when its numbering starts over.

    Season 2 chapter 5 becomes ``S2-5`` only if an earlier season also has a
    chapter 5. Series that keep counting across seasons keep their plain numbers.
    """
    seasons: dict[int, dict[object, set[float]]] = {}
    labelled: list[tuple[dict[str, object], int | None]] = []
    for chapter in chapters:
        key = str(chapter["chapter_key"])
        if not re.fullmatch(r"\d+(?:\.\d+)?", key):
            labelled.append((chapter, None))
            continue
        match = SEASON_NUMBER.search(str(chapter.get("title") or ""))
        season = int(match.group(1)) if match else 1
        labelled.append((chapter, season))
        group = chapter.get(group_by) if group_by else None
        seasons.setdefault(season, {}).setdefault(group, set()).add(float(key))

    offsets: dict[int, float] = {}
    earlier: dict[object, set[float]] = {}
    highest = 0.0
    for season in sorted(seasons):
        groups = seasons[season]
        top = max(max(numbers) for numbers in groups.values())
        if any(numbers & earlier.get(group, set()) for group, numbers in groups.items()):
            offsets[season] = float(int(highest))
            highest = offsets[season] + top
        else:
            highest = max(highest, top)
        for group, numbers in groups.items():
            earlier.setdefault(group, set()).update(numbers)
    if not offsets:
        return chapters

    separated: list[dict[str, object]] = []
    for chapter, season in labelled:
        if season in offsets:
            chapter = {
                **chapter,
                "chapter_key": f"S{season}-{chapter['chapter_key']}",
                "sort_key": offsets[season] + float(str(chapter["chapter_key"])),
            }
        separated.append(chapter)
    return sorted(
        separated,
        key=lambda item: (float(item.get("sort_key") or 0), str(item.get("url") or "")),
    )


def keep_one_numbering(
    rows: list[dict[str, object]], preferred_groups: tuple[str, ...]
) -> list[dict[str, object]]:
    """Follow one translation group when groups count the same chapters differently.

    One group may restart at every season while another counts straight on. Merging both
    would list the series twice. ``rows`` keep the numbers from their titles.
    """
    groups: dict[str, list[str]] = {}
    keyed = separate_restarted_seasons(
        [{**row, "_row": index} for index, row in enumerate(rows)], group_by="scanId"
    )
    for row in keyed:
        groups.setdefault(str(row.get("scanId") or ""), []).append(str(row["chapter_key"]))
    if len(groups) < 2 or not any(is_season_key(key) for keys in groups.values() for key in keys):
        return rows
    largest = max(groups, key=lambda group: len(groups[group]))
    # A group with only a few chapters cannot set the numbering for the rest.
    leader = next(
        (
            group
            for group in preferred_groups
            if len(groups.get(group, [])) * 2 >= len(groups[largest])
        ),
        largest,
    )
    kept: set[object] = set()
    for group in groups:
        own = [row for row in keyed if str(row.get("scanId") or "") == group]
        if group != leader:
            own = drop_other_numbering(own, groups[leader])
        kept.update(row["_row"] for row in own)
    return [row for index, row in enumerate(rows) if index in kept]


def drop_other_numbering(
    chapters: list[dict[str, object]], leading_keys: list[str]
) -> list[dict[str, object]]:
    """Leave out chapters that count on, or restart by season, where the leading list does not."""
    leading_top = highest_plain_number(leading_keys)
    if leading_top is None:
        return chapters
    if any(is_season_key(key) for key in leading_keys):
        return [
            chapter
            for chapter in chapters
            if (number := highest_plain_number([str(chapter["chapter_key"])])) is None
            or int(number) <= int(leading_top)
        ]
    own_top = highest_plain_number([str(chapter["chapter_key"]) for chapter in chapters])
    if own_top is not None and leading_top > own_top:
        return [chapter for chapter in chapters if not is_season_key(str(chapter["chapter_key"]))]
    return chapters


def is_season_key(key: str) -> bool:
    return re.match(r"S\d+-", key) is not None


def highest_plain_number(keys: list[str]) -> float | None:
    return max((float(key) for key in keys if re.fullmatch(r"\d+(?:\.\d+)?", key)), default=None)


def normalize_url(url: str) -> str:
    parsed = urlparse(url)
    scheme = parsed.scheme or "https"
    netloc = parsed.netloc.lower()
    path = parsed.path.rstrip("/") if parsed.path != "/" else parsed.path
    return parsed._replace(scheme=scheme, netloc=netloc, path=path, fragment="").geturl()


def title_from_url(url: str) -> str:
    slug = PurePosixPath(urlparse(url).path).name
    return " ".join(part.capitalize() for part in slug.split("-") if part)


def first_present(*values: object) -> str | None:
    for value in values:
        if value:
            return str(value)
    return None


def first_srcset_url(value: object) -> str | None:
    if not value:
        return None
    first = str(value).split(",")[0].strip()
    return first.split()[0] if first else None


def looks_like_tcb_page_image(url: str, alt: str) -> bool:
    lowered_alt = alt.lower()
    parsed = urlparse(url)
    lowered_path = parsed.path.lower()
    if " page " in f" {lowered_alt} " or re.search(r"\bpage\s+\d+\b", lowered_alt):
        return True
    file_name = PurePosixPath(lowered_path).name
    return (
        "cdn.onepiecechapters.com" in parsed.netloc
        and re.search(r"(?:^|[_-])\d{2,4}\.(?:jpg|jpeg|png|webp|gif)$", file_name)
        is not None
    )


def looks_like_wordpress_page_image(url: str, alt: str) -> bool:
    lowered_alt = alt.lower()
    parsed = urlparse(url)
    lowered_path = parsed.path.lower()
    file_name = PurePosixPath(lowered_path).name

    if lowered_path.endswith(".svg"):
        return False
    if any(token in lowered_path for token in ("logo", "favicon", "avatar", "banner")):
        return False
    if any(token in parsed.netloc.lower() for token in ("doubleclick", "googlesyndication")):
        return False
    if "wp-content/uploads/wp-manga/data/" in lowered_path:
        return True
    if "/series/data/" in lowered_path:
        return True
    if " page " in f" {lowered_alt} " or re.search(r"\bpage\s+\d+\b", lowered_alt):
        return True
    if WORDPRESS_NUMERIC_IMAGE.search(PurePosixPath(file_name).stem):
        return True
    return False


def looks_like_today_book_page_image(url: str, alt: str) -> bool:
    lowered_alt = alt.lower()
    parsed = urlparse(url)
    lowered_path = parsed.path.lower()
    lowered_host = parsed.netloc.lower()

    if not lowered_host.endswith("todaymanga.com"):
        return False
    if any(token in lowered_path for token in ("/static/", "/posters/", "logo", "favicon", "avatar", "banner")):
        return False
    if " pic-" in f" {lowered_alt} " or re.search(r"\bpic[-_ ]?\d+\b", lowered_alt):
        return True
    return re.search(r"/\d+\.(?:jpg|jpeg|png|webp|gif)$", lowered_path) is not None


def looks_like_serialized_comic_page_image(url: str) -> bool:
    parsed = urlparse(url)
    lowered_path = parsed.path.lower()
    file_name = PurePosixPath(lowered_path).name

    if "/series/" not in lowered_path:
        return False
    if not re.search(r"\.(?:jpg|jpeg|png|webp|gif)$", file_name):
        return False
    if any(token in lowered_path for token in ("cover-", "opengraph-image", "thumbnail", "icon", "favicon", "logo")):
        return False
    if "/chapters/" in lowered_path:
        return True
    return re.search(r"/\d{1,4}\.(?:jpg|jpeg|png|webp|gif)$", lowered_path) is not None


def looks_like_webtoon_portal_page_image(url: str) -> bool:
    parsed = urlparse(url)
    lowered_path = parsed.path.lower()
    file_name = PurePosixPath(lowered_path).name

    if not re.search(r"\.(?:jpg|jpeg|png|webp|gif)$", file_name):
        return False
    if any(token in lowered_path for token in ("logo", "favicon", "avatar", "banner", "cover", "thumb")):
        return False
    return True


def looks_like_kuramanga_page_image(url: str) -> bool:
    parsed = urlparse(url)
    lowered_path = parsed.path.lower()
    file_name = PurePosixPath(lowered_path).name

    if "/chapters/" not in lowered_path:
        return False
    if not re.search(r"\.(?:jpg|jpeg|png|webp|gif)$", file_name):
        return False
    if any(token in lowered_path for token in ("cover", "thumbnail", "icon", "favicon", "logo")):
        return False
    return True


def looks_like_weebcentral_page_image(url: str, alt: str) -> bool:
    parsed = urlparse(url)
    lowered_path = parsed.path.lower()
    if any(token in lowered_path for token in ("broken_image", "logo", "favicon", "cover/")):
        return False
    if re.search(r"\bpage\s+\d+\b", alt, re.IGNORECASE):
        return True
    return re.search(r"/\d{3,5}-\d{3,4}\.(?:jpg|jpeg|png|webp|gif)$", lowered_path) is not None


def prune_page_images_by_bucket(images: list[PageImage]) -> list[PageImage]:
    if len(images) < 3:
        return images

    buckets: dict[str, list[PageImage]] = {}
    for image in images:
        key = image_bucket(image.url)
        buckets.setdefault(key, []).append(image)

    ranked = sorted(
        buckets.values(),
        key=lambda bucket: (-len(bucket), bucket[0].url),
    )
    if ranked and len(ranked[0]) >= 3:
        return ranked[0]
    return images


def image_bucket(url: str) -> str:
    parsed = urlparse(url)
    parent = str(PurePosixPath(parsed.path).parent)
    return f"{parsed.netloc.lower()}::{parent}"


def extract_embedded_image_urls(html: str, base_url: str) -> list[str]:
    payload = unescape(html).replace("\\/", "/")
    candidates = re.findall(r'(?:https?://|/)[^"\'\s<>]+', payload)
    found: list[str] = []
    seen: set[str] = set()

    for candidate in candidates:
        raw = candidate.rstrip("\\")
        parsed = urlparse(raw)
        if not re.search(r"\.(?:jpg|jpeg|png|webp|gif)$", parsed.path.lower()):
            continue
        url = normalize_url(urljoin(base_url, raw))
        if url in seen:
            continue
        found.append(url)
        seen.add(url)

    return found


def parse_numeric_filename(url: str) -> int | None:
    stem = PurePosixPath(urlparse(url).path).stem
    match = WORDPRESS_NUMERIC_IMAGE.search(stem)
    if not match:
        return None
    try:
        return int(match.group(1))
    except ValueError:
        return None


def parse_page_number_from_url(url: str) -> int | None:
    stem = PurePosixPath(urlparse(url).path).stem
    tagged = re.search(r"(?:page|pic|image|img)[-_ ]?(\d+)", stem, re.IGNORECASE)
    if tagged:
        return int(tagged.group(1))

    leading = re.match(r"^(\d{1,4})(?:[-_]\d+)?$", stem)
    if leading:
        return int(leading.group(1))

    numeric = parse_numeric_filename(url)
    if numeric is not None:
        return numeric

    path = PurePosixPath(urlparse(url).path)
    for part in reversed(path.parts[:-1]):
        if part.isdigit():
            return int(part)
    return None


def parse_next_data_page_props(html: str) -> dict[str, object]:
    match = re.search(
        r'<script id="__NEXT_DATA__" type="application/json">(.*?)</script>',
        html,
        re.DOTALL,
    )
    if not match:
        return {}
    try:
        import json

        payload = json.loads(match.group(1))
    except Exception:
        return {}
    props = payload.get("props", {})
    page_props = props.get("pageProps", {})
    return page_props if isinstance(page_props, dict) else {}


def build_next_series_chapter_links(
    chapters: list[object],
    series: dict[str, object],
    page_url: str,
) -> list[dict[str, object]]:
    base_origin = origin_from_url(page_url)
    series_id = series.get("series_id")
    series_title = str(series.get("title") or "Series").strip()
    if not base_origin or not series_id:
        return []

    found: list[dict[str, object]] = []
    for item in chapters:
        if not isinstance(item, dict) or not item.get("token"):
            continue
        chapter_number = normalize_decimal_label(str(item.get("chapter") or ""))
        chapter_title = build_series_chapter_title(
            series_title,
            chapter_number,
            str(item.get("title") or ""),
        )
        found.append(
            {
                "url": f"{base_origin}/series/{series_id}/{item['token']}",
                "title": chapter_title,
                "chapter_key": chapter_number or parse_chapter_key(chapter_title, chapter_title)[0],
                "sort_key": decimal_to_float(chapter_number) if chapter_number else 0.0,
            }
        )
    return sorted(found, key=lambda item: (float(item["sort_key"]), item["url"]))


def build_series_chapter_title(series_title: str, chapter_number: str, chapter_title: str) -> str:
    pieces = [series_title.strip()]
    if chapter_number:
        pieces.append(f"Chapter {chapter_number}")
    if chapter_title.strip():
        pieces.append(chapter_title.strip())
    return " ".join(piece for piece in pieces if piece).strip()


def normalize_decimal_label(value: str) -> str:
    cleaned = str(value or "").strip()
    if not cleaned:
        return ""
    try:
        number = Decimal(cleaned)
    except InvalidOperation:
        return cleaned
    if number == number.to_integral():
        return str(number.quantize(Decimal("1")))
    return format(number.normalize(), "f").rstrip("0").rstrip(".")


def origin_from_url(url: str) -> str:
    parsed = urlparse(url)
    if not parsed.scheme or not parsed.netloc:
        return ""
    return f"{parsed.scheme}://{parsed.netloc.lower()}"


def parse_page_number(text: str) -> int | None:
    match = re.search(r"\b(?:page|pic)\s*[-_]?\s*(\d+)\b", text, re.IGNORECASE)
    if not match:
        return None
    return int(match.group(1))


def extension_from_url(url: str) -> str:
    suffix = PurePosixPath(urlparse(url).path).suffix.lower().lstrip(".")
    if suffix in {"jpg", "jpeg", "png", "webp", "gif", "avif"}:
        return "jpg" if suffix == "jpeg" else suffix
    return "jpg"


def image_extension(content: bytes) -> str | None:
    """Identify an image from its first bytes, or return None if it is not one."""
    if content.startswith(b"\xff\xd8\xff"):
        return "jpg"
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "png"
    if content.startswith((b"GIF87a", b"GIF89a")):
        return "gif"
    if content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return "webp"
    if content[4:8] == b"ftyp":
        brands = content[8:40]
        if b"avif" in brands or b"avis" in brands:
            return "avif"
        if any(brand in brands for brand in (b"heic", b"heix", b"mif1", b"msf1")):
            return "heic"
    if content.startswith((b"\xff\x0a", b"\x00\x00\x00\x0cJXL \r\n\x87\n")):
        return "jxl"
    if content.startswith(b"BM"):
        return "bmp"
    return None


def decimal_to_float(value: str) -> float:
    try:
        return float(Decimal(value))
    except (InvalidOperation, ValueError):
        return 0.0


def is_chapter_url(url: str) -> bool:
    provider = detect_provider(url)
    if provider == "tcb":
        return is_tcb_chapter_url(url)
    if provider == "wordpress_manga":
        return is_wordpress_chapter_url(url)
    if provider == "today_book":
        return is_today_book_chapter_url(url)
    if provider == "serialized_comic":
        return is_serialized_comic_chapter_url(url)
    if provider == "next_series":
        return is_next_series_chapter_url(url)
    if provider == "webtoon_portal":
        return is_webtoon_portal_chapter_url(url)
    if provider == "kuramanga":
        return is_kuramanga_chapter_url(url)
    if provider == "weebcentral":
        return is_weebcentral_chapter_url(url)
    if provider == "atsumaru":
        parts = [part for part in urlparse(url).path.split("/") if part]
        return len(parts) >= 3 and parts[0].lower() == "read"
    if provider == "fox":
        return any(FOX_CHAPTER_PART.fullmatch(part) for part in path_parts(url)[2:])
    if provider == "omega_scans":
        return len(path_parts(url)) >= 3
    if provider in {"hentaihere", "nhentai"}:
        return path_parts(url)[:1] in (["reader"], ["g"])
    return False


def is_tcb_chapter_url(url: str) -> bool:
    return "/chapters/" in urlparse(url).path


def is_wordpress_chapter_url(url: str) -> bool:
    return looks_like_wordpress_chapter_path(urlparse(url).path)


def is_today_book_chapter_url(url: str) -> bool:
    parts = [part for part in urlparse(url).path.split("/") if part]
    return len(parts) >= 3 and parts[0].lower() == "book" and parts[2].lower().startswith("ch-")


def is_serialized_comic_chapter_url(url: str) -> bool:
    parts = [part for part in urlparse(url).path.split("/") if part]
    return (
        len(parts) >= 3
        and parts[0].lower() == "comic"
        and parts[2].lower().startswith("chapter-")
    ) or (
        len(parts) >= 5
        and parts[0].lower() == "series"
        and parts[1].lower() == "comic"
        and parts[3].lower() == "chapter"
    )


def is_next_series_chapter_url(url: str) -> bool:
    parts = [part for part in urlparse(url).path.split("/") if part]
    return len(parts) >= 3 and parts[0].lower() == "series"


def is_webtoon_portal_chapter_url(url: str) -> bool:
    parts = [part for part in urlparse(url).path.split("/") if part]
    return (
        len(parts) >= 3
        and parts[0].lower() == "webtoon"
        and parts[2].lower().startswith("chapter-")
    )


def is_kuramanga_chapter_url(url: str) -> bool:
    parts = [part for part in urlparse(url).path.split("/") if part]
    return len(parts) >= 2 and parts[1].lower().startswith("chapter-")


def is_weebcentral_chapter_url(url: str) -> bool:
    parts = [part for part in urlparse(url).path.split("/") if part]
    return len(parts) == 2 and parts[0].lower() == "chapters" and bool(parts[1])


def is_weebcentral_series_url(url: str) -> bool:
    parts = [part for part in urlparse(url).path.split("/") if part]
    if not (2 <= len(parts) <= 3 and parts[0].lower() == "series" and bool(parts[1])):
        return False
    return len(parts) == 2 or parts[2].lower() not in {
        "full-chapter-list",
        "chapter-select",
        "subscribe",
        "rss",
    }


def is_webtoon_portal_series_url(url: str) -> bool:
    parts = [part for part in urlparse(url).path.split("/") if part]
    return len(parts) == 2 and parts[0].lower() == "webtoon"


def is_kuramanga_series_url(url: str) -> bool:
    parts = [part for part in urlparse(url).path.split("/") if part]
    if len(parts) != 1:
        return False
    return parts[0].lower() not in {"search", "settings", "contact", "dmca", "privacy-policy"}


def host_is_supported(url: str) -> bool:
    return detect_provider(url) is not None


def detect_provider(url: str) -> str | None:
    host = clean_host(urlparse(url).netloc)
    for group in SUPPORTED_SOURCE_GROUPS:
        if any(site_matches(host, site) for site in group["sites"]):
            return str(group["provider"])
    return None


def is_nsfw_source(url: str) -> bool:
    """Whether everything on this site is adult. Sites with a mix are not marked."""
    host = clean_host(urlparse(url).netloc)
    return any(
        site.get("nsfw") and site_matches(host, site)
        for group in SUPPORTED_SOURCE_GROUPS
        for site in group["sites"]
    )


def clean_host(host: str) -> str:
    return host.strip().lower().strip(".")


def host_matches(host: str, domain: str) -> bool:
    left = clean_host(host)
    right = clean_host(domain)
    return left == right or left.endswith(f".{right}")


def site_matches(host: str, site: dict[str, object]) -> bool:
    domains = [str(site["domain"])]
    domains.extend(str(alias) for alias in site.get("aliases", []))
    return any(host_matches(host, domain) for domain in domains)


def looks_like_wordpress_chapter_path(path: str) -> bool:
    lowered = path.lower().strip()
    return any(pattern.search(lowered) for pattern in WORDPRESS_CHAPTER_PATTERNS)


def looks_like_wordpress_series_path(path: str) -> bool:
    parts = [part for part in path.lower().split("/") if part]
    if "manga" not in parts:
        return False
    idx = parts.index("manga")
    if idx >= len(parts) - 1:
        return False
    return not looks_like_wordpress_chapter_segment(parts[-1])


def looks_like_wordpress_chapter_segment(segment: str) -> bool:
    lowered = segment.lower()
    return (
        "chapter" in lowered
        or re.search(r"^ch[-_ ]*\d", lowered, re.IGNORECASE) is not None
    )


def derive_wordpress_series_url(url: str) -> str | None:
    parsed = urlparse(normalize_url(url))
    parts = [part for part in parsed.path.split("/") if part]
    if "manga" not in parts or not parts:
        return None
    if not looks_like_wordpress_chapter_segment(parts[-1]):
        return None

    parts = parts[:-1]
    while len(parts) >= 3 and parts[-1] == parts[-2]:
        parts = parts[:-1]

    path = "/" + "/".join(parts)
    return parsed._replace(path=path, query="", fragment="").geturl()


def derive_today_book_series_url(url: str) -> str | None:
    parsed = urlparse(normalize_url(url))
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 2 or parts[0].lower() != "book":
        return None
    path = f"/book/{parts[1]}/chapter-list"
    return parsed._replace(path=path, query="", fragment="").geturl()


def derive_serialized_comic_series_url(url: str) -> str | None:
    parsed = urlparse(normalize_url(url))
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) >= 2 and parts[0].lower() == "comic":
        path = "/" + "/".join(parts[:2])
        return parsed._replace(path=path, query="", fragment="").geturl()
    if len(parts) >= 3 and parts[0].lower() == "series" and parts[1].lower() == "comic":
        path = "/" + "/".join(parts[:3])
        return parsed._replace(path=path, query="", fragment="").geturl()
    return None


def derive_next_series_url(url: str) -> str | None:
    parsed = urlparse(normalize_url(url))
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 2 or parts[0].lower() != "series":
        return None
    path = "/" + "/".join(parts[:2])
    return parsed._replace(path=path, query="", fragment="").geturl()


def derive_webtoon_portal_series_url(url: str) -> str | None:
    parsed = urlparse(normalize_url(url))
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 2 or parts[0].lower() != "webtoon":
        return None
    path = "/" + "/".join(parts[:2])
    return parsed._replace(path=path, query="", fragment="").geturl()


def derive_kuramanga_series_url(url: str) -> str | None:
    parsed = urlparse(normalize_url(url))
    parts = [part for part in parsed.path.split("/") if part]
    if not parts:
        return None
    path = "/" + parts[0]
    return parsed._replace(path=path, query="", fragment="").geturl()


def derive_weebcentral_full_list_url(url: str) -> str | None:
    parsed = urlparse(normalize_url(url))
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) < 2 or parts[0].lower() != "series":
        return None
    path = f"/series/{parts[1]}/full-chapter-list"
    return parsed._replace(path=path, query="", fragment="").geturl()


def derive_weebcentral_images_url(url: str) -> str | None:
    parsed = urlparse(normalize_url(url))
    parts = [part for part in parsed.path.split("/") if part]
    if len(parts) != 2 or parts[0].lower() != "chapters":
        return None
    path = f"/chapters/{parts[1]}/images"
    query = "is_prev=False&reading_style=long_strip&current_page=1"
    return parsed._replace(path=path, query=query, fragment="").geturl()


def site_home_url(site: dict[str, object]) -> str:
    return str(site.get("url") or f"https://{site['domain']}/").rstrip("/") + "/"


def build_source_search_candidate(
    site: dict[str, object],
    title: str,
    url: str,
    score: int,
    provider: str,
    family: str,
) -> SourceSearchCandidate:
    return SourceSearchCandidate(
        title=title,
        url=normalize_url(url),
        score=score,
        site_name=str(site["name"]),
        site_domain=str(site["domain"]),
        provider=provider,
        family=family,
    )


def extract_search_result_title(anchor: BeautifulSoup, url: str) -> str:
    texts = [
        anchor.get_text(" ", strip=True),
        anchor.get("title"),
        anchor.get("aria-label"),
    ]
    image = anchor.find("img")
    if image is not None:
        texts.extend([image.get("alt"), image.get("title")])

    for value in texts:
        cleaned = clean_search_title(str(value or ""))
        if cleaned:
            return cleaned
    return title_from_url(url)


def clean_search_title(value: str) -> str:
    cleaned = " ".join(str(value or "").strip().split())
    if not cleaned:
        return ""
    cleaned = re.sub(r"^read\s+", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+(?:manga|manhwa|manhua|webtoon)\s+online.*$", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s+\|\s+.*$", "", cleaned)
    cleaned = re.sub(r"\s+-\s+.*$", "", cleaned)
    cleaned = cleaned.strip(" -|")
    return cleaned


def search_candidate_score(query: str, title: str, url: str) -> int:
    target = normalize_search_phrase(query)
    title_phrase = normalize_search_phrase(title)
    url_phrase = normalize_search_phrase(title_from_url(url))
    all_tokens = set(search_tokens(f"{title_phrase} {url_phrase}"))
    query_tokens = search_tokens(target)
    overlap = sum(1 for token in query_tokens if token in all_tokens)

    score = 0
    if title_phrase == target or url_phrase == target:
        score += 220
    if title_phrase.startswith(target) or url_phrase.startswith(target):
        score += 120
    if target in title_phrase or target in url_phrase:
        score += 80
    score += overlap * 26
    if overlap == 0 and target not in title_phrase and target not in url_phrase:
        return 0
    return max(score, 0)


def normalize_search_phrase(value: str) -> str:
    return " ".join(str(value or "").strip().lower().split())


def search_tokens(value: str) -> list[str]:
    return [token for token in re.split(r"[^a-z0-9]+", normalize_search_phrase(value)) if token]


def series_slug_tokens(url: str) -> set[str]:
    parsed = urlparse(normalize_url(url))
    parts = [part for part in parsed.path.split("/") if part]
    if not parts:
        return set()

    candidate = parts[-1]
    if "manga" in parts and len(parts) >= 2 and looks_like_wordpress_chapter_segment(parts[-1]):
        candidate = parts[-2]

    candidate = re.sub(r"(?:[-_])chapter[-_ ]*\d.*$", "", candidate, flags=re.IGNORECASE)
    candidate = re.sub(r"(?:[-_])ch[-_ ]*\d.*$", "", candidate, flags=re.IGNORECASE)
    return {token for token in re.split(r"[^a-z0-9]+", candidate.lower()) if token}


def today_book_slug(url: str) -> str:
    parts = [part for part in urlparse(normalize_url(url)).path.split("/") if part]
    if len(parts) >= 2 and parts[0].lower() == "book":
        return parts[1].lower()
    return ""
