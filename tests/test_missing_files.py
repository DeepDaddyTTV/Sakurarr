from __future__ import annotations

import asyncio
import shutil
import zipfile
from pathlib import Path

import pytest

from app import main, missing_files, scraper
from tests.test_reliability import add_series, chapter, fake_scan, library, request

__all__ = ["library"]


def add_files(root: Path, title: str, *numbers: int, saved: str = "2026-01-01T00:00:00+00:00") -> int:
    """Add a series whose chapters were downloaded into its folder."""
    series_id = add_series(title, source_url=f"https://weebcentral.com/series/{title}", folder=str(root / title))
    listed = [chapter(number, url=f"https://weebcentral.com/chapters/{title}-{number}") for number in numbers]
    (root / title).mkdir(parents=True)
    for item in main.store.upsert_chapters(series_id, listed, "pending"):
        path = root / title / f"{item['chapter_key']}.cbz"
        path.write_bytes(b"x")
        main.store.set_chapter_status(item["id"], "downloaded", cbz_path=str(path), file_size=1)
    main.store._conn.execute("UPDATE chapters SET downloaded_at = ? WHERE series_id = ?", (saved, series_id))
    return series_id


def statuses(series_id: int) -> dict[str, str]:
    return {item["chapter_key"]: item["status"] for item in main.store.list_chapters(series_id)}


def check(series_id: int) -> None:
    asyncio.run(main.downloader.check_files(series_id))


def last_event(series_id: int) -> str:
    return main.store.list_events(series_id=series_id)[0]["message"]


