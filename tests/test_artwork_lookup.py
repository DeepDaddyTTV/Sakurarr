from __future__ import annotations

import asyncio

import pytest

from app import scraper
from app.scraper import ArtworkMetadata

SERIES_URL = "https://atsu.moe/manga/example"


@pytest.fixture
def jikan_calls(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    calls: list[str] = []

    async def source(url: str) -> list[str]:
        return ["https://example.com/source.jpg"]

    async def nothing(title: str, source_url: str) -> ArtworkMetadata:
        return ArtworkMetadata()

    async def jikan(title: str, source_url: str, limit: int = 8) -> ArtworkMetadata:
        calls.append(title)
        return ArtworkMetadata(
            cover_image_url="https://example.com/jikan.jpg",
            hero_image_url="https://example.com/jikan.jpg",
            poster_choices=["https://example.com/jikan.jpg"],
        )

    monkeypatch.setattr(scraper, "extract_series_page_artwork", source)
    monkeypatch.setattr(scraper, "search_anilist_artwork", nothing)
    monkeypatch.setattr(scraper, "search_kitsu_artwork", nothing)
    monkeypatch.setattr(scraper, "search_jikan_artwork", jikan)
    monkeypatch.setattr(scraper, "ARTWORK_RESPONSE_CACHE", {})
    monkeypatch.setattr(scraper, "JIKAN_UNAVAILABLE_UNTIL", 0.0)
    return calls


def lookup(title: str = "Example", **options: bool) -> dict[str, object]:
    return asyncio.run(scraper.resolve_series_artwork(title, SERIES_URL, **options))


def test_a_found_cover_does_not_wait_for_jikan(jikan_calls: list[str]) -> None:
    result = lookup()
    assert result["cover_image_url"] == "https://example.com/source.jpg"
    assert result["lookup_complete"] is False
    assert jikan_calls == []


def test_the_poster_picker_still_gets_jikan_posters(jikan_calls: list[str]) -> None:
    lookup()
    result = lookup(more_choices=True)
    assert "https://example.com/jikan.jpg" in result["poster_choices"]
    assert result["cover_image_url"] == "https://example.com/source.jpg"
    lookup(more_choices=True)
    assert jikan_calls == ["Example"]


def test_jikan_is_asked_when_no_other_source_has_a_cover(
    jikan_calls: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def no_source(url: str) -> list[str]:
        return []

    monkeypatch.setattr(scraper, "extract_series_page_artwork", no_source)
    assert lookup()["cover_image_url"] == "https://example.com/jikan.jpg"


def test_jikan_is_skipped_for_a_while_after_it_fails(
    jikan_calls: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    async def down(title: str, source_url: str, limit: int = 8) -> ArtworkMetadata:
        jikan_calls.append(title)
        raise ConnectionError("down")

    monkeypatch.setattr(scraper, "search_jikan_artwork", down)
    assert lookup("First", more_choices=True)["cover_image_url"]
    lookup("Second", more_choices=True)
    assert jikan_calls == ["First"]

    monkeypatch.setattr(scraper, "JIKAN_UNAVAILABLE_UNTIL", 0.0)
    lookup("Second", more_choices=True)
    assert jikan_calls == ["First", "Second"]


def atsumaru_cover(monkeypatch: pytest.MonkeyPatch, poster: object) -> list[str]:
    async def fetch_json(url: str) -> dict[str, object]:
        assert url == "https://atsu.moe/api/manga/page?id=example"
        return {"mangaPage": {"title": "Example", "poster": poster}}

    async def fetch_html(url: str) -> str:
        return '<meta property="og:image" content="https://atsu.moe/api/rs/og/series/example.jpg?v=1">'

    monkeypatch.setattr(scraper, "fetch_json", fetch_json)
    monkeypatch.setattr(scraper, "fetch_html", fetch_html)
    return asyncio.run(scraper.extract_series_page_artwork(SERIES_URL))


def test_atsumaru_uses_the_poster_and_not_the_share_card(monkeypatch: pytest.MonkeyPatch) -> None:
    poster = {"image": "posters/abc.jpg", "largeImage": "posters/abc-large.avif"}
    assert atsumaru_cover(monkeypatch, poster) == ["https://cdn.atsu.moe/static/posters/abc-large.avif"]


def test_atsumaru_falls_back_to_the_original_poster(monkeypatch: pytest.MonkeyPatch) -> None:
    assert atsumaru_cover(monkeypatch, {"image": "posters/abc.jpg"}) == ["https://cdn.atsu.moe/static/posters/abc.jpg"]


def test_atsumaru_without_a_poster_leaves_it_to_the_other_lookups(monkeypatch: pytest.MonkeyPatch) -> None:
    assert atsumaru_cover(monkeypatch, None) == []
