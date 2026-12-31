from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import httpx
import pytest
from test_reliability import add_series, chapter, library, request  # noqa: F401 - library is a fixture
from test_site_limits import clock, refusal  # noqa: F401 - clock is a fixture

from app import main, scraper, site_limits
from app.store import Store

MAIN = "https://weebcentral.com/series/A"
BULK = "https://mangack.com/manga/a"


def use_sites(monkeypatch: pytest.MonkeyPatch, clock, bulk_numbers, broken=(), listing_errors=()) -> list[tuple[str, float]]:  # noqa: F811
    """Fake both sites. Returns the chapters asked for, as "bulk 3" or "main 3", with their times."""
    asked: list[tuple[str, float]] = []
    errors = list(listing_errors)

    async def discover(url: str, **_: object) -> tuple[str, list[dict[str, object]]]:
        if errors:
            raise errors.pop(0)
        return url, [chapter(number, url=f"{BULK}/{number}") for number in bulk_numbers]

    async def pages(url: str, request_delay: float = 0) -> list[dict[str, object]]:
        name = f"{'bulk' if url.startswith(BULK) else 'main'} {url.rsplit('/', 1)[1]}"
        asked.append((name, clock.now))
        if name in broken:
            raise ValueError("404 Not Found")
        return [{"url": url}]

    monkeypatch.setattr(scraper, "discover_chapters", discover)
    monkeypatch.setattr(scraper, "discover_page_images", pages)
    return asked


def add_queue(count: int, first: int = 1) -> int:
    series_id = add_series(source_url=MAIN, backup_source_urls=[BULK], bulk_source_url=BULK)
    queue_more(series_id, range(first, first + count))
    return series_id


def queue_more(series_id: int, numbers) -> None:
    main.store.upsert_chapters(series_id, [chapter(number) for number in numbers], "pending")


def download(series_id: int) -> None:
    asyncio.run(main.downloader.download_pending(series_id))


def names(asked) -> list[str]:
    return sorted(name for name, _ in asked)


def test_big_queue_uses_the_bulk_source_for_the_same_numbers(library, monkeypatch, clock) -> None:  # noqa: F811
    asked = use_sites(monkeypatch, clock, ["001", 2, 3, 4, 5, "S2-6"])
    series_id = add_queue(6)
    download(series_id)
    assert names(asked) == ["bulk 001", "bulk 2", "bulk 3", "bulk 4", "bulk 5", "main 6"]
    chapters = main.store.list_chapters(series_id)
    assert [item["status"] for item in chapters] == ["downloaded"] * 6
    assert all(item["source_url"].startswith("https://weebcentral.com") for item in chapters)


def test_a_few_new_chapters_use_the_main_source(library, monkeypatch, clock) -> None:  # noqa: F811
    asked = use_sites(monkeypatch, clock, range(1, 20))
    download(add_queue(5))
    assert {name.split()[0] for name in names(asked)} == {"main"}


def test_new_chapter_during_a_big_download_uses_the_main_source(library, monkeypatch, clock) -> None:  # noqa: F811
    asked = use_sites(monkeypatch, clock, range(1, 20))
    series_id = add_queue(6)
    pages = scraper.discover_page_images

    async def pages_then_new_chapter(url: str, **options: object) -> list[dict[str, object]]:
        if not asked:
            queue_more(series_id, [7])
        return await pages(url, **options)

    monkeypatch.setattr(scraper, "discover_page_images", pages_then_new_chapter)
    download(series_id)
    assert names(asked) == [*(f"bulk {number}" for number in range(1, 7)), "main 7"]


def test_chapter_the_bulk_source_cannot_deliver_comes_from_the_main_one(library, monkeypatch, clock) -> None:  # noqa: F811
    asked = use_sites(monkeypatch, clock, range(1, 7), broken={"bulk 3", "bulk 4", "main 4"})
    series_id = add_queue(6)
    download(series_id)
    assert {"bulk 3", "main 3", "bulk 4", "main 4"} <= set(names(asked))
    assert len(asked) == 8
    status = {item["chapter_key"]: item["status"] for item in main.store.list_chapters(series_id)}
    assert status == {"1": "downloaded", "2": "downloaded", "3": "downloaded", "4": "failed", "5": "downloaded", "6": "downloaded"}


def test_problem_with_the_folder_is_not_blamed_on_the_bulk_source(library, monkeypatch, clock) -> None:  # noqa: F811
    asked = use_sites(monkeypatch, clock, range(1, 7))

    def no_folder(*_: object, **__: object) -> Path:
        raise ValueError("The folder is gone.")

    monkeypatch.setattr(main.downloader, "_chapter_cbz_path", no_folder)
    series_id = add_queue(6)
    download(series_id)
    assert {name.split()[0] for name in names(asked)} == {"bulk"}
    assert {item["error"] for item in main.store.list_chapters(series_id)} == {"The folder is gone."}


def test_unreadable_bulk_source_falls_back(library, monkeypatch, clock) -> None:  # noqa: F811
    asked = use_sites(monkeypatch, clock, range(1, 7), listing_errors=[ValueError("gone")])
    download(add_queue(6))
    assert {name.split()[0] for name in names(asked)} == {"main"}


