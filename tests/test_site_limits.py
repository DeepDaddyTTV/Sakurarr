from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from email.utils import format_datetime

import httpx
import pytest
from test_reliability import add_series, chapter, library, request  # noqa: F401 - library is a fixture

from app import downloader, health, main, scraper, site_limits

ATSU = "https://atsu.moe/read/M/{}"


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0
        self.naps: list[float] = []


@pytest.fixture
def clock(monkeypatch: pytest.MonkeyPatch) -> Clock:
    """Time that passes only when a queue waits."""
    fake = Clock()
    real_sleep = asyncio.sleep

    async def sleep(seconds: float) -> None:
        if seconds:
            fake.now += seconds
            fake.naps.append(seconds)
        await real_sleep(0)

    monkeypatch.setattr(site_limits, "monotonic", lambda: fake.now)
    monkeypatch.setattr(downloader.asyncio, "sleep", sleep)
    return fake


def refusal(retry_after: str | None = None) -> httpx.HTTPStatusError:
    headers = {"Retry-After": retry_after} if retry_after else {}
    request = httpx.Request("GET", "https://atsu.moe/api/read/chapter")
    return httpx.HTTPStatusError("429", request=request, response=httpx.Response(429, headers=headers, request=request))


def add_queue(title: str, count: int, url: str = ATSU) -> int:
    series_id = add_series(title, source_url="https://atsu.moe/manga/M" if url == ATSU else "https://weebcentral.com/series/A")
    main.store.upsert_chapters(series_id, [chapter(n, url=url.format(f"{title}{n}")) for n in range(1, count + 1)], "pending")
    return series_id


def serve(monkeypatch: pytest.MonkeyPatch, clock: Clock, refusals: list[httpx.HTTPStatusError]) -> list[tuple[str, float]]:
    """Refuse the first Atsumaru requests, then answer. Returns the requests with their times."""
    asked: list[tuple[str, float]] = []

    async def pages(url: str, request_delay: float = 0) -> list[dict[str, object]]:
        asked.append((url, clock.now))
        if "atsu.moe" in url and refusals:
            raise refusals.pop(0)
        return [{"url": url}]

    monkeypatch.setattr(scraper, "discover_page_images", pages)
    return asked


def statuses(series_id: int) -> list[str]:
    return [item["status"] for item in main.store.list_chapters(series_id)]


def test_refused_chapters_stay_queued_and_download_after_the_pause(library, monkeypatch, clock) -> None:  # noqa: F811
    asked = serve(monkeypatch, clock, [refusal("600")])
    series_id = add_queue("A", 3)
    asyncio.run(main.downloader.download_pending(series_id))
    assert statuses(series_id) == ["downloaded"] * 3
    assert len(asked) == 4
    assert asked[1][0] == asked[0][0]
    assert asked[1][1] - asked[0][1] == pytest.approx(600)
    assert not main.downloader.site_limits.paused()


def test_pause_grows_and_tries_one_chapter_each_time(library, monkeypatch, clock) -> None:  # noqa: F811
    asked = serve(monkeypatch, clock, [refusal(), refusal("60"), refusal()])
    first, second = add_queue("A", 2), add_queue("B", 2)

    async def run() -> None:
        await asyncio.gather(*(main.downloader.download_pending(item) for item in (first, second)))

    asyncio.run(run())
    gaps = [later[1] - earlier[1] for earlier, later in zip(asked, asked[1:4])]
    # Two queues share the fake clock, so each may look up to one nap late.
    assert gaps == [pytest.approx(wanted, abs=60) for wanted in (900, 1800, 3600)]
    assert statuses(first) + statuses(second) == ["downloaded"] * 4


def test_other_sites_continue_while_one_is_paused(library, monkeypatch, clock) -> None:  # noqa: F811
    asked = serve(monkeypatch, clock, [refusal("3600")])
    paused, other = add_queue("A", 1), add_queue("B", 3, "https://weebcentral.com/chapters/{}")

    async def run() -> None:
        await asyncio.gather(main.downloader.download_pending(paused), main.downloader.download_pending(other))

    asyncio.run(run())
    # The other site starts during the pause. The fake clock may run out while its files are saved.
    assert [("atsu.moe" in url) for url, _ in asked[:2]] == [True, False]
    assert asked[1][1] < asked[0][1] + 3600
    atsu = [when for url, when in asked if "atsu.moe" in url]
    assert len(atsu) == 2 and atsu[1] - atsu[0] >= 3600
    assert statuses(paused) + statuses(other) == ["downloaded"] * 4


def test_refused_page_image_also_pauses(library, monkeypatch, clock) -> None:  # noqa: F811
    serve(monkeypatch, clock, [])
    errors = [refusal("120")]

    async def page(url: str, **_: object) -> tuple[bytes, str]:
        if errors:
            raise errors.pop()
        return b"\xff\xd8\xff\xe0", "image/jpeg"

    monkeypatch.setattr(scraper, "fetch_bytes", page)
    series_id = add_queue("A", 1)
    asyncio.run(main.downloader.download_pending(series_id))
    assert statuses(series_id) == ["downloaded"]
    assert sum(clock.naps) == pytest.approx(120)


def test_second_queue_for_a_waiting_series_does_not_pile_up(library, clock) -> None:  # noqa: F811
    series_id = add_queue("A", 1)
    main.downloader.site_limits.refused("atsu.moe", 600)
    main.downloader._waiting_series.add(series_id)
    asyncio.run(main.downloader.download_pending(series_id))
    assert not clock.naps
    assert statuses(series_id) == ["pending"]


