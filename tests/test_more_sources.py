from __future__ import annotations

import asyncio
import json
import unittest
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, patch

from app import catalog, scraper


def run(work):
    return asyncio.run(work)


def site(domain: str) -> dict[str, object]:
    return next(s for g in scraper.SUPPORTED_SOURCE_GROUPS for s in g["sites"] if s["domain"] == domain)


FOX_CHAPTERS = """
<dl><dt class="chtitle"><span>Volume 12</span>Chapter 5.1-88</dt>
<dd class="chlist"><a href="//m.fanfox.net/manga/example/v12/c088/1.html">Ch 88 <span>Dec 20, 2026</span></a>
<a href="//m.fanfox.net/manga/example/v12/c005.1/1.html">Ch 5.1</a>
<a href="//m.fanfox.net/manga/other/c003/1.html">Ch 3</a></dd></dl>
"""
HERE_CHAPTERS = """
<div class="manga-chapters"><ul><li><a href="//m.mangahere.cc/manga/example/c048/">C.48</a></li>
<li><a href="//m.mangahere.cc/manga/example/c001/">C.1</a></li></ul></div>
"""


class FoxTests(unittest.TestCase):
    def test_every_host_and_link_leads_to_the_phone_series_page(self) -> None:
        fetch = AsyncMock(return_value=HERE_CHAPTERS)
        for link in (
            "https://www.mangahere.cc/manga/example/",
            "https://m.mangahere.cc/manga/example/c048/",
            "https://mangahere.cc/roll_manga/example/c048/",
        ):
            with patch.object(scraper, "fetch_html", fetch):
                url, chapters = run(scraper.discover_chapters(link))
            self.assertEqual(url, "https://m.mangahere.cc/manga/example")
            self.assertEqual([c["chapter_key"] for c in chapters], ["1", "48"])
            fetch.assert_awaited_with("https://m.mangahere.cc/manga/example/")

    def test_fanfox_chapters_use_the_number_in_the_link(self) -> None:
        chapters = scraper.parse_fox_chapter_links(FOX_CHAPTERS, "https://m.fanfox.net/manga/example/")
        self.assertEqual([c["chapter_key"] for c in chapters], ["5.1", "88"])
        self.assertEqual(chapters[1]["title"], "Chapter 88")

    def test_pages_are_read_from_the_whole_chapter_view(self) -> None:
        html = """<img class="lazy" src="loading.gif"
          data-original="//zjcdn.mangafox.me/store/manga/1/12-088.0/compressed/pp_002.jpg?token=a&amp;ttl=9">
          <img data-original="//zjcdn.mangafox.me/store/manga/1/12-088.0/compressed/pp_001.jpg?token=b&amp;ttl=9">
          <img data-original="//example.com/ad.jpg">"""
        fetch = AsyncMock(return_value=html)
        with patch.object(scraper, "fetch_html", fetch):
            images = run(scraper.discover_page_images("https://m.fanfox.net/manga/example/v12/c088/1.html"))
        fetch.assert_awaited_with("https://m.fanfox.net/roll_manga/example/v12/c088/1.html")
        self.assertEqual([i["page_number"] for i in images], [1, 2])
        self.assertTrue(images[0]["url"].endswith("pp_002.jpg?token=a&ttl=9"))

    def test_mangahere_pages_address(self) -> None:
        fetch = AsyncMock(return_value="")
        with patch.object(scraper, "fetch_html", fetch):
            run(scraper.discover_page_images("https://m.mangahere.cc/manga/example/c048"))
        fetch.assert_awaited_with("https://m.mangahere.cc/roll_manga/example/c048/")

    def test_search_uses_full_titles(self) -> None:
        html = '<a href="/manga/second_life/" title="Second Life of Someone"></a><a href="/manga/second_life/c001/" title="Second Life Ch1">x</a>'
        with patch.object(scraper, "fetch_html", AsyncMock(return_value=html)):
            found = run(scraper.search_supported_site("second life", provider="fox", family="x", site=site("mangahere.cc")))
        self.assertEqual([(f.title, f.url) for f in found], [("Second Life of Someone", "https://m.mangahere.cc/manga/second_life")])


class OmegaTests(unittest.TestCase):
    def test_all_pages_are_read_and_paid_chapters_left_out(self) -> None:
        soon = (datetime.now(timezone.utc) + timedelta(hours=5)).isoformat()
        past = (datetime.now(timezone.utc) - timedelta(hours=5)).isoformat()
        answers = {
            "https://api.omegascans.org/series/example": {"id": 842, "title": "Example"},
            "https://api.omegascans.org/chapter/query?page=1&perPage=30&series_id=842": {
                "meta": {"last_page": 2},
                "data": [
                    {"chapter_name": "Chapter 4", "chapter_slug": "chapter-4", "price": 12, "free_at": soon},
                    {"chapter_name": "Chapter 3", "chapter_slug": "chapter-3", "price": 12, "free_at": None},
                    {"chapter_name": "Chapter 2", "chapter_slug": "chapter-2", "price": 12, "free_at": past},
                ],
            },
            "https://api.omegascans.org/chapter/query?page=2&perPage=30&series_id=842": {
                "meta": {"last_page": 2},
                "data": [{"chapter_name": "Chapter 1", "chapter_slug": "chapter-1", "price": 0}],
            },
        }
        with patch.object(scraper, "fetch_json", AsyncMock(side_effect=lambda url: answers[url])):
            url, chapters = run(scraper.discover_chapters("https://omegascans.org/series/example/chapter-1"))
        self.assertEqual(url, "https://omegascans.org/series/example")
        self.assertEqual([c["chapter_key"] for c in chapters], ["1", "2"])

    def test_a_broken_later_page_fails_instead_of_shortening_the_list(self) -> None:
        answers = [{"id": 1}, {"meta": {"last_page": 2}, "data": [{"chapter_slug": "chapter-2"}]}, {}]
        with patch.object(scraper, "fetch_json", AsyncMock(side_effect=answers)), self.assertRaises(ValueError):
            run(scraper.discover_chapters("https://omegascans.org/series/example"))

    def test_pages_and_paywall(self) -> None:
        images = scraper.parse_omega_page_images({"chapter": {"chapter_data": {"images": ["https://m.example/1.jpg"]}}})
        self.assertEqual(images[0]["url"], "https://m.example/1.jpg")
        with self.assertRaisesRegex(ValueError, "not free"):
            scraper.parse_omega_page_images({"paywall": True})


