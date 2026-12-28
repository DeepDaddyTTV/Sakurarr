from __future__ import annotations

from pathlib import Path

import pytest

from app.library_folders import (
    FileInfo,
    chapter_in_name,
    chapter_range,
    chapters_in_names,
    describe_numbers,
    find_comic_folders,
    local_chapters,
    number_disagrees,
    title_from_folder,
)


@pytest.mark.parametrize(
    ("name", "chapter"),
    [
        ("Harbor - Chapter 0005.cbz", "5"),
        ("Harbor 005.cbz", "5"),
        ("Harbor c012.5 (Digital).cbz", "12.5"),
        ("Harbor Ch.007v2 [Team 9].cbz", "7"),
        ("Harbor Vol. 2 Ch. 14.cbz", "14"),
        ("[Team 9] Harbor #21.cbz", "21"),
        ("Chapter 3 - 100 Days.cbz", "3"),
        # Nothing here says for certain which chapter it is.
        ("Harbor v03.cbz", ""),
        ("Harbor Volume 3.cbz", ""),
        ("Harbor Extra 1.cbz", ""),
        ("Harbor Season 2.cbz", ""),
        ("Artbook.cbz", ""),
        ("Harbor 237-238.cbz", ""),
    ],
)
def test_chapter_number_is_read_from_common_names(name: str, chapter: str) -> None:
    assert chapter_in_name(name, ["Harbor"], ["1", "2"]) == chapter


def test_digits_in_the_title_are_not_a_chapter() -> None:
    titles = ["Level 99 Hero"]
    assert chapter_in_name("Level 99 Hero 12.cbz", titles, []) == "12"
    assert chapter_in_name("Level 99 Hero.cbz", titles, ["99"]) == ""
    assert chapter_in_name("86 - 004.cbz", ["86"], []) == "4"


def test_seasons_that_start_over_need_a_season_in_the_name() -> None:
    known = ["1", "5", "S2-1", "S2-5"]
    assert chapter_in_name("Tower S2 5.cbz", ["Tower"], known) == "S2-5"
    assert chapter_in_name("Tower - Ch. S2-0005.cbz", ["Tower"], known) == "S2-5"
    assert chapter_in_name("Tower Season 2 Chapter 1.cbz", ["Tower"], known) == "S2-1"
    assert chapter_in_name("Tower Season 3 Chapter 1.cbz", ["Tower"], known) == ""
    # A series that keeps counting uses the plain number.
    assert chapter_in_name("Tower S2 105.cbz", ["Tower"], ["104", "105"]) == "105"


def test_file_with_two_chapters_and_two_files_for_one() -> None:
    assert chapter_range("Harbor 237-238.cbz", ["Harbor"]) == ["237", "238"]
    assert chapter_range("Harbor 12 - 2024.cbz", ["Harbor"]) == []
    assert chapters_in_names(["A 1 v2.cbz", "A 1.cbz"], ["A"], []) == {"1": ["A 1.cbz", "A 1 v2.cbz"]}


def test_metadata_that_names_another_chapter() -> None:
    assert not number_disagrees(FileInfo(3, "A", "", "05"), "5")
    assert number_disagrees(FileInfo(3, "A", "", "6"), "5")
    assert number_disagrees(FileInfo(3, "A", "3", "5"), "S2-5")
    assert not number_disagrees(FileInfo(3), "5")


def test_folder_titles_and_numbers() -> None:
    assert title_from_folder(Path("/manga/[Team] The_Harbor (2023)")) == "The Harbor"
    assert title_from_folder(Path("/manga/Harbor/Volume 2")) == "Harbor"
    assert title_from_folder(Path("/manga/[Oshi No Ko]")) == "[Oshi No Ko]"
    assert describe_numbers(["3", "1", "2.5"]) == "chapters 1–3"


def test_local_chapters_keep_seasons_apart() -> None:
    names = ["A Season 1 Ch 1.cbz", "A Season 2 Ch 1.cbz", "Artbook.cbz"]
    assert [item["chapter_key"] for item in local_chapters(names, ["A"], [])] == ["1", "S2-1"]


def test_only_real_series_folders_are_listed(tmp_path: Path) -> None:
    root, empty = tmp_path / "manga", tmp_path / "empty"
    empty.mkdir()
    for name in ("Manga/Harbor/1.cbz", ".work/2/1.cbz", "@eaDir/x/1.cbz", "work/9/1.cbz", "Notes/read.txt", "loose.cbz"):
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.touch()
    (root / "Linked").symlink_to(root / "Manga" / "Harbor")

    scan = find_comic_folders([root, empty, tmp_path / "gone"], [root / "work"])

    assert scan.folders == {root / "Manga" / "Harbor": ["1.cbz"]}
    assert scan.empty_roots == [empty]
    assert scan.unreadable == [tmp_path / "gone"]