def test_chapter_removed_while_refused_leaves_the_queue(library, monkeypatch, clock) -> None:  # noqa: F811
    series_id = add_queue("A", 1)

    async def pages(url: str, request_delay: float = 0) -> list[dict[str, object]]:
        [row] = main.store.list_chapters(series_id)
        main.downloader.remove_chapter(row)
        raise refusal()

    monkeypatch.setattr(scraper, "discover_page_images", pages)
    asyncio.run(main.downloader.download_pending(series_id))
    assert statuses(series_id) == ["skipped"]


def test_long_atsumaru_queue_slows_down(library, monkeypatch, clock) -> None:  # noqa: F811
    main.downloader.site_limits = site_limits.SiteLimits({"atsu.moe": (3, 240)})
    asked = serve(monkeypatch, clock, [])
    asyncio.run(main.downloader.download_pending(add_queue("A", 5)))
    times = [when - asked[0][1] for _, when in asked]
    assert times == pytest.approx([0, 0, 0, 240, 480])


def test_retry_after_forms() -> None:
    assert site_limits.requested_wait(refusal("90")) == 90
    assert site_limits.requested_wait(refusal("soon")) is None
    assert site_limits.requested_wait(refusal()) is None
    later = format_datetime(datetime.now(timezone.utc) + timedelta(minutes=10), usegmt=True)
    assert site_limits.requested_wait(refusal(later)) == pytest.approx(600, abs=5)


def test_paused_site_is_shown_as_a_problem() -> None:
    [found] = health.site_problems({"atsu.moe": 1800})
    assert found["title"] == "Downloads from atsu.moe are paused"
    assert "30 minutes" in found["detail"]


def test_restart_keeps_the_pause_and_the_count(clock) -> None:  # noqa: F811
    saved: list[str] = []
    before = site_limits.SiteLimits({"atsu.moe": (2, 240)}, save=saved.append)
    before.chapter_started("atsu.moe")
    before.chapter_started("atsu.moe")
    before.refused("atsu.moe", None)
    clock.now += 60
    after = site_limits.SiteLimits({"atsu.moe": (2, 240)}, saved=saved[-1])
    # Real time barely passed, so the pause is as long as when it was saved.
    assert after.paused()["atsu.moe"] == pytest.approx(900, abs=5)
    assert after.refused("atsu.moe", None) == 1800
    after.answered("atsu.moe")
    assert after.wait_for("atsu.moe") == pytest.approx(240, abs=5)


@pytest.mark.parametrize("saved", ["", "{", "[]", '{"paused_until": {"a": "x"}, "refusals": {}, "started": {}}'])
def test_unreadable_saved_waits_are_ignored(saved: str) -> None:
    assert site_limits.SiteLimits(saved=saved).paused() == {}


def test_series_page_says_which_chapters_wait(library) -> None:  # noqa: F811
    paused, spaced = add_queue("A", 17), add_queue("B", 1, "https://weebcentral.com/chapters/{}")
    limits = main.downloader.site_limits
    limits.refused("atsu.moe", None)
    limits.refused("atsu.moe", None)
    answer = request("GET", f"/api/series/{paused}/waits").json()
    [site] = answer["sites"]
    assert (site["paused"], site["refusals"], site["count"], site["next"]) == (True, 2, 17, "30 minutes")
    texts = [item["text"] for item in answer["chapters"].values()]
    assert texts[:15] == ["Next try in 30 minutes"] * 15
    assert texts[15:] == ["Starts in 45 minutes", "Starts in 60 minutes"]
    assert request("GET", f"/api/series/{spaced}/waits").json() == {"sites": [], "chapters": {}}


def test_queueing_several_times_gives_no_extra_turns(library, monkeypatch, clock) -> None:  # noqa: F811
    asked = serve(monkeypatch, clock, [])
    other = "https://weebcentral.com/chapters/{}"
    often, once = add_queue("A", 4, other), add_queue("B", 4, other)

    async def run() -> None:
        await asyncio.gather(*(main.downloader.download_pending(item) for item in (often, often, often, once)))

    asyncio.run(run())
    assert [url.split("/")[-1][0] for url, _ in asked] == list("ABABABAB")


def test_chapter_retried_while_its_queue_runs_is_downloaded(library, monkeypatch, clock) -> None:  # noqa: F811
    series_id = add_queue("A", 2, "https://weebcentral.com/chapters/{}")
    asked: list[str] = []

    async def pages(url: str, request_delay: float = 0) -> list[dict[str, object]]:
        asked.append(url[-2:])
        if asked == ["A2"]:
            raise ValueError("broken")
        if asked == ["A2", "A1"]:
            [failed] = [item for item in main.store.list_chapters(series_id) if item["status"] == "failed"]
            main.store.mark_chapter_pending(failed["id"])
            await main.downloader.download_pending(series_id)
        return [{"url": url}]

    monkeypatch.setattr(scraper, "discover_page_images", pages)
    asyncio.run(main.downloader.download_pending(series_id))
    assert asked == ["A2", "A1", "A2"]
    assert statuses(series_id) == ["downloaded"] * 2


def test_new_request_starts_at_once_while_the_queue_waits(library, monkeypatch, clock) -> None:  # noqa: F811
    asked = serve(monkeypatch, clock, [refusal("3600")])
    series_id = add_queue("A", 1)

    async def run() -> None:
        first = asyncio.ensure_future(main.downloader.download_pending(series_id))
        while not clock.naps:
            await asyncio.sleep(0)
        main.store.upsert_chapters(series_id, [chapter(9, url="https://weebcentral.com/chapters/9")], "pending")
        await main.downloader.download_pending(series_id)
        await first

    asyncio.run(run())
    assert statuses(series_id) == ["downloaded"] * 2
    assert asked[1][0].endswith("/9")
    assert not main.downloader._running_queues
