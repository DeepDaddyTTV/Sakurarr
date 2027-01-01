from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Any

import pytest

from app import auto_releases, main, releases as releases_module
from app.release_clients import ClientDownload, ServiceError
from app.volume_lists import VolumeList
from test_releases import FakeClient, by_key, client, comic, library, make_series, numbered, request, result, settle, until, use_results  # noqa: F401

V1 = "Example v01 (Digital)"
V12 = "Example v01-02 (Digital)"


@pytest.fixture
def auto(client: FakeClient, monkeypatch: pytest.MonkeyPatch) -> FakeClient:  # noqa: F811
    """Volumes of 4 chapters, and a series that misses 10."""

    async def volumes(_: object) -> VolumeList:
        return VolumeList(volumes={str(volume): [str(volume * 4 - 3 + step) for step in range(4)] for volume in range(1, 6)})

    async def save_folder() -> str:
        return str(client.folder)

    monkeypatch.setattr(main.releases.volume_lists, "get", volumes)
    client.save_folder = save_folder
    main.store.set_setting("release_search", "backlogs")
    use_results(monkeypatch, [result(V12)])
    return client


def messages(series_id: int) -> list[str]:
    return [item["message"] for item in main.store.list_events(series_id=series_id)]


def press_download_missing(series_id: int) -> None:
    async def work() -> None:
        await main.download_missing(series_id)
        await until(lambda: not main.store.pending_chapters(series_id) and all(item["status"] != "downloading" for item in by_key(series_id).values()))

    asyncio.run(work())


def look(series_id: int, *, asked: bool = False) -> None:
    async def work() -> None:
        await main.auto_releases.look_for(series_id, asked=asked)

    asyncio.run(work())


def grabbed() -> list[str]:
    return [item["title"] for item in main.store.list_releases()]


def test_it_is_off_until_it_is_chosen(auto: FakeClient) -> None:
    main.store.set_setting("release_search", "")
    press_download_missing(series_id := make_series(10))
    assert auto.added == [] and by_key(series_id)["1"]["status"] == "downloaded"
    settings = request("POST", "/api/settings", json={"release_search": "failed", "release_most_gb": "25"}).json()
    assert (settings["release_search"], settings["release_most_gb"]) == ("failed", "25")


def test_a_release_goes_before_the_sites(auto: FakeClient) -> None:
    series_id = make_series(10)
    press_download_missing(series_id)
    chapters = by_key(series_id)
    assert auto.added == [V12]
    assert [chapters[str(key)]["status"] for key in range(1, 11)] == ["skipped"] * 8 + ["downloaded"] * 2
    assert f"Downloaded by itself: {V12}. It fills 8 of 10 missing chapters." in messages(series_id)


def test_the_sites_start_when_a_search_takes_too_long(auto: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auto_releases, "MOST_WAIT_SECONDS", 0.02)

    async def search(_: object, query: str) -> list[dict[str, Any]]:
        await asyncio.sleep(60)
        return []

    monkeypatch.setattr(releases_module.Prowlarr, "search", search)
    press_download_missing(series_id := make_series(10))
    assert {item["status"] for item in by_key(series_id).values()} == {"downloaded"}


