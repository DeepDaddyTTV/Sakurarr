from __future__ import annotations

import asyncio
import sqlite3
from pathlib import Path

import pytest

from app import catalog, main, scraper
from app.store import Store
from tests.test_reliability import add_series, chapter, library, request  # noqa: F401

ADULT_SITE = {"name": "Adult Site", "domain": "adult.example", "aliases": ["adult-too.example"], "nsfw": True}


@pytest.fixture
def adult_site(monkeypatch: pytest.MonkeyPatch) -> None:
    group = {"provider": "adult", "family": "Adult", "sites": (ADULT_SITE,)}
    monkeypatch.setattr(scraper, "SUPPORTED_SOURCE_GROUPS", (*scraper.SUPPORTED_SOURCE_GROUPS, group))


def marked(series_id: int) -> bool:
    return next(item for item in request("GET", "/api/series").json()["series"] if item["id"] == series_id)["nsfw"]


def edit(series_id: int, **changes: object) -> None:
    series = main.store.get_series(series_id)
    body = {name: series[name] for name in ("title", "source_url", "folder", "metadata_provider", "metadata_id")}
    assert request("PUT", f"/api/series/{series_id}", json={**body, "enabled": False, **changes}).status_code == 200


def test_only_all_adult_sites_mark_a_series(library: Path, adult_site: None) -> None:
    assert scraper.is_nsfw_source("https://www.adult.example/series/1")
    assert scraper.is_nsfw_source("https://adult-too.example/series/1")
    assert not scraper.is_nsfw_source("https://notadult.example/series/1")
    assert not scraper.is_nsfw_source("https://weebcentral.com/series/A")
    assert marked(add_series("Main", source_url="https://adult.example/1"))
    assert marked(add_series("Backup", backup_source_urls=["https://adult.example/2"]))
    assert not marked(add_series("Neither"))


def test_your_choice_beats_the_automatic_one(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    async def nothing(*_: object, **__: object) -> dict[int, object]:
        return {}

    monkeypatch.setattr(catalog, "publication_info", nothing)
    series_id = add_series(metadata_provider="anilist", metadata_id="7")
    main.store.set_publication_info(series_id, "", "", True)
    assert marked(series_id)
    edit(series_id, nsfw_choice="no")
    assert not marked(series_id)
    edit(series_id, title="Renamed")
    assert not marked(series_id), "an edit that does not mention it keeps the choice"
    assert main.store.get_series(series_id)["nsfw_detected"]
    edit(series_id, nsfw_choice="auto")
    assert marked(series_id)
    main.store.set_publication_info(series_id, "ended", "Manga")
    assert marked(series_id), "a catalog that does not say changes nothing"
    edit(series_id, metadata_id="8")
    assert not marked(series_id), "another match starts over"
    edit(series_id, nsfw_choice="yes")
    assert marked(series_id)
    assert request("PUT", f"/api/series/{series_id}", json={"title": "A", "source_url": "https://weebcentral.com/a", "nsfw_choice": "maybe"}).status_code == 422


def test_catalogs_mark_adult_series(library: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    by_id = {name: add_series(name, metadata_provider="anilist", metadata_id=number) for name, number in (("Adult", "1"), ("Other", "2"))}
    by_genre = {name: add_series(name, metadata_provider="mangaupdates", metadata_id=name) for name in ("Hentai", "Ecchi", "Mature")}
    by_title = add_series("Guessed")

    async def search(title: str, limit: int = 8) -> list[dict[str, object]]:
        item = {"id": 5, "title": {"english": title}, "isAdult": True, "format": "MANGA"}
        return [{**scraper.anilist_catalog_match(item), "match_score": 3}]

    async def record(url: str) -> dict[str, object]:
        return {"type": "Manga", "genres": [{"genre": "Drama"}, {"genre": url.rsplit("/", 1)[-1]}]}

    monkeypatch.setattr(catalog, "TITLE_LOOKUP_DELAY", 0)
    monkeypatch.setattr(scraper, "fetch_anilist_entries_with_requests", lambda ids: [{"id": number, "isAdult": number == 1} for number in ids])
    monkeypatch.setattr(scraper, "search_anilist_catalog", search)
    monkeypatch.setattr(scraper, "fetch_json", record)
    asyncio.run(main.refresh_publication_info())
    assert main.store.nsfw_series_ids() == {by_id["Adult"], by_genre["Hentai"], by_title}


def test_hidden_series_leave_every_list_and_count(library: Path) -> None:
    plain, hidden = add_series("Plain"), add_series("Hidden", nsfw_choice="yes")
    for series_id in (plain, hidden):
        main.store.upsert_chapters(series_id, [chapter(1, url=f"https://weebcentral.com/{series_id}/1")], "failed")
        main.store.upsert_chapters(series_id, [chapter(2, url=f"https://weebcentral.com/{series_id}/2")], "pending")
    main.store.add_event(None, None, "info", "About no series.")

    def seen(query: str) -> tuple[object, ...]:
        get = lambda path: request("GET", f"{path}?{query}").json()  # noqa: E731
        status, queue = get("/api/status"), get("/api/queue")
        return (
            {item["series_id"] for item in get("/api/wanted")["chapters"]},
            {item["series_id"] for item in queue["pending"]},
            {item["series_id"] for item in get("/api/events")["events"]},
            (status["wanted"], status["queue"], queue["pending_count"]),
        )

    assert seen("") == ({plain, hidden}, {plain, hidden}, {plain, hidden, None}, (2, 2, 2))
    assert seen("hide_nsfw=true") == ({plain}, {plain}, {plain, None}, (1, 1, 1))


def test_backups_keep_the_marking(library: Path, tmp_path: Path) -> None:
    found, chosen = add_series("Found"), add_series("Chosen", nsfw_choice="yes")
    main.store.set_publication_info(found, "", "", True)
    copy = Store(tmp_path / "copy.db")
    snapshot = main.store.export_library_snapshot()
    copy.import_library_snapshot(snapshot)
    assert copy.nsfw_series_ids() == {found, chosen}
    for row in snapshot["series"]:
        del row["nsfw"], row["nsfw_choice"]
    copy.import_library_snapshot(snapshot)
    assert copy.nsfw_series_ids() == set(), "backups from before 2.12.0 still restore"


def test_an_older_library_is_looked_up_again_once(tmp_path: Path) -> None:
    path = tmp_path / "app.db"
    old = Store(path)
    series_id = old.create_series({"title": "A", "source_url": "https://weebcentral.com/a", "folder": "A", "check_interval_minutes": 60})["id"]
    old.set_publication_info(series_id, "ongoing", "Manga")
    old._conn.close()
    with sqlite3.connect(path) as raw:
        raw.execute("ALTER TABLE series DROP COLUMN nsfw")
        raw.execute("ALTER TABLE series DROP COLUMN nsfw_choice")
    raw.close()
    upgraded = Store(path)
    assert upgraded.get_series(series_id)["metadata_checked_at"] is None
    assert not upgraded.get_series(series_id)["nsfw"]
    upgraded.set_publication_info(series_id, "ongoing", "Manga", True)
    upgraded._conn.close()
    assert Store(path).get_series(series_id)["metadata_checked_at"], "only the first start asks again"
