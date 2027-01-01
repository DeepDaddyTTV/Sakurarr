from __future__ import annotations

import asyncio
import zipfile
from pathlib import Path

import pytest
from test_reliability import JPEG, add_series, chapter, library  # noqa: F401 - library is a fixture
from test_site_limits import refusal

from app import main, scraper

SITES = {"weeb": "https://weebcentral.com", "mangack": "https://mangack.com"}


def add_queue(title: str, site: str, numbers: range, **options: object) -> int:
    series_id = add_series(title, source_url=f"{SITES[site]}/series/{title}", **options)
    rows = [chapter(n, url=f"{SITES[site]}/chapters/{title}-{n}") for n in numbers]
    main.store.upsert_chapters(series_id, rows, "pending")
    return series_id


class Traffic:
    """Pages that take a few turns of the loop, and how many chapters were read at once."""

    def __init__(self) -> None:
        self.reading: dict[str, int] = {}
        self.order: list[str] = []
        self.most_per_site = 0
        self.most = 0
        # While set, a page list is held back until this many sites are being read.
        self.hold_until = 0
        self.met = asyncio.Event()

    async def pages(self, url: str, request_delay: float = 0) -> list[dict[str, object]]:
        site = url.split("/")[2]
        self.order.append(url.split("/")[-1])
        self.reading[site] = self.reading.get(site, 0) + 1
        self.most_per_site = max(self.most_per_site, self.reading[site])
        self.most = max(self.most, sum(self.reading.values()))
        if self.hold_until and self.most >= self.hold_until:
            self.met.set()
        await (self.met.wait() if self.hold_until else asyncio.sleep(0.01))
        self.reading[site] -= 1
        return [{"url": f"{url}/1.jpg"}]


@pytest.fixture
def traffic(library: Path, monkeypatch: pytest.MonkeyPatch) -> Traffic:  # noqa: F811
    watch = Traffic()
    monkeypatch.setattr(scraper, "discover_page_images", watch.pages)
    return watch


def download(*series_ids: int) -> None:
    async def run() -> None:
        async with asyncio.timeout(20):
            await asyncio.gather(*(main.downloader.download_pending(item) for item in series_ids))

    asyncio.run(run())


def statuses(series_id: int) -> set[str]:
    return {item["status"] for item in main.store.list_chapters(series_id)}


def test_sites_download_side_by_side_with_one_chapter_each(traffic: Traffic) -> None:
    series = [add_queue(title, site, range(1, 5)) for title, site in (("A", "weeb"), ("B", "weeb"), ("C", "mangack"))]
    traffic.hold_until = 2
    download(*series)
    assert traffic.most == 2
    assert traffic.most_per_site == 1
    assert [statuses(item) for item in series] == [{"downloaded"}] * 3
    # Series on the same site still take turns.
    assert [name[0] for name in traffic.order if name[0] != "C"] == list("ABABABAB")


def test_one_series_never_downloads_twice_at_once(traffic: Traffic) -> None:
    series_id = add_queue("A", "weeb", range(1, 4))
    rows = [chapter(n, url=f"{SITES['mangack']}/chapters/A-{n}") for n in range(4, 7)]
    main.store.upsert_chapters(series_id, rows, "pending")
    main.store.update_series(series_id, {**main.store.get_series(series_id), "backup_source_urls": [f"{SITES['mangack']}/manga/A"]})
    download(series_id, series_id)
    assert traffic.most == 1
    assert statuses(series_id) == {"downloaded"}


def test_same_file_name_from_two_sites_is_not_overwritten(traffic: Traffic, library: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    async def page(url: str, **_: object) -> tuple[bytes, str]:
        return JPEG + url.encode(), "image/jpeg"

    monkeypatch.setattr(scraper, "fetch_bytes", page)
    options = {"folder": "Shared", "naming_format": "{ChapterTitle}"}
    first, second = add_queue("A", "weeb", range(1, 7), **options), add_queue("B", "mangack", range(1, 7), **options)
    download(first, second)
    saved = [item for series_id in (first, second) for item in main.store.list_chapters(series_id)]
    assert {item["status"] for item in saved} == {"downloaded"}
    assert len({item["cbz_path"] for item in saved}) == 12
    for item in saved:
        with zipfile.ZipFile(item["cbz_path"]) as archive:
            assert item["source_url"].encode() in archive.read("001.jpg")
    assert not list(library.rglob("*.tmp"))


def test_refusal_pauses_only_its_own_site(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:  # noqa: F811
    async def pages(url: str, request_delay: float = 0) -> list[dict[str, object]]:
        if "weebcentral" in url:
            raise refusal("3600")
        await asyncio.sleep(0.01)
        return [{"url": url}]

    monkeypatch.setattr(scraper, "discover_page_images", pages)
    refused, other = add_queue("A", "weeb", range(1, 3)), add_queue("B", "mangack", range(1, 4))

    async def run() -> None:
        waiting = asyncio.ensure_future(main.downloader.download_pending(refused))
        await asyncio.wait_for(main.downloader.download_pending(other), 20)
        waiting.cancel()

    asyncio.run(run())
    assert statuses(other) == {"downloaded"}
    assert statuses(refused) == {"pending"}
    assert set(main.downloader.site_limits.paused()) == {"weebcentral.com"}


def test_reset_of_one_series_leaves_the_other_download_alone(traffic: Traffic) -> None:
    first, second = add_queue("A", "weeb", range(1, 4)), add_queue("B", "mangack", range(1, 4))

    traffic.hold_until = 2

    async def run() -> None:
        both = asyncio.gather(*(main.downloader.download_pending(item) for item in (first, second)))
        await asyncio.wait_for(traffic.met.wait(), 20)
        main.downloader.request_cancel(first)
        await asyncio.wait_for(both, 20)

    asyncio.run(run())
    assert statuses(first) == {"pending"}
    assert statuses(second) == {"downloaded"}
