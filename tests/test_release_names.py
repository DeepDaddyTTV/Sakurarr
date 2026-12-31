from __future__ import annotations

import pytest

from app.release_names import chapters_by_page, complete_volumes, natural_key, read_release

KNOWN = [str(number) for number in range(1, 88)]
VOLUMES = {"1": [str(n) for n in range(1, 10)], "2": [str(n) for n in range(10, 20)], "3": [str(n) for n in range(20, 30)]}


def read(name: str, titles=("Salt and Cinder",), known=KNOWN):
    return read_release(name, list(titles), VOLUMES, known)


@pytest.mark.parametrize(
    ("name", "label", "count"),
    [
        ("Salt and Cinder v01-03 (Digital) (Lantern)", "Volumes 1–3", 29),
        ("Salt.and.Cinder.v01-v02.Digital.CBZ", "Volumes 1–2", 19),
        ("[Lantern] Salt & Cinder Vol. 2 [CBZ]", "Volume 2", 10),
        ("Salt and Cinder / Shio to Cinder v01 + v03", "Volumes 1 and 3", 19),
        ("Salt and Cinder 001-040 (web)", "Chapters 1–40", 40),
        ("Salt and Cinder c030-c035", "Chapters 30–35", 6),
        ("Salt and Cinder Chapter 41", "Chapter 41", 1),
        ("Salt and Cinder v01-03 + c030-032", "Volumes 1–3", 32),
    ],
)
def test_clear_names(name: str, label: str, count: int) -> None:
    found = read(name)
    assert (found.state, found.label, len(found.chapters)) == ("sure", label, count)


@pytest.mark.parametrize(
    ("name", "state", "reason"),
    [
        ("Salt and Cinder Omnibus 1 (Digital)", "unsure", "omnibus"),
        ("Salt and Cinder 01-12", "unsure", "volumes or chapters"),
        ("Salt and Cinder v01-09", "unsure", "not known yet"),
        ("Salt and Cinder of the North v01", "unsure", "another series"),
        ("Salt and Cinder v01-02 (French)", "unsure", "language"),
        ("Salt and Cinder v01 Full Color", "unsure", "edition"),
        ("Salt and Cinder Vol 1-3 PDF", "unusable", "PDF"),
        ("Salt and Cinder Light Novel v01-03", "unusable", "novel"),
    ],
)
def test_names_that_need_care(name: str, state: str, reason: str) -> None:
    found = read(name)
    assert found.state == state
    assert reason in found.reason


def test_other_series_are_left_out() -> None:
    assert read("Pepper and Cinder v01-03") is None
    assert read("The Salt and Cinder Cookbook") is None


def test_digits_in_the_title_are_not_numbers() -> None:
    found = read("20th Century Boys v01", titles=["20th Century Boys"])
    assert found.volumes == ["1"]
    found = read("Area 51 v02 (Digital)", titles=["Area 51"])
    assert (found.state, found.volumes) == ("sure", ["2"])


def test_pages_are_sorted_by_the_chapter_in_their_names() -> None:
    pages = ["000 cover.jpg"]
    pages += [f"Salt - c{chapter:03d} (v01) - p{page:03d} [dig].jpg" for chapter in (1, 2) for page in range(8)]
    pages += ["Salt - c002x1 (v01) - p016 [dig].jpg"]
    found = chapters_by_page(sorted(pages, key=natural_key), KNOWN)
    assert {key: len(names) for key, names in found.items()} == {"1": 9, "2": 9}


def test_pages_that_do_not_say_are_not_split() -> None:
    assert chapters_by_page([f"{n:03d}.jpg" for n in range(200)], KNOWN) is None
    # Every page naming the same chapter says nothing about where chapters start.
    assert chapters_by_page([f"c001/{n:03d}.jpg" for n in range(20)], KNOWN) is None
    # Numbers that go down again are not chapter numbers.
    assert chapters_by_page(["c001-p1.jpg", "c002-p1.jpg", "c001-p2.jpg"], KNOWN) is None


def test_volume_lists_with_holes_are_not_trusted() -> None:
    listed = {"1": ["1", "9"], "2": ["10", "19"], "3": ["22", "29"], "4": ["30"], "none": ["80"]}
    found = complete_volumes(listed, KNOWN)
    # 20 and 21 are missing, so neither side of the hole is certain.
    assert list(found) == ["1", "4"]
    assert found["1"] == [str(n) for n in range(1, 10)]
