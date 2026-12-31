from __future__ import annotations

import pytest
from test_reliability import chapter, library, request  # noqa: F401 - library is a fixture
from test_site_limits import refusal

from app import main, scraper
from app.source_compare import SourceCompare, recommend

ATSU, WEEB, MANGACK, SUSHI = (
    "https://atsu.moe/manga/a",
    "https://weebcentral.com/series/a",
    "https://mangack.com/manga/a",
    "https://mangasushi.org/manga/a",
)


def numbers(last: int, first: int = 1) -> list[str]:
    return [str(number) for number in range(first, last + 1)]


def roles(found: dict) -> dict[str, str]:
    return {item["url"]: item["role"] for item in found["sources"]}


def notes(found: dict) -> dict[str, str]:
    return {item["url"]: item["note"] for item in found["sources"]}


def test_recommends_main_backups_and_bulk_source() -> None:
    by_season = [*numbers(24), *(f"S2-{number}" for number in range(1, 105))]
    found = recommend(
        {WEEB: by_season, SUSHI: numbers(119), MANGACK: numbers(126), ATSU: numbers(128)}, {"atsu.moe"}
    )
    assert roles(found) == {WEEB: "", SUSHI: "backup", MANGACK: "backup", ATSU: "main"}
    assert (found["main"], found["bulk"], found["most_complete"]) == (ATSU, MANGACK, ATSU)
    assert notes(found) == {
        WEEB: "Numbers it by season, so only 24 of the 128 match.",
        SUSHI: "Has 119 of the 128, with the same numbers.",
        MANGACK: "Has 126 of the 128, with the same numbers.",
        ATSU: "128 chapters, newest 128.",
    }


def test_newer_chapters_win_over_a_few_gaps_but_not_over_a_short_list() -> None:
    gaps = [number for number in numbers(130) if number not in {"7", "8", "9", "10", "11"}]
    found = recommend({WEEB: numbers(128), MANGACK: gaps, SUSHI: numbers(140, first=131)}, set())
    assert (found["main"], found["bulk"], found["most_complete"]) == (MANGACK, "", "")
    assert roles(found)[SUSHI] == ""


def test_one_wrong_number_does_not_make_a_site_the_newest() -> None:
    assert recommend({WEEB: numbers(50), MANGACK: [*numbers(49), "2024"]}, set())["main"] == WEEB


def test_equal_sites_keep_their_order_and_short_lists_are_no_backup() -> None:
    found = recommend({MANGACK: numbers(100), WEEB: numbers(100), SUSHI: numbers(20)}, {"mangack.com"})
    assert (found["main"], found["bulk"]) == (MANGACK, WEEB)
    assert notes(found)[SUSHI] == "Has only 20 of the 100."


def test_unreadable_sites() -> None:
    found = recommend({MANGACK: None, WEEB: ["1"], SUSHI: []}, set())
    assert roles(found) == {MANGACK: "", WEEB: "main", SUSHI: ""}
    assert notes(found) == {
        MANGACK: "Its chapter list could not be read.",
        WEEB: "1 chapter, newest 1.",
        SUSHI: "It lists no chapters.",
    }
    assert recommend({MANGACK: None}, set())["main"] == ""


def test_compare_reads_each_list_once_and_pauses_a_site_that_refuses(library, monkeypatch) -> None:  # noqa: F811
    monkeypatch.setattr(main, "source_compare", SourceCompare())
    asked: list[str] = []

    async def discover(url: str, **_: object) -> tuple[str, list[dict[str, object]]]:
        asked.append(url)
        if url == ATSU:
            raise refusal()
        return url, [chapter(number) for number in range(1, 5)]

    monkeypatch.setattr(scraper, "discover_chapters", discover)
    for _ in range(2):
        found = request("POST", "/api/discover/compare", json={"urls": [ATSU, WEEB, MANGACK]}).json()
        assert roles(found) == {ATSU: "", WEEB: "main", MANGACK: "backup"}
    assert sorted(asked) == sorted([ATSU, WEEB, MANGACK])
    assert "atsu.moe" in main.downloader.site_limits.paused()
    assert request("POST", "/api/discover/compare", json={"urls": ["https://unknown.example/a"]}).status_code == 422


def test_more_sources_have_the_same_title_and_skip_known_sites(library, monkeypatch) -> None:  # noqa: F811
    asked: list[str] = []

    async def search(query: str, *, provider: str, family: str, site: dict) -> list[scraper.SourceSearchCandidate]:
        asked.append(site["domain"])
        if site["domain"] == "manhwaz.com":
            raise ValueError("down")
        titles = {"mangasushi.org": ["Example (Color)", "Example!"], "mangack.com": ["Another example"]}
        return [
            scraper.SourceSearchCandidate(title, f"https://{site['domain']}/{index}", 1, site["name"], site["domain"], provider, family)
            for index, title in enumerate(titles.get(site["domain"], []))
        ]

    async def atsumaru(query: str, limit: int = 8) -> list[dict[str, object]]:
        return [{"title": "Beispiel", "titles": ["Example"], "url": ATSU, "format": "Manga"}]

    monkeypatch.setattr(scraper, "search_supported_site", search)
    monkeypatch.setattr(scraper, "search_atsumaru_catalog", atsumaru)

    def more(*urls: str) -> list[tuple[str, str]]:
        answer = request("POST", "/api/discover/more", json={"titles": ["Example"], "urls": urls}).json()
        return [(item["site_name"], item["url"]) for item in answer["sources"]]

    assert more(WEEB) == [("Atsumaru", ATSU), ("MangaSushi", "https://mangasushi.org/1")]
    assert "weebcentral.com" not in asked
    assert "nhentai.net" not in asked
    assert len(asked) + 2 == request("GET", "/api/meta").json()["searched_site_count"]
    asked.clear()
    assert more(ATSU) == [("MangaSushi", "https://mangasushi.org/1")]
    assert more("https://nhentai.net/g/1/") == []


@pytest.mark.parametrize("count", [0, 9])
def test_compare_needs_one_to_eight_links(library, count: int) -> None:  # noqa: F811
    links = [f"{WEEB}{index}" for index in range(count)]
    assert request("POST", "/api/discover/compare", json={"urls": links}).status_code == 422