def test_bulk_source_that_refuses_its_list_is_waited_for(library, monkeypatch, clock) -> None:  # noqa: F811
    asked = use_sites(monkeypatch, clock, range(1, 7), listing_errors=[refusal("600")])
    download(add_queue(6))
    assert {name.split()[0] for name in names(asked)} == {"bulk"}
    assert sum(clock.naps) == pytest.approx(600)


def test_rate_limit_spaces_out_the_main_source_but_not_the_bulk_source(library, monkeypatch, clock) -> None:  # noqa: F811
    monkeypatch.setattr(site_limits, "FULL_SPEED", 2)
    main.downloader.site_limits.gap_everywhere = 900
    asked = use_sites(monkeypatch, clock, range(1, 7))
    download(add_queue(10))
    times = {name: when - 1000 for name, when in asked}
    assert [times[f"bulk {number}"] for number in range(1, 7)] == [0] * 6
    assert [times[f"main {number}"] for number in (10, 9, 8, 7)] == pytest.approx([0, 0, 900, 1800], abs=61)


def test_atsumaru_stays_spaced_out(clock) -> None:  # noqa: F811
    limits = site_limits.SiteLimits({"atsu.moe": (1, 300)})
    limits.chapter_started("atsu.moe")
    limits.chapter_started("weebcentral.com")
    assert limits.start_times("atsu.moe", 3) == [300, 600, 900]
    assert limits.start_times("weebcentral.com", 3) == [0, 0, 0]
    limits.gap_everywhere = 900
    assert limits.wait_for("atsu.moe") == 900
    assert limits.wait_for("atsu.moe", bulk=True) == 300
    limits.refused("atsu.moe", 3600)
    assert limits.start_times("atsu.moe", 2) == [3600, 4500]


def test_settings_turn_the_rate_limit_on_and_off(library) -> None:  # noqa: F811
    limits = main.downloader.site_limits
    saved = request("GET", "/api/settings").json()
    assert (saved["rate_limited_downloads"], saved["download_gap_minutes"]) == ("no", "5")
    request("POST", "/api/settings", json={"rate_limited_downloads": "yes", "download_gap_minutes": "30"})
    assert limits.gap_everywhere == 1800
    request("POST", "/api/settings", json={})
    assert limits.gap_everywhere == 1800
    request("POST", "/api/settings", json={"rate_limited_downloads": "no"})
    assert limits.gap_everywhere is None


def test_queue_says_when_spaced_out_chapters_start(library, clock) -> None:  # noqa: F811
    limits = main.downloader.site_limits
    limits.gap_everywhere = 300
    for _ in range(site_limits.FULL_SPEED):
        limits.chapter_started("weebcentral.com")
    add_queue(3)
    queue = request("GET", "/api/queue").json()
    assert [item["wait"] for item in queue["pending"]] == ["In 5 minutes", "In 10 minutes", "In 15 minutes"]
    [site] = queue["spaced_sites"]
    assert (site["site"], site["count"], site["next"], site["last"]) == ("weebcentral.com", 3, "5 minutes", "15 minutes")
    limits.gap_everywhere = None
    assert request("GET", "/api/queue").json()["spaced_sites"] == []


def test_match_check_counts_missing_chapters(library, monkeypatch, clock) -> None:  # noqa: F811
    use_sites(monkeypatch, clock, [1, 2, "S2-3"])
    series_id = add_queue(4)
    [last] = [item for item in main.store.list_chapters(series_id) if item["chapter_key"] == "1"]
    main.store.set_chapter_status(last["id"], "downloaded", cbz_path="/x.cbz")

    def check(url: str) -> httpx.Response:
        return request("GET", f"/api/series/{series_id}/bulk-check", params={"url": url})

    assert check(BULK).json() == {"missing": 3, "compared": 3, "found": 1}
    assert check("https://unknown.example/a").status_code == 400


def test_bulk_source_must_be_a_backup_and_survives_export(library, monkeypatch, clock) -> None:  # noqa: F811
    use_sites(monkeypatch, clock, [])
    series_id = add_series(source_url=MAIN, backup_source_urls=[BULK])
    path, base = f"/api/series/{series_id}", {"title": "Example", "source_url": MAIN, "folder": "Example"}

    def save(**changes: object) -> str | None:
        return request("PUT", path, json={**base, **changes}).json()["series"]["bulk_source_url"]

    assert save(backup_source_urls=[BULK], bulk_source_url=BULK + "/") == BULK
    assert save(backup_source_urls=[BULK]) == BULK, "older clients leave it as it is"
    snapshot = main.store.export_library_snapshot()
    main.store.import_library_snapshot(snapshot)
    assert main.store.get_series(series_id)["bulk_source_url"] == BULK
    for row in snapshot["series"]:
        del row["bulk_source_url"]
    main.store.import_library_snapshot(snapshot)
    assert main.store.get_series(series_id)["bulk_source_url"] is None
    assert save(backup_source_urls=[], bulk_source_url=BULK) is None


def test_older_database_gets_the_new_column(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    old = Store(path)
    old._conn.close()
    with sqlite3.connect(path) as raw:
        raw.execute("ALTER TABLE series DROP COLUMN bulk_source_url")
    raw.close()
    upgraded = Store(path)
    created = upgraded.create_series({"title": "A", "source_url": MAIN, "folder": "A", "check_interval_minutes": 60})
    assert created["bulk_source_url"] is None
