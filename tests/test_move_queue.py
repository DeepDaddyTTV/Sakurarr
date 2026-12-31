from __future__ import annotations

import pytest
from test_bulk_source import BULK, MAIN, add_queue, download, names, queue_more, use_sites
from test_reliability import add_series, library, request  # noqa: F401 - library is a fixture
from test_site_limits import clock, refusal  # noqa: F401 - clock is a fixture

from app import main, scraper, source_compare

OTHER = "mangack.com"


@pytest.fixture
def no_downloads(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    """Collects the series whose queue is started, without downloading."""
    started: list[int] = []
    monkeypatch.setattr(main, "schedule_download", started.append)
    return started


def queue_ids(series_id: int) -> list[int]:
    return [int(item["id"]) for item in main.store.pending_chapters(series_id)]


def move(series_id: int, url: str = BULK, **options: object) -> dict:
    moves = [{"series_id": series_id, "url": url, "chapter_ids": queue_ids(series_id)}]
    return request("POST", "/api/queue/move", json={"moves": moves, **options}).json()


def small_queue(count: int = 4) -> int:
    series_id = add_series(source_url=MAIN, backup_source_urls=[BULK])
    queue_more(series_id, range(1, count + 1))
    return series_id


def sites(series_id: int) -> dict[str, str]:
    return {item["chapter_key"]: main.downloader.download_site(item)[0] for item in main.store.pending_chapters(series_id)}


def test_moves_only_equal_numbers_and_downloads_them_there(library, monkeypatch, clock, no_downloads) -> None:  # noqa: F811
    asked = use_sites(monkeypatch, clock, ["001", 2, "S2-3"])
    series_id = small_queue()
    check = {"series_id": series_id, "url": BULK, "chapter_ids": queue_ids(series_id)}
    assert request("POST", "/api/queue/source-check", json=check).json() == {
        "waiting": 4, "found": 2, "lacking": "chapters 3 and 4",
    }
    assert move(series_id) == {"moved": 2, "removed": 0, "problems": []}
    assert sites(series_id) == {"1": OTHER, "2": OTHER, "3": "weebcentral.com", "4": "weebcentral.com"}
    assert no_downloads == [series_id]
    download(series_id)
    assert names(asked) == ["bulk 001", "bulk 2", "main 3", "main 4"]
    chapters = main.store.list_chapters(series_id)
    assert {item["status"] for item in chapters} == {"downloaded"}
    assert not any(item["moved_url"] for item in chapters)
    assert all(item["source_url"].startswith("https://weebcentral.com") for item in chapters)


def test_can_remove_the_chapters_the_other_site_lacks(library, monkeypatch, clock, no_downloads) -> None:  # noqa: F811
    use_sites(monkeypatch, clock, [1, 2])
    series_id = small_queue()
    assert move(series_id, remove_rest=True) == {"moved": 2, "removed": 2, "problems": []}
    assert set(sites(series_id)) == {"1", "2"}


def test_unreadable_list_changes_nothing(library, monkeypatch, clock, no_downloads) -> None:  # noqa: F811
    use_sites(monkeypatch, clock, [1, 2], listing_errors=[ValueError("gone")])
    series_id = small_queue()
    answer = move(series_id, remove_rest=True)
    assert (answer["moved"], answer["removed"]) == (0, 0)
    assert answer["problems"] == ["Example: Its chapter list could not be read."]
    assert len(queue_ids(series_id)) == 4 and no_downloads == []


def test_refusing_site_is_paused_and_not_asked_again(library, monkeypatch, clock, no_downloads) -> None:  # noqa: F811
    use_sites(monkeypatch, clock, [1, 2], listing_errors=[refusal("600")])
    series_id = small_queue()
    assert "refusing requests" in move(series_id)["problems"][0]
    assert OTHER in main.downloader.site_limits.paused()
    assert "refusing requests" in move(series_id)["problems"][0]


def test_moving_back_from_the_bulk_source_wins_over_it(library, monkeypatch, clock, no_downloads) -> None:  # noqa: F811
    asked = use_sites(monkeypatch, clock, range(1, 8))
    series_id = add_queue(7)
    series = main.store.get_series(series_id)
    main.downloader._plan_bulk_download(series, main.store.pending_chapters(series_id))
    assert set(sites(series_id).values()) == {OTHER}

    async def main_list(url: str, **_: object):
        return url, [{"url": f"{MAIN}/{number}", "chapter_key": str(number)} for number in range(1, 8)]

    listed = scraper.discover_chapters
    monkeypatch.setattr(scraper, "discover_chapters", main_list)
    assert move(series_id, MAIN)["moved"] == 7
    monkeypatch.setattr(scraper, "discover_chapters", listed)
    assert set(sites(series_id).values()) == {"weebcentral.com"}
    download(series_id)
    assert {name.split()[0] for name in names(asked)} == {"main"}


def test_failed_or_removed_chapter_forgets_the_move(library, monkeypatch, clock, no_downloads) -> None:  # noqa: F811
    use_sites(monkeypatch, clock, range(1, 5), broken={"bulk 1"})
    series_id = small_queue()
    move(series_id)
    four = next(item["id"] for item in main.store.pending_chapters(series_id) if item["chapter_key"] == "4")
    main.store.remove_from_queue(four)
    download(series_id)
    chapters = {item["chapter_key"]: item for item in main.store.list_chapters(series_id)}
    assert (chapters["1"]["status"], chapters["4"]["status"]) == ("failed", "skipped")
    assert not chapters["1"]["moved_url"] and not chapters["4"]["moved_url"]


def test_new_site_becomes_a_backup_source(library, monkeypatch, clock, no_downloads) -> None:  # noqa: F811
    use_sites(monkeypatch, clock, [1, 2])
    series_id = add_series(source_url=MAIN)
    queue_more(series_id, [1, 2])
    assert move(series_id)["moved"] == 2
    assert main.store.get_series(series_id)["backup_source_urls"] == [BULK]
    move(series_id)
    assert main.store.get_series(series_id)["backup_source_urls"] == [BULK]
    assert request("POST", "/api/queue/move", json={"moves": [{"series_id": series_id, "url": "https://unknown.example/a", "chapter_ids": [1]}]}).status_code == 422


def test_finds_a_series_on_one_site(library, monkeypatch) -> None:  # noqa: F811
    asked = []

    async def search(query: str, *, provider: str, family: str, site: dict):
        asked.append(site["domain"])
        return [scraper.SourceSearchCandidate(title="Example", url=BULK, score=1, provider=provider, family=family, site_name=site["name"], site_domain=site["domain"])]

    monkeypatch.setattr(source_compare.scraper, "search_supported_site", search)
    series_id = add_series(source_url=MAIN)
    found = request("POST", f"/api/series/{series_id}/find-source", json={"site": OTHER}).json()["source"]
    assert found["url"] == BULK and asked == [OTHER]


def test_queue_filter_counts_and_the_rest_past_the_limit(library, monkeypatch, clock, no_downloads) -> None:  # noqa: F811
    use_sites(monkeypatch, clock, range(1, 13))
    series_id = small_queue(15)
    move(series_id)
    queue = request("GET", "/api/queue?limit=10").json()
    assert queue["sites"] == [{"site": OTHER, "count": 12}, {"site": "weebcentral.com", "count": 3}]
    assert (len(queue["pending"]), len(queue["more_pending"]), queue["pending_count"]) == (10, 5, 15)
    assert {item["download_site"]: item["source_kind"] for item in queue["pending"]} == {OTHER: "backup", "weebcentral.com": "main"}
    queue = request("GET", "/api/queue?site=weebcentral.com").json()
    assert [item["chapter_key"] for item in queue["pending"]] == ["15", "14", "13"]
    assert sum(item["count"] for item in queue["sites"]) == 15
