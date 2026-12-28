from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest

from app import catalog, health, main, scraper
from app.store import REMOVED_FROM_QUEUE, Store
from tests.test_reliability import JPEG, add_series, chapter, library, request  # noqa: F401


def use_source(monkeypatch: pytest.MonkeyPatch, *numbers: object) -> list[object]:
    listed = list(numbers)

    async def discover(url: str, **_: object) -> tuple[str, list[dict[str, object]]]:
        return url, [chapter(number) for number in listed]

    monkeypatch.setattr(scraper, "discover_chapters", discover)
    return listed


def statuses(series_id: int) -> dict[str, tuple[str, bool]]:
    return {row["chapter_key"]: (row["status"], row["monitored"]) for row in main.store.list_chapters(series_id)}


def ids(series_id: int) -> dict[str, int]:
    return {row["chapter_key"]: row["id"] for row in main.store.list_chapters(series_id)}


def scan(series_id: int, **options: object) -> None:
    asyncio.run(main.downloader.check_series(series_id, **options))


# ---------- monitoring ----------


def test_older_databases_keep_unchosen_chapters_unmonitored(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    old = Store(path)
    series_id = old.create_series(
        {"title": "A", "source_url": "https://new.example/a", "folder": "A", "check_interval_minutes": 60}
    )["id"]
    old.upsert_chapters(series_id, [chapter(1)], "skipped")
    old.upsert_chapters(series_id, [chapter(2)], "failed")
    old.record_check_finish(series_id, "All configured sources failed. old.example: gone")
    old._conn.close()
    with sqlite3.connect(path) as raw:
        raw.execute("ALTER TABLE chapters DROP COLUMN monitored")
    raw.close()

    upgraded = Store(path)
    with sqlite3.connect(tmp_path / "backups" / "app-before-2.8.0.db") as saved:
        assert saved.execute("SELECT COUNT(*) FROM chapters").fetchone() == (2,)
        assert "monitored" not in {row[1] for row in saved.execute("PRAGMA table_info(chapters)")}
    assert {row["chapter_key"]: row["monitored"] for row in upgraded.list_chapters(series_id)} == {"1": False, "2": True}
    series = upgraded.get_series(series_id)
    assert (series["wanted_count"], series["missing_count"]) == (1, 1)
    assert series["last_error"] is None, "the error came from a source that is no longer used"


def test_new_databases_need_no_backup(tmp_path: Path) -> None:
    Store(tmp_path / "app.db")
    Store(tmp_path / "app.db")
    assert not (tmp_path / "backups").exists()


def test_new_chapters_only_lists_old_ones_and_downloads_later_ones(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    listed = use_source(monkeypatch, 1, 2)
    series_id = add_series(backfill_existing=False)
    scan(series_id)
    assert statuses(series_id) == {"1": ("skipped", False), "2": ("skipped", False)}
    listed.append(3)
    scan(series_id)
    assert statuses(series_id)["3"] == ("downloaded", True)
    assert statuses(series_id)["1"] == ("skipped", False)


def test_checking_an_unmonitored_series_only_lists_new_chapters(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    listed = use_source(monkeypatch, 1)
    series_id = add_series()
    scan(series_id)
    main.store.set_series_enabled(series_id, False)
    listed.append(2)
    scan(series_id)
    assert statuses(series_id)["2"] == ("skipped", True)
    main.store.set_series_enabled(series_id, True)
    scan(series_id)
    assert statuses(series_id)["2"] == ("downloaded", True)


def test_monitoring_a_chapter_downloads_it_at_the_next_check(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    use_source(monkeypatch, 1, 2)
    series_id = add_series(backfill_existing=False)
    scan(series_id)
    response = request("POST", "/api/chapters/monitor", json={"chapter_ids": [ids(series_id)["1"]], "monitored": True})
    assert response.json() == {"changed": 1}
    assert [item["chapter_key"] for item in request("GET", "/api/wanted").json()["chapters"]] == ["1"]
    scan(series_id)
    assert statuses(series_id) == {"1": ("downloaded", True), "2": ("skipped", False)}


def test_download_missing_leaves_unmonitored_chapters_alone(library: Path) -> None:
    series_id = add_series()
    main.store.upsert_chapters(series_id, [chapter(1)], "skipped")
    main.store.upsert_chapters(series_id, [chapter(2)], "failed")
    assert request("POST", f"/api/series/{series_id}/download-missing").json() == {"queued": 1}
    assert statuses(series_id) == {"1": ("skipped", False), "2": ("downloaded", True)}


def test_monitor_menu(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    use_source(monkeypatch, 1)
    body = {"title": "Example", "source_url": "https://weebcentral.com/series/A", "monitor": "all", "download_now": False}
    series = request("POST", "/api/series", json=body).json()["series"]
    assert series["enabled"] and series["backfill_existing"]
    assert statuses(series["id"]) == {"1": ("skipped", True)}, "it waits for the daily check"

    def save(choice: str | None) -> dict[str, object]:
        payload = {key: value for key, value in body.items() if key != "download_now"} | {"monitor": choice}
        return request("PUT", f"/api/series/{series['id']}", json=payload).json()["series"]

    assert save("new")["backfill_existing"] is False
    assert statuses(series["id"]) == {"1": ("skipped", False)}
    assert save("none")["enabled"] is False
    assert save("all")["enabled"] is True
    assert statuses(series["id"]) == {"1": ("skipped", True)}
    assert request("POST", "/api/series", json={**body, "monitor": "some"}).status_code == 422


def test_monitoring_survives_export_and_older_exports_still_import(library: Path, tmp_path: Path) -> None:
    series_id = add_series()
    main.store.upsert_chapters(series_id, [chapter(1)], "skipped", monitor_new=True)
    main.store.upsert_chapters(series_id, [chapter(2)], "skipped")
    main.store.set_publication_info(series_id, "ended", "Manga")
    snapshot = main.store.export_library_snapshot()
    copy = Store(tmp_path / "copy.db")
    copy.import_library_snapshot(snapshot)
    assert {row["chapter_key"]: row["monitored"] for row in copy.list_chapters(series_id)} == {"1": True, "2": False}
    assert copy.get_series(series_id)["publication_status"] == "ended"

    snapshot["schema_version"] = 7
    for row in snapshot["chapters"]:
        del row["monitored"]
    copy.import_library_snapshot(snapshot)
    assert not any(row["monitored"] for row in copy.list_chapters(series_id))


# ---------- queue ----------


def test_removed_chapters_stay_out_of_the_queue_until_asked(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    use_source(monkeypatch, 1)
    series_id = add_series()
    main.store.upsert_chapters(series_id, [chapter(1)], "pending")
    chapter_id = ids(series_id)["1"]
    assert request("POST", "/api/queue/remove", json={"chapter_ids": [chapter_id, 999]}).json() == {"removed": 1}
    scan(series_id)
    assert statuses(series_id) == {"1": ("skipped", True)}
    assert main.store.list_wanted()[0]["error"] == REMOVED_FROM_QUEUE
    assert request("POST", "/api/chapters/queue", json={"chapter_ids": [chapter_id]}).json() == {"queued": 1}
    assert statuses(series_id) == {"1": ("downloaded", True)}


def test_removing_the_chapter_that_is_downloading(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    series_id = add_series()
    main.store.upsert_chapters(series_id, [chapter(1), chapter(2)], "pending")
    seen: list[dict[str, object]] = []

    async def page(url: str, **_: object) -> tuple[bytes, str]:
        if "/2/" in url:
            queue = await main.get_queue()
            seen.append(queue["downloading"][0])
            if url.endswith("1.jpg"):
                await main.remove_from_queue(main.QueueRemoval(chapter_ids=[ids(series_id)["2"]]))
                seen.append((await main.get_queue())["downloading"][0])
        return JPEG, "image/jpeg"

    async def three_pages(url: str, request_delay: float = 0) -> list[dict[str, object]]:
        return [{"url": f"{url}/{index}.jpg"} for index in range(3)]

    monkeypatch.setattr(scraper, "fetch_bytes", page)
    monkeypatch.setattr(scraper, "discover_page_images", three_pages)
    asyncio.run(main.downloader.download_pending(series_id))
    assert [(item["pages_done"], item["pages_total"], item["removing"]) for item in seen] == [
        (0, 3, False), (1, 3, False), (1, 3, True),
    ]
    assert statuses(series_id) == {"1": ("downloaded", True), "2": ("skipped", True)}
    assert main.downloader.page_progress == {}
    assert len(list(library.rglob("*.cbz"))) == 1


def test_downloading_again_keeps_the_file_when_it_fails(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    series_id = add_series()
    main.store.upsert_chapters(series_id, [chapter(1)], "pending")
    asyncio.run(main.downloader.download_pending(series_id))
    before = next(library.rglob("*.cbz")).read_bytes()

    async def broken(url: str, **_: object) -> tuple[bytes, str]:
        return b"<html>", "text/html"

    monkeypatch.setattr(scraper, "fetch_bytes", broken)
    url = f"/api/chapters/{ids(series_id)['1']}/retry"
    assert request("POST", url).json()["chapter"]["status"] == "downloaded", "a plain retry skips finished chapters"
    assert request("POST", f"{url}?replace_file=true").json()["chapter"]["status"] == "pending"
    assert statuses(series_id) == {"1": ("downloaded", True)}
    assert next(library.rglob("*.cbz")).read_bytes() == before
    assert "Download failed" in main.store.list_events(kind="errors")[0]["message"]


def test_files_imported_from_disk_cannot_be_downloaded(library: Path) -> None:
    series_id = add_series(source_url="", local_only=True)
    main.store.upsert_chapters(series_id, [chapter(1, url="local://1.cbz")], "failed")
    chapter_id = ids(series_id)["1"]
    assert request("POST", f"/api/chapters/{chapter_id}/retry").status_code == 400
    assert request("POST", "/api/chapters/queue", json={"chapter_ids": [chapter_id]}).json() == {"queued": 0}


# ---------- history, system ----------


def test_history_filters_and_pages(library: Path) -> None:
    series_id = add_series()
    for level, message in (
        ("info", "No new chapters found."),
        ("info", "Packaged 2 page(s) into a.cbz."),
        ("error", "Check failed: gone"),
    ):
        main.store.add_event(series_id, None, level, message)

    def messages(query: str) -> list[str]:
        return [event["message"] for event in request("GET", f"/api/events?{query}").json()["events"]]

    assert messages("kind=main") == ["Check failed: gone", "Packaged 2 page(s) into a.cbz.", "Series added."]
    assert messages("kind=downloads") == ["Packaged 2 page(s) into a.cbz."]
    assert messages("kind=errors") == ["Check failed: gone"]
    newest = request("GET", "/api/events?limit=1").json()["events"][0]["id"]
    assert len(messages(f"before_id={newest}")) == 3
    assert request("GET", "/api/events?kind=other").status_code == 400


def test_system_reports_problems_and_scans_on_request(library: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    use_source(monkeypatch, 1)
    monkeypatch.setattr(main, "WORK_DIR", tmp_path / "work")
    monkeypatch.setattr(main, "folder_health", None)
    monkeypatch.setattr(main, "file_sizes_known", False)
    good = add_series("Good")
    paused = add_series("Paused", enabled=False)
    assert request("GET", "/api/system").json()["problems"] == []
    assert request("POST", "/api/system/scan").json() == {"started": True}
    assert statuses(good) == {"1": ("downloaded", True)}
    assert statuses(paused) == {}, "only monitored series are checked"

    next(library.rglob("*.cbz")).unlink()
    main.store._conn.execute("UPDATE chapters SET file_size = NULL")
    main.store.record_check_finish(paused, "gone")
    main.store.record_check_finish(good, "404")
    asyncio.run(main.record_missing_file_sizes())
    monkeypatch.setattr(main, "WORK_DIR", tmp_path / "nowhere")
    system = request("GET", "/api/system").json()
    assert [(item["level"], item["title"]) for item in system["problems"]] == [
        ("error", f"The work folder {tmp_path / 'nowhere'} cannot be found"),
        ("error", "Good cannot be checked"),
        ("warning", "Good: 1 file is missing from disk"),
        ("warning", "1 unmonitored series has a source that stopped working"),
    ]
    assert system["scan"] is None and system["last_scan_at"]
    assert request("GET", "/api/status").json()["health"] == 4


def test_low_disk_space_is_reported(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(health.shutil, "disk_usage", lambda _: type("Usage", (), {"free": 1024**3})())
    assert "almost full" in health.folder_problems([tmp_path], tmp_path)[0]["title"]


# ---------- catalog ----------


def entry(title: str, **values: object) -> dict[str, object]:
    return {
        "provider": "anilist", "id": "7", "title": title, "titles": [title], "url": "https://anilist.co/manga/7",
        "format": "MANGA", "status": "RELEASING", "country_of_origin": "KR", "chapter_count": None,
        "cover_image_url": "", "description": "", "match_score": 2, **values,
    }


def source(title: str, url: str, site: str = "Site") -> dict[str, object]:
    return {"title": title, "url": url, "site_name": site}


def test_the_same_title_on_several_sites_is_one_result() -> None:
    known = entry("Omniscient Reader's Viewpoint", titles=["Omniscient Reader's Viewpoint", "Omniscient Reader"])
    results = catalog.merge_sources(
        "omniscient reader",
        [
            source("Something Else", "https://a.example/other"),
            source("Omniscient Reader", "https://a.example/orv", "A"),
            source("Omniscient Reader’s Viewpoint", "https://b.example/orv", "B"),
        ],
        [known],
        [{"id": 3, "title": "Something else", "source_url": "", "backup_source_urls": []}],
    )
    assert [(item["title"], len(item["sources"]), item["library_id"]) for item in results] == [
        ("Omniscient Reader's Viewpoint", 2, None),
        ("Something Else", 1, 3),
    ]
    assert (results[0]["type"], results[0]["status"]) == ("Manhwa", "ongoing")
    assert results[0]["metadata"]["metadata_id"] == "7"
    assert results[1]["metadata"] is None


def test_discover_accepts_links_and_survives_a_broken_site(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def down(*_: object, **__: object) -> list[dict[str, object]]:
        raise RuntimeError("down")

    async def found(*_: object, **__: object) -> list[dict[str, object]]:
        return [source("Eleceed", "https://weebcentral.com/series/A/Eleceed")]

    monkeypatch.setattr(scraper, "search_catalog", down)
    monkeypatch.setattr(scraper, "search_atsumaru_catalog", down)
    monkeypatch.setattr(scraper, "search_supported_series", found)
    assert request("GET", "/api/discover?query=eleceed").json()["results"][0]["title"] == "Eleceed"

    linked = request("GET", "/api/discover", params={"query": "https://weebcentral.com/series/01J/Blue-Box"}).json()
    assert linked["results"][0]["title"] == "Blue Box"
    assert linked["results"][0]["sources"][0]["site_name"] == "WeebCentral"
    assert request("GET", "/api/discover", params={"query": "https://example.com/x"}).status_code == 400


@pytest.mark.parametrize(
    ("url", "title"),
    [
        ("https://kuramanga.com/eleceed", "Eleceed"),
        ("https://manhwaz.com/webtoon/solo-max/chapter-12", "Solo Max"),
        ("https://tcbonepiecechapters.com/mangas/5/one-piece", "One Piece"),
        ("https://opchapters.com/one-piece-chapter-1100/", "One Piece"),
    ],
)
def test_titles_from_links(url: str, title: str) -> None:
    assert catalog.title_from_link(url) == title


def test_ongoing_and_ended_labels(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    matched = add_series("Matched", metadata_provider="anilist", metadata_id="7")
    unmatched = add_series("Unmatched")
    unreachable = add_series("Unreachable", metadata_provider="mangaupdates", metadata_id="9")

    async def by_title(title: str, limit: int = 8) -> list[dict[str, object]]:
        return [entry(title, format="NOVEL", status="RELEASING"), entry(title, status="FINISHED", country_of_origin="JP")]

    async def down(url: str) -> dict[str, object]:
        raise RuntimeError("down")

    monkeypatch.setattr(catalog, "TITLE_LOOKUP_DELAY", 0)
    monkeypatch.setattr(
        scraper, "fetch_anilist_entries_with_requests",
        lambda wanted: [{"id": number, "status": "HIATUS", "countryOfOrigin": "KR", "format": "MANGA"} for number in wanted],
    )
    monkeypatch.setattr(scraper, "search_anilist_catalog", by_title)
    monkeypatch.setattr(scraper, "fetch_json", down)
    asyncio.run(main.refresh_publication_info())
    labels = {row["id"]: (row["publication_status"], row["comic_type"]) for row in main.store.list_series()}
    assert labels == {matched: ("ongoing", "Manhwa"), unmatched: ("ended", "Manga"), unreachable: (None, None)}
    due = [row["id"] for row in main.store.list_series() if not row["metadata_checked_at"]]
    assert due == [unreachable], "a site that was down is asked again next time"
    assert main.store.get_series(unmatched)["metadata_id"] is None, "a guess never becomes the chosen match"


# ---------- web app ----------


def test_page_parts_are_served_and_never_stale(library: Path) -> None:
    page = request("GET", "/")
    assert page.status_code == 200
    static = Path(main.__file__).parent / "static"
    for name in ("styles.css", "fonts/inter.woff2", *(f"js/{path.name}" for path in (static / "js").glob("*.js"))):
        response = request("GET", f"/static/{name}")
        assert response.status_code == 200, name
        assert response.headers["cache-control"] == "no-cache"