BOOK = """
<nav><a href="/category/9-lolicon">Lolicon</a></nav>
<h1 id="book-title">Example Book</h1><a href="/category/34-adult">Adult</a>%s
<select id="preview-chapter"><option data-read="/reader/12-example-book/117089/page-1">Chapter 1 - Part 7 (latest)</option></select>
"""


class HentaiHereTests(unittest.TestCase):
    def test_book_and_reader_links_list_the_chapters(self) -> None:
        pages = {
            "https://hentaihere.com/doujinshi/12-example-book": BOOK % "",
            "https://hentaihere.com/reader/12-example-book/117089/page-1": '<a href="/doujinshi/12-example-book">Back</a>',
        }
        for link in pages:
            with patch.object(scraper, "fetch_html", AsyncMock(side_effect=lambda url: pages[url])):
                url, chapters = run(scraper.discover_chapters(link))
            self.assertEqual(url, "https://hentaihere.com/doujinshi/12-example-book")
            self.assertEqual([(c["chapter_key"], c["title"]) for c in chapters], [("1", "Chapter 1 - Part 7")])

    def test_works_labelled_as_sexualizing_minors_are_refused(self) -> None:
        html = BOOK % '<a href="/category/9-lolicon">Lolicon</a>'
        with patch.object(scraper, "fetch_html", AsyncMock(return_value=html)), self.assertRaisesRegex(ValueError, "minors"):
            run(scraper.discover_chapters("https://hentaihere.com/doujinshi/12-example-book"))

    def test_pages(self) -> None:
        html = f"<script type='application/json' data-reader-data>{json.dumps({'images': ['https://x.example/0001.webp']})}</script>"
        images = scraper.parse_page_images(html, "https://hentaihere.com/reader/12-example-book/117089/page-1")
        self.assertEqual([(i["url"], i["extension_hint"]) for i in images], [("https://x.example/0001.webp", "webp")])


def gallery(tag: str = "full color") -> dict[str, object]:
    return {
        "title": {"pretty": "Example"},
        "tags": [{"name": tag}],
        "cover": {"path": "galleries/5/cover.webp"},
        "pages": [{"number": 2, "path": "galleries/5/2.webp"}, {"number": 1, "path": "galleries/5/1.webp"}],
    }


class NhentaiTests(unittest.TestCase):
    def test_a_gallery_is_one_chapter(self) -> None:
        with patch.object(scraper, "fetch_json", AsyncMock(return_value=gallery())):
            url, chapters = run(scraper.discover_chapters("https://nhentai.net/g/5/3/"))
            title = run(catalog.source_from_link("https://nhentai.net/g/5/"))["title"]
        self.assertEqual((url, len(chapters), title), ("https://nhentai.net/g/5", 1, "Example"))

    def test_pages_are_in_order(self) -> None:
        answers = [gallery(), {"image_servers": ["https://i1.nhentai.net"]}]
        with patch.object(scraper, "fetch_json", AsyncMock(side_effect=answers)):
            images = run(scraper.discover_page_images("https://nhentai.net/g/5"))
        self.assertEqual([i["url"][-20:] for i in images], ["et/galleries/5/1.webp"[-20:], "et/galleries/5/2.webp"[-20:]])

    def test_works_labelled_as_sexualizing_minors_are_refused(self) -> None:
        for tag in ("lolicon", "shotacon"):
            with patch.object(scraper, "fetch_json", AsyncMock(return_value=gallery(tag))), self.assertRaisesRegex(ValueError, "minors"):
                run(scraper.discover_chapters("https://nhentai.net/g/5/"))


class SiteListTests(unittest.TestCase):
    def test_adult_sites_are_marked(self) -> None:
        for link, adult in {
            "https://nhentai.net/g/5": True,
            "https://hentaihere.com/original/1-a": True,
            "https://omegascans.org/series/a": True,
            "https://m.mangahere.cc/manga/a": False,
            "https://fanfox.net/manga/a": False,
        }.items():
            self.assertEqual(scraper.is_nsfw_source(link), adult, link)

    def test_adult_sites_are_searched_only_when_nothing_else_answers(self) -> None:
        asked: list[str] = []
        answers: set[str] = {"fanfox.net"}

        async def search(query, *, provider, family, site):
            asked.append(site["domain"])
            if site["domain"] in answers:
                return [scraper.build_source_search_candidate(site, query, f"https://{site['domain']}/x", 99, provider, family)]
            return []

        with patch.object(scraper, "search_supported_site", search):
            run(scraper.search_supported_series("example"))
            self.assertNotIn("nhentai.net", asked)
            answers.clear()
            run(scraper.search_supported_series("example"))
        self.assertIn("nhentai.net", asked)


if __name__ == "__main__":
    unittest.main()