def test_scan_lists_a_deleted_file_as_missing_without_downloading_it(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    series_id = add_files(library, "A", 1, 2)
    fake_scan(monkeypatch, [chapter(number, url=f"https://weebcentral.com/chapters/A-{number}") for number in (1, 2)])
    (library / "A" / "2.cbz").unlink()

    request("POST", f"/api/series/{series_id}/check")

    assert statuses(series_id) == {"1": "downloaded", "2": "skipped"}
    [wanted] = main.store.list_wanted()
    assert (wanted["chapter_key"], wanted["error"]) == ("2", "The file is no longer on disk.")
    assert main.store.missing_file_counts() == {}

    # Later daily scans leave it alone too.
    for _ in range(2):
        request("POST", "/api/system/scan")
    assert statuses(series_id) == {"1": "downloaded", "2": "skipped"}

    assert request("POST", f"/api/series/{series_id}/download-missing").json() == {"queued": 1}
    assert statuses(series_id) == {"1": "downloaded", "2": "downloaded"}


def test_deleted_series_folder_is_noticed_when_its_neighbours_are_there(library: Path) -> None:
    lost, kept = add_files(library, "A", 1, 2), add_files(library, "B", 1)
    shutil.rmtree(library / "A")
    check(lost)
    check(kept)
    assert statuses(lost) == {"1": "skipped", "2": "skipped"}
    assert statuses(kept) == {"1": "downloaded"}


@pytest.mark.parametrize("folder_remains", [True, False])
def test_offline_drive_changes_nothing(library: Path, folder_remains: bool) -> None:
    series_id, other = add_files(library, "A", 1, 2), add_files(library, "B", 1)
    shutil.rmtree(library)
    if folder_remains:
        library.mkdir()
    check(series_id)
    check(other)
    assert statuses(series_id) == {"1": "downloaded", "2": "downloaded"}
    assert statuses(other) == {"1": "downloaded"}
    assert "2 files were not found, but the drive may be offline" in last_event(series_id)


def test_new_download_into_an_offline_drive_does_not_prove_it_is_back(library: Path) -> None:
    series_id = add_files(library, "A", 1)
    shutil.rmtree(library)
    add_files(library, "B", 1, saved=main.datetime.now(main.timezone.utc).isoformat(timespec="seconds"))
    check(series_id)
    assert statuses(series_id) == {"1": "downloaded"}


def test_series_on_its_own_drive_needs_proof_from_that_drive(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    series_id = add_files(library, "A", 1)
    add_files(library, "B", 1)
    (library / "A" / "1.cbz").unlink()
    monkeypatch.setattr(Path, "is_mount", lambda path: path == library / "A")
    check(series_id)
    assert statuses(series_id) == {"1": "downloaded"}


def test_read_errors_change_nothing(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    series_id = add_files(library, "A", 1, 2)

    def fail(path: Path, **_: object) -> None:
        raise OSError(5, "Input/output error")

    monkeypatch.setattr(missing_files.Path, "stat", fail)
    check(series_id)
    assert statuses(series_id) == {"1": "downloaded", "2": "downloaded"}


@pytest.mark.parametrize("file_remains", [True, False])
def test_only_the_last_chapter_saved_to_a_shared_path_can_have_the_file(
    library: Path, file_remains: bool
) -> None:
    series_id = add_files(library, "A", 1, 2, 3)
    add_files(library, "B", 1)
    shared = library / "A" / "Chapter {chapter.pad}.cbz"
    if file_remains:
        shared.write_bytes(b"x")
    main.store._conn.execute("UPDATE chapters SET cbz_path = ? WHERE series_id = ?", (str(shared), series_id))
    main.store._conn.execute(
        "UPDATE chapters SET downloaded_at = '2026-01-02T00:00:00+00:00' WHERE series_id = ? AND chapter_key = '2'",
        (series_id,),
    )
    check(series_id)
    last = "downloaded" if file_remains else "skipped"
    assert statuses(series_id) == {"1": "skipped", "2": last, "3": "skipped"}


def test_daily_scan_also_checks_files_of_paused_series(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_scan(monkeypatch, [])
    paused = add_files(library, "A", 1, 2)
    main.store.set_series_enabled(paused, False)
    (library / "A" / "1.cbz").unlink()
    request("POST", "/api/system/scan")
    assert statuses(paused) == {"1": "skipped", "2": "downloaded"}


def test_failed_download_does_not_claim_a_file_that_is_gone(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    series_id = add_files(library, "A", 1)
    (library / "A" / "1.cbz").unlink()

    async def refuse(url: str, request_delay: float = 0) -> None:
        raise ValueError("404")

    monkeypatch.setattr(scraper, "discover_page_images", refuse)
    [item] = main.store.list_chapters(series_id)
    request("POST", f"/api/chapters/{item['id']}/retry", params={"replace_file": True})
    assert statuses(series_id) == {"1": "failed"}


def write_comic(path: Path, series: str, number: str) -> None:
    info = f"<ComicInfo><Series>{series}</Series><Number>{number}</Number></ComicInfo>"
    with zipfile.ZipFile(path, "w") as archive:
        archive.writestr("001.jpg", b"x")
        archive.writestr("002.jpg", b"x")
        archive.writestr("ComicInfo.xml", info)


def test_files_under_the_current_name_are_linked_instead_of_missing(library: Path) -> None:
    series_id = add_files(library, "A", 1, 2, 3)
    add_files(library, "B", 1)
    main.store._conn.execute(
        "UPDATE chapters SET cbz_path = '/manga/D/A/Chapter {chapter.pad}.cbz' WHERE series_id = ?", (series_id,)
    )
    main.store.set_setting("default_naming_format", "{SeriesName} - Ch. {ChapterNumberPadded}")
    write_comic(library / "A" / "A - Ch. 0001.cbz", "A", "1")
    # A damaged file and one that holds another chapter are not trusted.
    (library / "A" / "A - Ch. 0002.cbz").write_bytes(b"broken")
    write_comic(library / "A" / "A - Ch. 0003.cbz", "A", "30")

    check(series_id)

    saved = {item["chapter_key"]: item for item in main.store.list_chapters(series_id)}
    assert (saved["1"]["status"], saved["1"]["page_count"], saved["1"]["error"]) == ("downloaded", 2, None)
    assert saved["1"]["cbz_path"] == str(library / "A" / "A - Ch. 0001.cbz")
    assert saved["1"]["file_size"] > 0
    assert (saved["2"]["status"], saved["3"]["status"]) == ("skipped", "skipped")


def test_file_that_comes_back_is_noticed(library: Path) -> None:
    series_id = add_files(library, "A", 1)
    add_files(library, "B", 1)
    main.store.set_setting("default_naming_format", "{SeriesName} - Ch. {ChapterNumberPadded}")
    path = library / "A" / "1.cbz"
    path.unlink()
    check(series_id)
    assert statuses(series_id) == {"1": "skipped"}
    write_comic(library / "A" / "A - Ch. 0001.cbz", "A", "1")
    check(series_id)
    assert statuses(series_id) == {"1": "downloaded"}


def test_wanted_chapters_that_are_not_on_the_list_and_have_no_file_are_forgotten(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    series_id = add_files(library, "A", 1, 2, 3, 4)
    add_files(library, "B", 1)
    rows = {item["chapter_key"]: item["id"] for item in main.store.list_chapters(series_id)}
    main.store._conn.execute("UPDATE chapters SET cbz_path = NULL, downloaded_at = NULL WHERE id = ?", (rows["4"],))
    main.store.set_chapter_status(rows["4"], "failed", error="404")
    for number in (1, 2):
        (library / "A" / f"{number}.cbz").unlink()
    fake_scan(monkeypatch, [chapter(2, url="https://weebcentral.com/chapters/A-2")])

    request("POST", f"/api/series/{series_id}/check")

    # 1 and 4 are on no list and have no file. 3 is on no list either, but its file is kept.
    assert statuses(series_id) == {"2": "skipped", "3": "downloaded"}
    assert (library / "A" / "3.cbz").exists()


def test_nothing_is_forgotten_when_a_source_does_not_answer(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def discover(url: str, **_: object) -> tuple[str, list[dict[str, object]]]:
        if "backup" in url:
            raise ValueError("offline")
        return url, [chapter(2)]

    monkeypatch.setattr(scraper, "discover_chapters", discover)
    series_id = add_series(backup_source_urls=["https://weebcentral.com/series/backup"])
    [row] = main.store.upsert_chapters(series_id, [chapter(1)], "pending")
    main.store.set_chapter_status(row["id"], "failed", error="404")
    request("POST", f"/api/series/{series_id}/check")
    assert statuses(series_id) == {"1": "failed", "2": "downloaded"}


def test_new_chapters_use_a_file_that_is_already_there(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    main.store.set_setting("default_naming_format", "{SeriesName} - Ch. {ChapterNumberPadded}")
    series_id = add_series("A", folder=str(library / "A"))
    (library / "A").mkdir(parents=True)
    write_comic(library / "A" / "A - Ch. 0001.cbz", "A", "1")
    before = (library / "A" / "A - Ch. 0001.cbz").read_bytes()
    fake_scan(monkeypatch, [chapter(1), chapter(2)])
    request("POST", f"/api/series/{series_id}/check")
    assert statuses(series_id) == {"1": "downloaded", "2": "downloaded"}
    assert (library / "A" / "A - Ch. 0001.cbz").read_bytes() == before
    events = [item["message"] for item in main.store.list_events(series_id=series_id)]
    assert "Discovered 2 new chapter(s): 1 already on disk, 1 queued." in events


def test_old_files_are_listed_first_and_only_those_can_be_deleted(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    main.store.set_setting("default_naming_format", "{SeriesName} - Ch. {ChapterNumberPadded}")
    series_id = add_files(library, "A", 1, 2, 3)
    folder = library / "A"
    # 5 was left without a record. 2 has a second copy, and the note has no clear number.
    for name in ("A - Ch. 0005.cbz", "A - Ch. 0002.cbz", "Artbook.cbz", "cover.jpg", "A - Ch. S2-0001.cbz"):
        (folder / name).write_bytes(b"x")
    fake_scan(monkeypatch, [chapter(1), chapter(2), {**chapter("S2-1"), "title": "Chapter 1 S2"}])
    path = f"/api/series/{series_id}/old-files"

    listed = request("GET", path).json()
    assert listed["files"] == ["3.cbz", "A - Ch. 0005.cbz"]
    assert (folder / "3.cbz").exists()

    for wrong in (["1.cbz"], ["../B/1.cbz"], ["3.cbz", "1.cbz"]):
        request("GET", path)
        assert request("POST", f"{path}/delete", json={"files": wrong}).status_code == 409
    assert (folder / "3.cbz").exists()
    # Without a fresh list, nothing can be deleted.
    assert request("POST", f"{path}/delete", json={"files": ["3.cbz"]}).status_code == 409

    request("GET", path)
    assert request("POST", f"{path}/delete", json={"files": listed["files"]}).json() == {"deleted": 2}
    assert sorted(item.name for item in folder.iterdir()) == [
        "1.cbz", "2.cbz", "A - Ch. 0002.cbz", "A - Ch. S2-0001.cbz", "Artbook.cbz", "cover.jpg",
    ]
    assert statuses(series_id) == {"1": "downloaded", "2": "downloaded"}


def test_old_files_are_not_guessed_when_a_source_fails(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def fail(url: str, **_: object) -> None:
        raise ValueError("offline")

    monkeypatch.setattr(scraper, "discover_chapters", fail)
    series_id = add_files(library, "A", 1)
    assert request("GET", f"/api/series/{series_id}/old-files").status_code == 409
    assert (library / "A" / "1.cbz").exists()
