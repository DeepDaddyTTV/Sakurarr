from __future__ import annotations

import asyncio
import json
import zipfile
from datetime import datetime, timedelta
from pathlib import Path

import httpx
import pytest

from app.auto_releases import AutoReleases
from app import main, scraper
from app import store as store_module
from app.downloader import MangaDownloader, hide_leftover_pages, source_chapter_set_conflicts
from app.releases import Releases
from app.store import Store

JPEG = b"\xff\xd8\xff\xe0"


@pytest.fixture
def library(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Point the app at an empty library whose sources and pages are fakes."""
    root = tmp_path / "manga"
    database = Store(tmp_path / "app.db")
    downloader = MangaDownloader(
        database, library_roots=[root], work_dir=tmp_path / "work", request_delay=0
    )
    monkeypatch.setattr(main, "store", database)
    monkeypatch.setattr(main, "downloader", downloader)
    monkeypatch.setattr(
        main,
        "releases",
        Releases(
            database,
            downloader,
            run_in_background=main.run_in_background,
            schedule_download=lambda series_id: main.schedule_download(series_id),
        ),
    )
    automatic = AutoReleases(database, main.releases, setting=main.choice_setting, run_in_background=main.run_in_background)
    monkeypatch.setattr(main, "auto_releases", automatic)
    monkeypatch.setattr(main, "LIBRARY_ROOTS", [root])
    monkeypatch.setattr(main, "DATA_DIR", tmp_path / "data")

    async def pages(url: str, request_delay: float = 0) -> list[dict[str, object]]:
        return [{"url": f"{url}/{index}.jpg"} for index in range(2)]

    async def page_bytes(url: str, **_: object) -> tuple[bytes, str]:
        return JPEG + url.encode(), "image/jpeg"

    async def no_matches(*_: object, **__: object) -> list[dict[str, object]]:
        return []

    monkeypatch.setattr(scraper, "discover_page_images", pages)
    monkeypatch.setattr(scraper, "fetch_bytes", page_bytes)
    monkeypatch.setattr(scraper, "search_catalog", no_matches)
    return root


def add_series(title: str = "Example", **overrides: object) -> int:
    payload = {
        "title": title,
        "source_url": "https://weebcentral.com/series/A",
        "folder": title,
        "check_interval_minutes": 60,
        "backfill_existing": True,
        **overrides,
    }
    return int(main.store.create_series(payload)["id"])


def chapter(number: object, title: str | None = None, url: str | None = None) -> dict[str, object]:
    return {
        "url": url or f"https://weebcentral.com/chapters/{number}",
        "title": title or f"Chapter {number}",
        "chapter_key": str(number),
        "sort_key": float(number) if str(number).replace(".", "").isdigit() else 0.0,
    }


def request(method: str, path: str, **options: object) -> httpx.Response:
    async def send() -> httpx.Response:
        transport = httpx.ASGITransport(app=main.app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://app") as client:
            response = await client.request(method, path, **options)
        while main.background_tasks:
            await asyncio.gather(*main.background_tasks, return_exceptions=True)
            # Lets a task that has just ended leave the set.
            await asyncio.sleep(0)
        return response

    return asyncio.run(send())


def fake_scan(monkeypatch: pytest.MonkeyPatch, chapters: list[dict[str, object]]) -> None:
    async def discover(url: str, **_: object) -> tuple[str, list[dict[str, object]]]:
        return url, chapters

    monkeypatch.setattr(scraper, "discover_chapters", discover)


# Chapter numbers


@pytest.mark.parametrize(
    ("title", "url", "expected"),
    [
        ("Chapter 007", "x", "7"),
        ("Chapter 0", "x", "0"),
        ("Chapter 0.5", "x", "0.5"),
        ("Prologue", "x7Kq2", "prologue"),
        ("Prologue", "12345", "prologue"),
        ("Side Story 3", "https://weebcentral.com/chapters/01J76XYF", "side-story-3"),
        ("#12", "https://weebcentral.com/chapters/01J76XYF", "12"),
        ("20th Century Boys 5", "20th Century Boys 5", "5"),
        ("Naruto c012", "Naruto c012", "12"),
    ],
)
def test_chapter_numbers_come_from_the_title(title: str, url: str, expected: str) -> None:
    assert scraper.parse_chapter_key(title, url)[0] == expected


def test_restarted_season_gets_its_own_numbers() -> None:
    chapters = [
        chapter(1, "Season 1 Chapter 1"),
        chapter(2, "Season 1 Chapter 2"),
        chapter(1, "Season 2 Chapter 1", "https://weebcentral.com/chapters/s2-1"),
    ]
    separated = scraper.separate_restarted_seasons(chapters)
    assert [item["chapter_key"] for item in separated] == ["1", "2", "S2-1"]
    assert [item["sort_key"] for item in separated] == [1, 2, 3]


def test_continuous_seasons_and_other_groups_keep_plain_numbers() -> None:
    continuous = [chapter(1, "Season 1 Chapter 1"), chapter(2, "Season 2 Chapter 2")]
    assert scraper.separate_restarted_seasons(continuous) == continuous
    groups = [
        {**chapter(105, "Chapter 105"), "scanId": "a"},
        {**chapter(105, "Season 2 Chapter 105"), "scanId": "b"},
    ]
    assert scraper.separate_restarted_seasons(groups, group_by="scanId") == groups


def test_corrected_numbers_reuse_stored_chapters(library: Path) -> None:
    series_id = add_series()
    old = [
        {**chapter("007"), "sort_key": 7.0},
        chapter("01", "Prologue", "https://weebcentral.com/chapters/01J"),
        chapter("8"),
    ]
    main.store.upsert_chapters(series_id, old, "downloaded")
    rescan = [
        chapter("prologue", "Prologue", "https://weebcentral.com/chapters/01J"),
        chapter("1"),
        chapter("7", url="https://backup.example/7"),
        chapter("8"),
    ]
    created = main.store.upsert_chapters(series_id, rescan, "pending")
    assert [item["chapter_key"] for item in created] == ["1"]
    assert sorted(item["chapter_key"] for item in main.store.list_chapters(series_id)) == [
        "1", "7", "8", "prologue",
    ]


def test_links_to_other_series_are_ignored() -> None:
    html = """
      <a href="/manga/mine/chapter-1/">Chapter 1</a>
      <aside><a href="/manga/other/chapter-200/">Chapter 200</a></aside>
    """
    links = scraper.parse_wordpress_chapter_links(html, "https://mangaread.org/manga/mine/")
    assert [item["chapter_key"] for item in links] == ["1"]
    html = """
      <a href="/one-piece-chapter-1193/">One Piece Chapter 1193</a>
      <a href="/op-chapter-1194/">One Piece Chapter 1194</a>
      <a href="/jujutsu-kaisen-chapter-9/">Jujutsu Kaisen Chapter 9</a>
    """
    links = scraper.parse_wordpress_chapter_links(html, "https://opchapters.com/manga/one-piece/")
    assert [item["chapter_key"] for item in links] == ["1193", "1194"]


def test_catalog_count_allows_newer_chapters() -> None:
    assert not source_chapter_set_conflicts([chapter(n) for n in range(1, 108)], 100)
    assert source_chapter_set_conflicts([chapter(n) for n in range(1, 151)], 100)


# Downloads


@pytest.mark.parametrize("naming_format", ["{SeriesName}", "{ChapterTitle}"])
def test_same_named_chapters_do_not_overwrite_each_other(library: Path, naming_format: str) -> None:
    series_id = add_series(naming_format=naming_format)
    rows = [chapter(1, "Example Chapter 1 Extra"), chapter(2, "Example Chapter 2 Extra")]
    main.store.upsert_chapters(series_id, rows, "pending")
    asyncio.run(main.downloader.download_pending(series_id))
    stored = main.store.list_chapters(series_id)
    assert {item["status"] for item in stored} == {"downloaded"}
    for item in stored:
        with zipfile.ZipFile(item["cbz_path"]) as archive:
            assert item["source_url"].encode() in archive.read("001.jpg")
        assert item["file_size"] == Path(item["cbz_path"]).stat().st_size


def test_readers_find_no_pages_in_the_work_folder(library: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[str] = []

    async def fetch(url: str, **_: object) -> tuple[bytes, str]:
        seen.extend(path.name for path in (tmp_path / "work").rglob("*") if path.is_file())
        return JPEG, "image/jpeg"

    monkeypatch.setattr(scraper, "fetch_bytes", fetch)
    series_id = add_series()
    main.store.upsert_chapters(series_id, [chapter(1)], "pending")
    asyncio.run(main.downloader.download_pending(series_id))
    assert seen == ["001.jpg.part"]
    [saved] = main.store.list_chapters(series_id)
    with zipfile.ZipFile(saved["cbz_path"]) as archive:
        assert archive.namelist() == ["001.jpg", "002.jpg", "ComicInfo.xml"]


def test_leftover_pages_are_hidden_and_kept(tmp_path: Path) -> None:
    leftovers = ["series-1/chapter-2/039.webp", "release-3/pages/001.jpg", "release-3/read/Chapter 1/01.png"]
    others = ["series-1/chapter-2/040.webp.part", "Some series/cover.jpg"]
    for name in leftovers + others:
        (tmp_path / name).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / name).write_bytes(JPEG)
    assert hide_leftover_pages(tmp_path) == 3
    assert hide_leftover_pages(tmp_path) == 0
    found = {str(path.relative_to(tmp_path)) for path in tmp_path.rglob("*") if path.is_file()}
    assert found == {f"{name}.part" for name in leftovers} | set(others)


def test_untracked_file_of_another_chapter_is_kept(library: Path) -> None:
    series_id = add_series(naming_format="{SeriesName}")
    main.store.upsert_chapters(series_id, [chapter(1)], "pending")
    asyncio.run(main.downloader.download_pending(series_id))
    original = (library / "Example" / "Example.cbz").read_bytes()
    main.store.reset_series(series_id)
    main.store.upsert_chapters(series_id, [chapter(2)], "pending")
    asyncio.run(main.downloader.download_pending(series_id))
    assert (library / "Example" / "Example.cbz").read_bytes() == original
    assert (library / "Example" / "Example - Chapter 0002.cbz").exists()


def test_web_page_is_not_saved_as_a_comic_page(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def html(url: str, **_: object) -> tuple[bytes, str]:
        return b"<html>Too many requests</html>", "text/html"

    monkeypatch.setattr(scraper, "fetch_bytes", html)
    series_id = add_series()
    main.store.upsert_chapters(series_id, [chapter(1)], "pending")
    asyncio.run(main.downloader.download_pending(series_id))
    [saved] = main.store.list_chapters(series_id)
    assert saved["status"] == "failed"
    assert "text/html" in saved["error"]
    assert not list(library.rglob("*.cbz*"))


def test_unexpected_error_fails_one_chapter_and_continues(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fetch(url: str, **_: object) -> tuple[bytes, str]:
        if "/chapters/2/" in url:
            raise httpx.InvalidURL("bad address")
        return JPEG, "image/jpeg"

    monkeypatch.setattr(scraper, "fetch_bytes", fetch)
    series_id = add_series()
    main.store.upsert_chapters(series_id, [chapter(1), chapter(2)], "pending")
    asyncio.run(main.downloader.download_pending(series_id))
    statuses = {item["chapter_key"]: item["status"] for item in main.store.list_chapters(series_id)}
    assert statuses == {"1": "downloaded", "2": "failed"}


@pytest.mark.parametrize("replacement", ["delete", "import"])
def test_removed_series_leaves_no_files(
    library: Path, monkeypatch: pytest.MonkeyPatch, replacement: str
) -> None:
    series_id = add_series()
    main.store.upsert_chapters(series_id, [chapter(1), chapter(2)], "pending")

    async def fetch(url: str, **_: object) -> tuple[bytes, str]:
        if replacement == "delete":
            main.store.delete_series(series_id)
        else:
            snapshot = main.store.export_library_snapshot()
            main.downloader.library_replaced()
            main.store.import_library_snapshot(snapshot)
        return JPEG, "image/jpeg"

    monkeypatch.setattr(scraper, "fetch_bytes", fetch)
    asyncio.run(main.downloader.download_pending(series_id))
    assert not list(library.rglob("*.cbz*"))
    assert not list((library.parent / "work").rglob("*.jpg"))


def test_series_take_turns_downloading(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    order: list[str] = []

    async def pages(url: str, request_delay: float = 0) -> list[dict[str, object]]:
        order.append(url.split("/")[-1])
        return [{"url": url}]

    monkeypatch.setattr(scraper, "discover_page_images", pages)
    first, second = add_series("First"), add_series("Second")
    for series_id, prefix in ((first, "a"), (second, "b")):
        rows = [chapter(n, url=f"https://weebcentral.com/{prefix}{n}") for n in (1, 2)]
        main.store.upsert_chapters(series_id, rows, "pending")

    async def run() -> None:
        await asyncio.gather(
            main.downloader.download_pending(first), main.downloader.download_pending(second)
        )

    asyncio.run(run())
    assert order == ["a2", "b2", "a1", "b1"]


def test_waiting_queue_resumes_at_startup(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    series_id = add_series()
    main.store.upsert_chapters(series_id, [chapter(1)], "pending")
    scheduled: list[int] = []
    monkeypatch.setattr(main, "schedule_download", scheduled.append)
    main.resume_queue()
    assert scheduled == [series_id]


def test_deleting_files_on_reset_downloads_them_again(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    series_id = add_series(backfill_existing=False)
    main.store.upsert_chapters(series_id, [chapter(1)], "pending")
    asyncio.run(main.downloader.download_pending(series_id))
    fake_scan(monkeypatch, [chapter(1), chapter(2)])
    response = request("POST", f"/api/series/{series_id}/reset", json={"delete_files": True})
    assert response.json()["deleted_files"] == 1
    statuses = {item["chapter_key"]: item["status"] for item in main.store.list_chapters(series_id)}
    assert statuses == {"1": "downloaded", "2": "skipped"}


# Daily scan


def test_daily_scan_resumes_after_a_restart(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    now = datetime.now(main.SCAN_TIME_ZONE)
    main.store.set_setting("global_scan_time", "00:00")
    done, waiting = add_series("Done"), add_series("Waiting")
    add_series("Paused", enabled=False)
    main.store.record_check_finish(done)
    main.store._conn.execute(
        "UPDATE series SET last_checked_at = ? WHERE id = ?",
        ((now - timedelta(days=1)).isoformat(), waiting),
    )
    scanned: list[int] = []

    async def check(series_id: int, *, force_download: bool = True) -> None:
        scanned.append(series_id)

    monkeypatch.setattr(main.downloader, "check_series", check)
    monkeypatch.setattr(main, "schedule_download", lambda _series_id: None)
    asyncio.run(main.run_daily_scan(now))
    asyncio.run(main.run_daily_scan(now))
    assert scanned == [waiting]
    assert main.store.get_setting("last_global_scan_date") == now.date().isoformat()


# Library import


@pytest.mark.parametrize("payload", [{}, {"series": []}, {"name": "package", "version": "1.0"}])
def test_unrelated_json_does_not_replace_the_library(library: Path, payload: dict[str, object]) -> None:
    add_series()
    assert request("POST", "/api/library/import", json=payload).status_code == 400
    assert len(main.store.list_series()) == 1


def test_import_backs_up_the_current_library(library: Path) -> None:
    empty = main.store.export_library_snapshot()
    add_series("Keep me")
    response = request("POST", "/api/library/import", json=empty)
    assert response.status_code == 200
    assert main.store.list_series() == []
    backup = json.loads(Path(response.json()["backup"]).read_text(encoding="utf-8"))
    assert request("POST", "/api/library/import", json=backup).status_code == 200
    assert [item["title"] for item in main.store.list_series()] == ["Keep me"]


def test_blank_title_does_not_block_a_restore(library: Path) -> None:
    snapshot = main.store.export_library_snapshot()
    add_series("   ")
    snapshot = main.store.export_library_snapshot()
    main.store.import_library_snapshot(snapshot)
    assert main.store.list_series()[0]["title"].startswith("Untitled series")


def test_files_outside_the_library_are_not_served(library: Path, tmp_path: Path) -> None:
    secret = tmp_path / "secret.cbz"
    secret.write_text("secret", encoding="utf-8")
    series_id = add_series()
    [row] = main.store.upsert_chapters(series_id, [chapter(1)], "pending")
    main.store.set_chapter_status(row["id"], "downloaded", cbz_path=str(secret))
    assert request("GET", f"/api/chapters/{row['id']}/file").status_code == 404


# API


@pytest.mark.parametrize(
    "changes",
    [
        {"title": "   "},
        {"source_url": "https://example.com/series"},
        {"backup_source_urls": ["https://example.com/series"]},
        {"folder": "/etc/comics"},
    ],
)
def test_series_that_cannot_work_are_refused(library: Path, changes: dict[str, object]) -> None:
    payload = {"title": "New", "source_url": "https://weebcentral.com/series/Z", **changes}
    assert request("POST", "/api/series", json=payload).status_code in {400, 422}
    assert main.store.list_series() == []


def test_saving_settings_keeps_the_chosen_poster(library: Path) -> None:
    series_id = add_series(poster_image_url="https://example.com/poster.jpg")
    payload = {"title": "Renamed", "source_url": "https://weebcentral.com/series/A"}
    series = request("PUT", f"/api/series/{series_id}", json=payload).json()["series"]
    assert series["title"] == "Renamed"
    assert series["poster_image_url"] == "https://example.com/poster.jpg"


def test_queue_reports_every_waiting_chapter(library: Path) -> None:
    series_id = add_series()
    main.store.upsert_chapters(series_id, [chapter(n) for n in range(1, 301)], "pending")
    queue = request("GET", "/api/queue").json()
    assert queue["pending_count"] == 300
    assert len(queue["pending"]) == 120


def test_chapter_list_does_not_touch_the_disk(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    series_id = add_series()
    main.store.upsert_chapters(series_id, [chapter(1)], "pending")
    asyncio.run(main.downloader.download_pending(series_id))
    before = main.store.get_series(series_id)["chapters_revision"]

    def refuse(*_: object, **__: object) -> None:
        raise AssertionError("listing chapters must not read the disk")

    monkeypatch.setattr(Path, "stat", refuse)
    [listed] = asyncio.run(main.list_chapters(series_id))["chapters"]
    assert listed["file_size_label"] != "—"
    assert main.store.get_series(series_id)["chapters_revision"] == before
    main.store.set_chapter_status(listed["id"], "failed")
    assert main.store.get_series(series_id)["chapters_revision"] != before


def test_missing_file_sizes_are_filled_in(library: Path) -> None:
    file = library / "old.cbz"
    file.write_bytes(b"x" * 2048)
    series_id = add_series()
    [row] = main.store.upsert_chapters(series_id, [chapter(1)], "pending")
    main.store.set_chapter_status(row["id"], "downloaded", cbz_path=str(file))
    asyncio.run(main.record_missing_file_sizes())
    assert main.store.get_chapter(row["id"])["file_size"] == 2048


def test_background_errors_reach_the_activity_log(library: Path) -> None:
    async def run() -> None:
        async def broken() -> None:
            raise RuntimeError("disk unplugged")

        main.run_in_background(broken())
        await asyncio.sleep(0.01)

    asyncio.run(run())
    assert "disk unplugged" in main.store.list_events()[0]["message"]


def test_old_events_are_pruned(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(store_module, "MAX_STORED_EVENTS", 5)
    for number in range(10):
        main.store.add_event(None, None, "info", f"Event {number}")
    main.store._prune_events()
    assert [item["message"] for item in main.store.list_events()][-1] == "Event 5"


# Access


def test_optional_login(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    assert request("GET", "/api/series").status_code == 200
    monkeypatch.setattr(main, "AUTH_USERNAME", "reader")
    monkeypatch.setattr(main, "AUTH_PASSWORD", "päss:word")
    assert request("GET", "/api/series").status_code == 401
    assert request("GET", "/static/app.js").status_code == 401
    wrong = httpx.BasicAuth("reader", "nope")
    assert request("GET", "/api/series", headers={"Authorization": wrong._auth_header}).status_code == 401
    right = httpx.BasicAuth("reader", "päss:word")
    assert request("GET", "/api/series", headers={"Authorization": right._auth_header}).status_code == 200


@pytest.mark.parametrize(
    "address", ["127.0.0.1", "192.168.1.5", "169.254.169.254", "100.64.0.1", "::1", "::ffff:10.0.0.1"]
)
def test_artwork_refuses_private_addresses(address: str) -> None:
    assert not scraper.address_is_public(address)
    assert scraper.address_is_public("1.1.1.1")


def test_artwork_proxy_blocks_private_hosts_and_web_pages(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    for host in ("127.0.0.1:1", "localhost", "[::1]"):
        response = request("GET", "/api/artwork/image", params={"url": f"http://{host}/a.jpg"})
        assert response.status_code == 400

    async def html(url: str, headers: dict[str, str]) -> bytes:
        return b"<script>alert(1)</script>"

    monkeypatch.setattr(scraper, "_fetch_public_bytes", html)
    response = request("GET", "/api/artwork/image", params={"url": "https://example.com/a.jpg"})
    assert response.status_code == 400


def test_artwork_redirects_are_checked_again(monkeypatch: pytest.MonkeyPatch) -> None:
    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = await reader.readuntil(b"\r\n\r\n")
        assert b"Host: art.example" in head
        target = b"/image.jpg" if b"GET /start" in head else b"http://internal.example/"
        if b"GET /image.jpg" in head:
            body = JPEG + b"cover"
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(body) + body)
        else:
            writer.write(b"HTTP/1.1 302 Found\r\nLocation: " + target + b"\r\nContent-Length: 0\r\n\r\n")
        await writer.drain()
        writer.close()

    async def resolve(host: str, port: int) -> list[str]:
        if host == "internal.example":
            raise ValueError("The artwork host is not public.")
        return ["127.0.0.1"]

    monkeypatch.setattr(scraper, "resolve_public_addresses", resolve)

    async def run() -> None:
        server = await asyncio.start_server(serve, "127.0.0.1", 0)
        port = server.sockets[0].getsockname()[1]
        content, media_type = await scraper.fetch_public_image(f"http://art.example:{port}/start")
        assert content == JPEG + b"cover"
        assert media_type == "image/jpeg"
        with pytest.raises(ValueError, match="not public"):
            await scraper.fetch_public_image(f"http://art.example:{port}/elsewhere")
        server.close()

    asyncio.run(run())


def test_anilist_collection_response_is_read() -> None:
    entry = {"status": "CURRENT", "progress": 25, "media": {"id": 991, "title": {"english": "Blue Exorcist"}}}
    payload = {"data": {"MediaListCollection": {"lists": [{"entries": [entry]}, {"entries": [entry]}]}}}
    [parsed] = main.parse_reading_list(json.dumps(payload), "anilist.json", "anilist")
    assert (parsed["title"], parsed["progress"], parsed["external_id"]) == ("Blue Exorcist", 25, "991")