@pytest.mark.parametrize(
    "release",
    [
        result(V12, seeders=1),
        result(V12, seeders=None),
        result(V12, size=11 * 1024**3),
        result("Example Omnibus 1 (Digital)"),
        result("Example v01-02 French"),
        # Volume 9 is on no list.
        result("Example v01-09 (Digital)"),
    ],
)
def test_what_is_not_certain_waits_for_the_person(release: dict[str, Any], auto: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    use_results(monkeypatch, [release])
    series_id = make_series(10)
    look(series_id)
    assert auto.added == []
    assert main.store.get_series(series_id)["releases_to_check"] == {"count": 1, "chapters": 10}
    assert messages(series_id)[0].startswith("Found 1 release, but it is not certain. The chapters come from ")
    request("POST", f"/api/series/{series_id}/releases/search", json={})
    assert main.store.get_series(series_id)["releases_to_check"] is None


def test_releases_that_bring_little_or_cannot_be_used_are_passed_over(auto: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    use_results(monkeypatch, [result(V1), result("Example v01-02 PDF"), result("Another Story v01-02"), result("Example Two v01-02")])
    series_id = make_series(10)
    look(series_id)
    assert auto.added == [] and main.store.get_series(series_id)["releases_to_check"] is None
    assert messages(series_id)[0] == "No fitting releases found. Sakurarr looks again in a week."


def test_releases_that_are_mostly_known_are_passed_over(auto: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    use_results(monkeypatch, [result("Example v01-05 (Digital)")])
    series_id = make_series(20)
    main.store.set_chapters_monitored([by_key(series_id)[str(key)]["id"] for key in range(1, 14)], False)
    look(series_id)
    assert auto.added == []
    main.store.set_chapters_monitored([by_key(series_id)[str(key)]["id"] for key in range(1, 5)], True)
    look(series_id)
    assert auto.added == []  # Searched less than a week ago.
    look(series_id, asked=True)
    assert auto.added == []  # And less than ten minutes ago.
    main.store._conn.execute("UPDATE series SET releases_searched_at = '2026-01-01T00:00:00+00:00'")
    look(series_id)
    assert auto.added == ["Example v01-05 (Digital)"]


def test_a_backlog_can_take_several_releases(auto: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    use_results(monkeypatch, [result("Example v03-04"), result("Example v02-03", seeders=2), result(V12)])
    look(make_series(20))
    assert sorted(auto.added) == [V12, "Example v03-04"]


def test_the_release_that_fills_the_most_wins(auto: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    use_results(monkeypatch, [result("Example v03-04"), result("Example v01-04 (older)", seeders=2), result(V12)])
    look(make_series(20))
    assert auto.added == ["Example v01-04 (older)"]


@pytest.mark.parametrize("change", [{"enabled": False}, {"release_search": "never"}, {"count": 5}])
def test_series_that_are_never_searched(change: dict[str, Any], auto: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    asked = []

    async def search(_: object, query: str) -> list[dict[str, Any]]:
        asked.append(query)
        return [result(V12)]

    monkeypatch.setattr(releases_module.Prowlarr, "search", search)
    values = {"count": 10, **change}
    series_id = make_series(**values)
    look(series_id, asked=True)
    asyncio.run(main.auto_releases.look_at_new())
    assert asked == [] and auto.added == []


def test_chapters_a_person_took_out_are_not_brought_back(auto: FakeClient) -> None:
    series_id = make_series(10)
    main.store.mark_missing_pending(series_id)
    for item in main.store.pending_chapters(series_id)[:6]:
        main.store.remove_from_queue(int(item["id"]))
    look(series_id)
    assert auto.added == []


def test_new_releases_are_asked_for_once_for_all_series(auto: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    asked = []

    async def search(_: object, query: str) -> list[dict[str, Any]]:
        asked.append(query)
        return [result(V12), result("Other Tale v01-02")]

    monkeypatch.setattr(releases_module.Prowlarr, "search", search)
    make_series(10)
    make_series(10, "Other Tale", source_url="https://mangack.com/manga/tale")
    make_series(10, "Third", source_url="https://mangack.com/manga/third")
    asyncio.run(main.auto_releases.look_at_new())
    assert asked == [""] and sorted(grabbed()) == [V12, "Other Tale v01-02"]


def test_only_what_the_sites_cannot_deliver(auto: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    main.store.set_setting("release_search", "failed")
    use_results(monkeypatch, [result(V12), result(V1, seeders=50)])
    series_id = make_series(10)

    async def work() -> None:
        main.store.mark_missing_pending(series_id)
        main.store.set_chapter_status(int(by_key(series_id)["3"]["id"]), "failed", error="Page 4 is missing.")
        await main.download_queue(series_id)

    asyncio.run(work())
    chapters = by_key(series_id)
    assert auto.added == [V1]
    assert [key for key, item in chapters.items() if item["status"] != "downloaded"] == ["3"]


def test_a_failed_download_goes_back_to_the_sites_and_is_not_tried_again(auto: FakeClient) -> None:
    series_id = make_series(10)
    auto.look_at = ClientDownload("failed", 0.2, "SABnzbd says: not enough articles.")

    async def work() -> None:
        await main.auto_releases.look_for(series_id)
        await settle()

    asyncio.run(work())
    assert [by_key(series_id)[str(key)]["status"] for key in range(1, 9)] == ["downloaded"] * 8
    assert main.store.list_releases() == [] and auto.removed == ["id-1"]
    assert main.store.refused_releases(series_id) == {V12.casefold()}


def test_standing_still_for_a_day_counts_over_restarts(auto: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    series_id = make_series(10)
    clock = [0.0]
    monkeypatch.setattr(releases_module, "monotonic", lambda: clock[0])

    async def work() -> None:
        service = main.releases
        monkeypatch.setattr(service, "wake", lambda: None)
        await main.auto_releases.look_for(series_id)
        release_id = main.store.list_releases()[0]["id"]

        async def step(seconds: float) -> dict[str, Any] | None:
            clock[0] += seconds
            await service._look(main.store.get_release(release_id))
            return main.store.get_release(release_id)

        await step(0)
        assert (await step(60))["idle_seconds"] == 60
        # Being off for a week is not the download's fault.
        service._looked_at.clear()
        await step(7 * 86400)
        assert main.store.get_release(release_id)["idle_seconds"] == 60
        auto.look_at = ClientDownload("downloading", 0.4, "Paused in qBittorrent")
        assert (await step(60))["idle_seconds"] == 0
        auto.look_at = ClientDownload("downloading", 0.4, "Waiting for seeders")
        main.store.update_release(release_id, idle_seconds=86350)
        assert await step(60) is None
        await settle()

    asyncio.run(work())
    assert by_key(series_id)["1"]["status"] == "downloaded" and auto.removed == ["id-1"]


def test_a_download_that_cannot_be_imported_stops_further_ones(auto: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    series_id = make_series(10)
    auto.look_at = ClientDownload("done", 1, "", "/elsewhere/sakurarr", ["a.cbz"])

    async def work() -> None:
        await main.auto_releases.look_for(series_id)
        await settle()
        assert main.store.list_releases()[0]["state"] == "failed"
        await main.auto_releases.look_for(other)

    other = make_series(10, "Other Tale", source_url="https://mangack.com/manga/tale")
    use_results(monkeypatch, [result(V12), result("Other Tale v01-02")])
    asyncio.run(work())
    assert auto.added == [V12] and auto.removed == []
    assert "could not be imported" in messages(other)[0]
    assert by_key(series_id)["1"]["status"] == "downloaded"


def test_nothing_is_downloaded_into_a_folder_that_cannot_be_opened(auto: FakeClient) -> None:
    async def save_folder() -> str:
        return "/no-such-folder/sakurarr"

    auto.save_folder = save_folder
    series_id = make_series(10)
    look(series_id)
    assert auto.added == [] and "cannot open /no-such-folder" in messages(series_id)[0]


def test_what_a_release_lacked_comes_from_the_sites(auto: FakeClient) -> None:
    series_id = make_series(10)
    comic(auto.folder / "Example v01.cbz", numbered(1, 4))
    auto.finish()

    async def work() -> None:
        await main.auto_releases.look_for(series_id)
        await settle()

    asyncio.run(work())
    chapters = by_key(series_id)
    assert [chapters[str(key)]["volume"] for key in range(1, 9)] == ["1"] * 4 + [None] * 4
    assert {chapters[str(key)]["status"] for key in range(1, 9)} == {"downloaded"}


def test_a_discarded_release_stays_away(auto: FakeClient) -> None:
    series_id = make_series(10)

    async def work() -> None:
        await main.auto_releases.look_for(series_id)
        await main.releases.discard(main.store.list_releases()[0]["id"])
        await settle()
        assert by_key(series_id)["1"]["status"] == "skipped"
        main.store.mark_missing_pending(series_id)
        main.store._conn.execute("UPDATE series SET releases_searched_at = NULL")
        await main.auto_releases.look_for(series_id)

    asyncio.run(work())
    assert auto.added == [V12]


def test_trouble_with_prowlarr_does_not_hold_up_the_sites(auto: FakeClient, monkeypatch: pytest.MonkeyPatch) -> None:
    async def search(_: object, query: str) -> list[dict[str, Any]]:
        raise ServiceError("Prowlarr cannot be reached at this address.")

    monkeypatch.setattr(releases_module.Prowlarr, "search", search)
    press_download_missing(series_id := make_series(10))
    assert by_key(series_id)["1"]["status"] == "downloaded"
    assert "Could not look for releases: Prowlarr cannot be reached at this address." in messages(series_id)
    assert main.store.get_series(series_id)["releases_searched_at"] is None


def test_the_choice_for_a_series_is_kept(auto: FakeClient, library: Path) -> None:  # noqa: F811
    series_id = make_series(10)
    series = main.store.get_series(series_id)
    base = {name: series[name] for name in ("title", "source_url", "folder")}
    assert request("PUT", f"/api/series/{series_id}", json={**base, "release_search": "never"}).json()["series"]["release_search"] == "never"
    assert request("PUT", f"/api/series/{series_id}", json=base).json()["series"]["release_search"] == "never"
    request("POST", "/api/library/import", json=request("GET", "/api/library/export").json())
    assert main.store.get_series(series_id)["release_search"] == "never"


def test_a_note_goes_when_the_series_is_never_searched_again(auto: FakeClient, library: Path) -> None:  # noqa: F811
    series_id = make_series(20)
    main.store.save_release_search(series_id, {"count": 1, "chapters": 20})
    series = main.store.get_series(series_id)
    change = {key: series[key] for key in ("title", "source_url", "folder", "check_interval_minutes")}
    answer = request("PUT", f"/api/series/{series_id}", json={**change, "release_search": "never"})
    assert answer.status_code == 200
    assert not main.store.get_series(series_id)["releases_to_check"]


def test_history_names_an_automatic_download_once(auto: FakeClient) -> None:
    series_id = make_series(20)
    look(series_id)
    assert len([text for text in messages(series_id) if V12 in text]) == 1
