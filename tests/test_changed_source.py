from __future__ import annotations

from pathlib import Path

import pytest

from app import main, scraper
from tests.test_reliability import add_series, chapter, fake_scan, library, request

__all__ = ["library"]

OLD_SITE = "https://manhwaz.com/webtoon/example"
NEW_SITE = "https://atsu.moe/manga/new"


def add_old_chapters(series_id: int, *numbers: int, status: str = "failed") -> None:
    listed = [chapter(number, url=f"{OLD_SITE}/chapter-{number}") for number in numbers]
    for item in main.store.upsert_chapters(series_id, listed, "pending"):
        main.store.set_chapter_status(int(item["id"]), status, error="404 Not Found")


def new_chapter(number: int) -> dict[str, object]:
    return chapter(number, url=f"https://atsu.moe/read/new/{number}")


def chapters_by_key(series_id: int) -> dict[str, dict[str, object]]:
    return {item["chapter_key"]: item for item in main.store.list_chapters(series_id)}


def save(series_id: int, **changes: object) -> None:
    series = main.store.get_series(series_id)
    payload = {
        name: series[name]
        for name in ("title", "source_url", "backup_source_urls", "folder", "enabled", "backfill_existing")
    }
    assert request("PUT", f"/api/series/{series_id}", json={**payload, **changes}).status_code == 200


def refuse_old_site(monkeypatch: pytest.MonkeyPatch) -> None:
    async def pages(url: str, request_delay: float = 0) -> list[dict[str, object]]:
        if url.startswith(OLD_SITE):
            raise ValueError("404 Not Found")
        return [{"url": f"{url}/0.jpg"}]

    monkeypatch.setattr(scraper, "discover_page_images", pages)


def test_changing_the_source_downloads_failed_chapters_from_it(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    refuse_old_site(monkeypatch)
    fake_scan(monkeypatch, [new_chapter(268)])
    series_id = add_series(source_url=OLD_SITE)
    add_old_chapters(series_id, 268)

    save(series_id, source_url=NEW_SITE)

    saved = chapters_by_key(series_id)["268"]
    assert (saved["status"], saved["error"]) == ("downloaded", None)
    assert saved["source_url"] == "https://atsu.moe/read/new/268"


def test_changing_the_source_of_a_paused_series_downloads_nothing(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake_scan(monkeypatch, [new_chapter(268), new_chapter(269)])
    series_id = add_series(source_url=OLD_SITE, enabled=False)
    add_old_chapters(series_id, 268)

    save(series_id, source_url=NEW_SITE)

    saved = chapters_by_key(series_id)
    assert saved["268"]["source_url"] == "https://atsu.moe/read/new/268"
    assert (saved["268"]["status"], saved["269"]["status"]) == ("failed", "skipped")


def test_saving_other_settings_does_not_scan(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    fake_scan(monkeypatch, [new_chapter(1)])
    series_id = add_series(source_url=NEW_SITE)
    save(series_id, title="Renamed")
    assert main.store.list_chapters(series_id) == []


def test_retry_uses_the_current_source_instead_of_the_old_address(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    refuse_old_site(monkeypatch)
    fake_scan(monkeypatch, [new_chapter(268), new_chapter(269)])
    series_id = add_series(source_url=NEW_SITE)
    add_old_chapters(series_id, 268)

    request("POST", f"/api/chapters/{chapters_by_key(series_id)['268']['id']}/retry")

    saved = chapters_by_key(series_id)
    assert saved["268"]["status"] == "downloaded"
    assert saved["268"]["source_url"] == "https://atsu.moe/read/new/268"
    # Retrying one chapter does not add the others.
    assert list(saved) == ["268"]


def test_retry_says_when_no_current_source_has_the_chapter(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    refuse_old_site(monkeypatch)
    fake_scan(monkeypatch, [new_chapter(1)])
    series_id = add_series(source_url=NEW_SITE)
    add_old_chapters(series_id, 268)

    request("POST", f"/api/chapters/{chapters_by_key(series_id)['268']['id']}/retry")

    saved = chapters_by_key(series_id)["268"]
    assert saved["status"] == "failed"
    assert "not found on the series' current sources" in saved["error"]
    assert "manhwaz.com" in saved["error"] and "404" in saved["error"]


def test_chapters_on_a_backup_source_are_not_looked_up_again(
    library: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    async def discover(url: str, **_: object) -> None:
        raise AssertionError("The chapter list was read again.")

    monkeypatch.setattr(scraper, "discover_chapters", discover)
    series_id = add_series(source_url=NEW_SITE, backup_source_urls=["https://www.manhwaz.com/webtoon/example"])
    add_old_chapters(series_id, 268)
    request("POST", f"/api/chapters/{chapters_by_key(series_id)['268']['id']}/retry")
    assert chapters_by_key(series_id)["268"]["status"] == "downloaded"
