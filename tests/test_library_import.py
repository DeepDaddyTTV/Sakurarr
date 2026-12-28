"""Finding series that are already on disk, and keeping the library in step with its folders."""

from __future__ import annotations

import asyncio
import os
import shutil
import zipfile
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from app import catalog, library_folders, main, scraper
from app.library_import import LibraryImport
from app.store import FILE_GONE, NOT_IMPORTED
from tests.test_missing_files import check, last_event, statuses
from tests.test_reliability import add_series, chapter, library, request

__all__ = ["library"]
SITE = "https://weebcentral.com/series/"


@pytest.fixture
def folders(library: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr(
        main,
        "library_import",
        LibraryImport(
            main.store,
            main.downloader,
            roots=[library],
            work_dir=library / ".work",
            provider=lambda: "anilist",
            on_imported=main.schedule_download,
            search_delay=0,
        ),
    )
    return library


def add_comics(folder: Path, *names: str, info: str = "") -> None:
    folder.mkdir(parents=True, exist_ok=True)
    for name in names:
        with zipfile.ZipFile(folder / name, "w") as archive:
            archive.writestr("1.jpg", b"page")
            if info:
                archive.writestr("ComicInfo.xml", f"<ComicInfo>{info}</ComicInfo>")


def fake_sites(monkeypatch: pytest.MonkeyPatch, series: dict[str, list[object]]) -> None:
    """Each title is on one site with these chapter numbers. A search finds titles that contain it."""

    async def discover(query: str, _provider: str, library: list[dict[str, object]]) -> list[dict[str, object]]:
        return [
            {
                "title": title,
                "type": "Manga",
                "status": "ongoing",
                "description": "",
                "cover_image_url": "",
                "sources": [{"url": SITE + title, "site_name": "Weeb Central", "title": title}],
                "library_id": next((item["id"] for item in library if item["title"] == title), None),
                "metadata": None,
                "exact": title.casefold() == query.casefold(),
            }
            for title in series
            if query.casefold() in title.casefold()
        ]

    async def chapters(url: str, **_: object) -> tuple[str, list[dict[str, object]]]:
        title = url.removeprefix(SITE)
        return url, [chapter(number, url=f"https://weebcentral.com/chapters/{title}-{number}") for number in series[title]]

    monkeypatch.setattr(catalog, "discover", discover)
    monkeypatch.setattr(scraper, "discover_chapters", chapters)


def found() -> dict[str, dict[str, object]]:
    listed = request("GET", "/api/library/found").json()["folders"]
    return {Path(item["path"]).name: item for item in listed}


def check_folders() -> dict[str, dict[str, object]]:
    assert request("POST", "/api/library/found/check").json() == {"started": True}
    return found()


def messages(kind: str = "folders") -> list[str]:
    return [item["message"] for item in main.store.list_events(kind=kind)]


# Finding and matching


def test_folders_are_found_and_matched(folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    add_comics(folders / "Harbor", "Harbor 001.cbz", "Harbor 002.cbz")
    add_comics(folders / "Tower", "Tower 1.cbz")
    add_comics(folders / "Lantern (2020)", *(f"Lantern {number}.cbz" for number in range(1, 5)))
    add_comics(folders / "Unknown", "Unknown 1.cbz")
    add_comics(folders / "Mine", "Mine 1.cbz")
    add_series("Mine", folder=str(folders / "Mine"))
    fake_sites(
        monkeypatch, {"Harbor": [1, 2, 3], "Harbor Town": [1], "Tower One": [1], "Tower Two": [1], "Lantern": [1]}
    )

    listed = check_folders()

    assert {name: item["state"] for name, item in listed.items()} == {
        "Harbor": "certain",
        "Tower": "uncertain",
        # The title is right, but three of its four files are on no list.
        "Lantern (2020)": "uncertain",
        "Unknown": "none",
    }
    match = listed["Harbor"]["match"]
    assert (match["title"], match["have"], match["total"], match["site_name"]) == ("Harbor", 2, 3, "Weeb Central")
    assert [item["title"] for item in listed["Tower"]["candidates"]] == ["Tower One", "Tower Two"]
    assert request("GET", "/api/status").json()["found"] == 4
    assert f"New folder found: {folders / 'Harbor'}, 2 files. It is waiting in Library import." in messages()


def test_color_edition_waits_for_the_person(folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    add_comics(folders / "Harbor (Color)", "Harbor 1.cbz")
    fake_sites(monkeypatch, {"Harbor": [1]})
    found_color = check_folders()["Harbor (Color)"]
    assert (found_color["state"], found_color["match"]) == ("uncertain", None)

    # One that an earlier version called certain is corrected at the next check.
    main.store.set_found_match(found_color["path"], "certain", found_color["candidates"][0])
    assert check_folders()["Harbor (Color)"]["state"] == "uncertain"


def test_checking_again_forgets_deleted_folders_and_counts_new_files(
    folders: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_comics(folders / "Harbor", "Harbor 1.cbz")
    add_comics(folders / "Tower", "Tower 1.cbz")
    fake_sites(monkeypatch, {"Harbor": [1, 2], "Tower": [1]})
    check_folders()
    events = len(messages())

    shutil.rmtree(folders / "Tower")
    add_comics(folders / "Harbor", "Harbor 2.cbz")
    listed = check_folders()

    assert list(listed) == ["Harbor"]
    assert (listed["Harbor"]["file_count"], listed["Harbor"]["match"]["have"]) == (2, 2)
    assert len(messages()) == events


def test_offline_drive_keeps_what_was_found(folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    add_comics(folders / "Harbor", "Harbor 1.cbz")
    fake_sites(monkeypatch, {"Harbor": [1]})
    check_folders()

    shutil.rmtree(folders / "Harbor")
    assert list(check_folders()) == ["Harbor"]
    check_folders()

    warning = f"{folders} could not be read. The drive may be offline, so nothing was changed."
    assert messages().count(warning) == 1


def test_empty_new_library_is_not_called_offline(folders: Path) -> None:
    check_folders()
    assert messages() == []


def test_person_can_hide_a_folder_and_pick_another_match(folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    add_comics(folders / "Tower", "Tower 1.cbz", "Tower 2.cbz")
    fake_sites(monkeypatch, {"Tower One": [1], "Tower Two": [1, 2], "Harbor": [1]})
    check_folders()
    path = str(folders / "Tower")

    counted = request("POST", "/api/library/found/count", json={"path": path, "index": 0}).json()["candidate"]
    assert (counted["have"], counted["total"], counted["numbered"]) == (1, 1, 2)
    assert request("POST", "/api/library/found/choose", json={"path": path, "index": 1}).status_code == 200
    assert (found()["Tower"]["state"], found()["Tower"]["match"]["title"]) == ("chosen", "Tower Two")

    other = request("POST", "/api/library/found/search", json={"path": path, "query": "harbor"}).json()
    assert [item["title"] for item in other["candidates"]] == ["Harbor"]
    assert request("POST", "/api/library/found/choose", json={"path": path, "index": 5}).status_code == 409

    request("POST", "/api/library/found/hide", json={"path": path, "hidden": True})
    assert check_folders()["Tower"]["hidden"]
    assert request("GET", "/api/status").json()["found"] == 0
    assert request("GET", "/api/settings").json()["hidden_folders"] == [path]


# Importing


def import_folders(*choices: dict[str, str], download: bool = False) -> list[dict[str, object]]:
    response = request("POST", "/api/library/found/import", json={"folders": list(choices), "download": download})
    assert response.status_code == 200, response.text
    return request("GET", "/api/library/found").json()["import"]["items"]


def series_named(title: str) -> dict[str, object]:
    return next(item for item in main.store.list_series() if item["title"] == title)


def test_several_folders_are_imported_without_downloading(folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    add_comics(folders / "Harbor", "Harbor 001.cbz", "Harbor 002.cbz", "Harbor artbook.cbz")
    add_comics(folders / "Tower", "tower_c001.cbz")
    fake_sites(monkeypatch, {"Harbor": [1, 2, 3], "Tower": [1, 2]})
    before = {path: path.stat().st_mtime_ns for path in folders.rglob("*.cbz")}
    check_folders()

    items = import_folders(
        {"path": str(folders / "Harbor"), "monitor": "all"}, {"path": str(folders / "Tower"), "monitor": "new"}
    )

    assert [(item["state"], item["linked"], item["missing"], item["left"]) for item in items] == [
        ("imported", 2, 1, 1),
        ("imported", 1, 1, 0),
    ]
    harbor, tower = series_named("Harbor"), series_named("Tower")
    assert harbor["enabled"] and tower["enabled"]
    assert statuses(harbor["id"]) == {"1": "downloaded", "2": "downloaded", "3": "skipped"}
    assert found() == {}
    # The missing chapter stays wanted, but a daily scan does not fetch it unasked.
    request("POST", f"/api/series/{harbor['id']}/check")
    assert statuses(harbor["id"])["3"] == "skipped"
    assert main.store.list_wanted()[0]["error"] == NOT_IMPORTED
    assert {path: path.stat().st_mtime_ns for path in folders.rglob("*.cbz")} == before


def test_missing_chapters_are_downloaded_when_asked_after_the_files_are_read(
    folders: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    add_comics(folders / "Harbor", "Harbor 1.cbz")
    fake_sites(monkeypatch, {"Harbor": [1, 2]})
    check_folders()
    counts_while_reading: list[dict[str, int]] = []
    read = library_folders.read_comic

    def reading(path: Path) -> library_folders.FileInfo:
        counts_while_reading.append(main.store.library_counts(main.library_import.reading))
        return read(path)

    monkeypatch.setattr("app.downloader.read_comic", reading)
    import_folders({"path": str(folders / "Harbor"), "monitor": "all"}, download=True)

    assert counts_while_reading[0] == {"wanted": 0, "queue": 0}
    assert main.store.library_counts() == {"wanted": 0, "queue": 0}
    assert statuses(series_named("Harbor")["id"]) == {"1": "downloaded", "2": "downloaded"}
    assert len(list((folders / "Harbor").glob("*.cbz"))) == 2


def test_import_without_a_source_lists_the_files_as_chapters(folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    add_comics(folders / "Unknown", "Unknown 1.cbz", "Unknown 2.cbz", "Artbook.cbz")
    fake_sites(monkeypatch, {})
    check_folders()

    import_folders({"path": str(folders / "Unknown"), "monitor": "local"})

    series = series_named("Unknown")
    assert (series["local_only"], series["enabled"], series["loose_file_count"]) == (True, False, 1)
    assert statuses(series["id"]) == {"1": "downloaded", "2": "downloaded"}
    # A file added later becomes a chapter at the next check.
    add_comics(folders / "Unknown", "Unknown 3.cbz")
    check_folders()
    assert statuses(series["id"])["3"] == "downloaded"


def test_failed_source_leaves_the_folder_to_try_again(folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    add_comics(folders / "Harbor", "Harbor 1.cbz")
    fake_sites(monkeypatch, {"Harbor": [1]})
    check_folders()

    async def broken(_url: str, **_: object) -> None:
        raise RuntimeError("The site is down.")

    monkeypatch.setattr(scraper, "discover_chapters", broken)
    items = import_folders({"path": str(folders / "Harbor"), "monitor": "all"})

    assert items[0]["state"] == "failed" and "The site is down." in items[0]["detail"]
    assert main.store.list_series() == []
    assert list(found()) == ["Harbor"]


def test_certain_matches_are_imported_only_when_the_setting_says_so(
    folders: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_sites(monkeypatch, {"Harbor": [1, 2], "Tower One": [1]})
    add_comics(folders / "Harbor", "Harbor 1.cbz")
    add_comics(folders / "Tower", "Tower 1.cbz")
    check_folders()
    assert main.store.list_series() == []

    assert request("POST", "/api/settings", json={"new_folder_action": "import"}).status_code == 200
    check_folders()

    assert [item["title"] for item in main.store.list_series()] == ["Harbor"]
    assert main.store.library_counts()["queue"] == 0
    assert list(found()) == ["Tower"]


# Files in series that are already in the library


def harbor_with(folders: Path, monkeypatch: pytest.MonkeyPatch, listed: list[object], *names: str) -> int:
    add_comics(folders / "Harbor", *names)
    old = (datetime.now() - timedelta(days=9)).timestamp()
    for name in names:
        os.utime(folders / "Harbor" / name, (old, old))
    fake_sites(monkeypatch, {"Harbor": listed})
    check_folders()
    import_folders({"path": str(folders / "Harbor"), "monitor": "all"})
    return int(series_named("Harbor")["id"])


def test_check_notices_new_renamed_and_deleted_files(folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    series_id = harbor_with(folders, monkeypatch, [1, 2, 3, 4, 5], "Harbor 1.cbz", "Harbor 2.cbz", "Harbor 3.cbz")
    folder = folders / "Harbor"
    (folder / "Harbor 2.cbz").rename(folder / "Harbor chapter two c002.cbz")
    (folder / "Harbor 3.cbz").unlink()
    add_comics(folder, "Harbor 4.cbz", "Harbor 5.cbz", "Harbor cover art.cbz")

    check_folders()

    assert statuses(series_id) == {"1": "downloaded", "2": "downloaded", "3": "skipped", "4": "downloaded", "5": "downloaded"}
    assert set(messages()[:4]) == {
        "Linked 2 new files: chapters 4 and 5.",
        "1 file was renamed. Chapter 2 still has its file.",
        "1 new file is not linked to a chapter.",
        "1 file is gone: chapter 3. It is now listed as missing.",
    }
    # Nothing changed since, so nothing is opened or reported again.
    monkeypatch.setattr("app.downloader.read_comic", lambda _path: pytest.fail("opened again"))
    count = len(messages("all"))
    check_folders()
    check(series_id)
    assert len(messages("all")) == count


def test_settings_decide_what_happens_to_missing_and_new_files(folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    series_id = harbor_with(folders, monkeypatch, [1, 2, 3], "Harbor 1.cbz", "Harbor 2.cbz")
    request("POST", "/api/settings", json={"missing_file_action": "unmonitor", "new_file_action": "list"})
    # Settings that are not sent stay as they are.
    assert request("POST", "/api/settings", json={}).json()["missing_file_action"] == "unmonitor"
    (folders / "Harbor" / "Harbor 2.cbz").unlink()
    add_comics(folders / "Harbor", "Harbor 3.cbz")

    check_folders()

    second = next(item for item in main.store.list_chapters(series_id) if item["chapter_key"] == "2")
    assert (second["status"], second["monitored"], second["error"]) == ("skipped", False, FILE_GONE)
    assert last_event(series_id) == "1 file is gone: chapter 2. It is no longer monitored."
    assert statuses(series_id)["3"] == "skipped"
    assert series_named("Harbor")["loose_file_count"] == 1


def test_files_in_a_shared_folder_are_not_linked_by_number(folders: Path) -> None:
    add_comics(folders / "Shared", "B 1.cbz")
    first = add_series("A", folder=str(folders / "Shared"))
    add_series("B", folder=str(folders / "Shared"), source_url=SITE + "B")
    main.store.upsert_chapters(first, [chapter(1)], "pending")

    check(first)

    assert statuses(first) == {"1": "pending"}
    assert main.store.list_loose_files(first) == []


def test_file_whose_metadata_disagrees_is_left_for_the_person(folders: Path) -> None:
    series_id = add_series("A", folder=str(folders / "A"))
    main.store.upsert_chapters(series_id, [chapter(1), chapter(2)], "skipped")
    add_comics(folders / "A", "A 1.cbz", info="<Number>7</Number>")
    (folders / "A" / "A 2.cbz").write_bytes(b"damaged")

    check(series_id)

    assert statuses(series_id) == {"1": "skipped", "2": "skipped"}
    assert [item["page_count"] for item in main.store.list_loose_files(series_id)] == [1, 0]


def test_person_links_leftover_files(folders: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    series_id = harbor_with(folders, monkeypatch, [1, 2, 3, 4], "Harbor 1.cbz")
    folder = folders / "Harbor"
    add_comics(folder, "Harbor 2-3.cbz", "Harbor Extra 1.cbz", "Harbor 1 copy.cbz", "Artbook.cbz")
    (folder / "Broken 4.cbz").write_bytes(b"damaged")
    check_folders()
    address = f"/api/series/{series_id}/loose-files"
    files = {item["name"]: item for item in request("GET", address).json()["files"]}
    ids = {item["chapter_key"]: item["id"] for item in main.store.list_chapters(series_id)}

    assert files["Harbor 2-3.cbz"]["chapter_ids"] == [ids["2"], ids["3"]]
    assert files["Harbor Extra 1.cbz"]["new_name"] == "Extra 1"
    assert files["Harbor 1 copy.cbz"]["has_file"] and files["Harbor 1 copy.cbz"]["chapter_ids"] == [ids["1"]]
    assert files["Broken 4.cbz"]["page_count"] == 0

    def choice(name: str, action: str, *chapter_ids: int, new_name: str = "") -> dict[str, object]:
        return {"path": str(folder / name), "action": action, "chapter_ids": chapter_ids, "name": new_name}

    twice = [choice("Harbor 2-3.cbz", "link", ids["4"]), choice("Artbook.cbz", "link", ids["4"])]
    assert request("POST", address, json={"files": twice}).status_code == 409
    damaged = [choice("Broken 4.cbz", "link", ids["4"])]
    assert request("POST", address, json={"files": damaged}).status_code == 409

    response = request(
        "POST",
        address,
        json={
            "files": [
                choice("Harbor 2-3.cbz", "link", ids["2"], ids["3"]),
                choice("Harbor Extra 1.cbz", "new", new_name="Extra 1"),
                choice("Harbor 1 copy.cbz", "link", ids["1"]),
                choice("Artbook.cbz", "leave"),
            ]
        },
    )

    assert response.json() == {"linked": 4}
    paths = {item["chapter_key"]: Path(item["cbz_path"] or "").name for item in main.store.list_chapters(series_id)}
    assert (paths["1"], paths["2"], paths["3"]) == ("Harbor 1 copy.cbz", "Harbor 2-3.cbz", "Harbor 2-3.cbz")
    # The replaced file stays on disk and is listed again. A later scan keeps both chapters of one file.
    request("POST", f"/api/series/{series_id}/check")
    assert statuses(series_id) == {"1": "downloaded", "2": "downloaded", "3": "downloaded", "4": "skipped", "extra-1": "downloaded"}
    left = {Path(item["path"]).name: item["left_alone"] for item in main.store.list_loose_files(series_id)}
    assert left == {"Harbor 1.cbz": False, "Artbook.cbz": True, "Broken 4.cbz": False}
    assert len(list(folder.glob("*.cbz"))) == 6


def test_folder_checks_follow_their_schedule(folders: Path) -> None:
    now = datetime.now(timezone.utc)
    assert main.library_import.is_due(now)
    asyncio.run(main.library_import.check())
    assert not main.library_import.is_due(now + timedelta(hours=5))
    assert main.library_import.is_due(now + timedelta(hours=7))
    main.store.set_setting("folder_check", "manual")
    assert not main.library_import.is_due(now + timedelta(days=30))
