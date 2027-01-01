"""Finds series folders on disk and works out which chapter each comic file holds."""

from __future__ import annotations

import os
import re
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Iterable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import scraper
from .store import canonical_chapter_key

PAGE_SUFFIXES = {".jpg", ".jpeg", ".png", ".webp", ".gif", ".avif"}
# Added to the name of every loose page in the work folder. That folder can be inside the library,
# and a reader such as Kavita would list each picture there as a chapter.
UNFINISHED = ".part"
SEARCH_DEPTH = 4
SYSTEM_FOLDERS = {"@eadir", "#recycle", "$recycle.bin", "system volume information", "lost+found"}

BRACKETS = re.compile(r"\[[^\]]*\]|\([^)]*\)|\{[^}]*\}")
CHAPTER_LETTER = re.compile(r"\bc\.?\s*(\d+(?:\.\d+)?)", re.IGNORECASE)
SEASON_PREFIX = re.compile(r"\bS(\d{1,2})[\s._-]*(?:c(?:h(?:apter)?)?\.?\s*)?0*(\d+(?:\.\d+)?)\b", re.IGNORECASE)
VOLUME = re.compile(r"\b(?:v|vol\.?|volume)\s*\d", re.IGNORECASE)
RELEASE_VERSION = re.compile(r"(?<=\d)\s*v\d+\b", re.IGNORECASE)
CHAPTER_RANGE = re.compile(r"(?<![\w.])0*(\d{1,5})\s*[-–+&]\s*0*(\d{1,5})$")
MAX_RANGE = 20
SPECIAL_EDITION = re.compile(r"\b(?:full[\s-]*)?colou?r(?:ed|s)?\b", re.IGNORECASE)
# A folder inside a series folder, such as "Volume 2", says nothing about the title.
PART_FOLDER = re.compile(r"(?:v|vol\.?|volumes?|seasons?|s|parts?|chapters?|ch\.?)[\s._-]*\d*", re.IGNORECASE)


@dataclass
class FolderScan:
    """What a look through the library folders found."""

    folders: dict[Path, list[str]] = field(default_factory=dict)
    unreadable: list[Path] = field(default_factory=list)
    # A drive that is offline often looks like an empty library folder.
    empty_roots: list[Path] = field(default_factory=list)


@dataclass(frozen=True)
class FileInfo:
    """What was read from inside a comic. No pages means it is damaged or empty."""

    pages: int = 0
    series: str = ""
    volume: str = ""
    number: str = ""


def find_comic_folders(roots: Iterable[Path], skip: Iterable[Path] = ()) -> FolderScan:
    """List every folder that holds CBZ files. Only names are read, no file is opened."""
    scan = FolderScan()
    skipped = {path.resolve() for path in skip}

    def look(folder: Path, depth: int, is_root: bool) -> None:
        names: list[str] = []
        children: list[Path] = []
        try:
            with os.scandir(folder) as entries:
                for entry in entries:
                    if entry.name.startswith(".") or entry.name.casefold() in SYSTEM_FOLDERS:
                        continue
                    if entry.is_symlink():
                        continue
                    if entry.is_dir():
                        children.append(Path(entry.path))
                    elif entry.name.lower().endswith(".cbz"):
                        names.append(entry.name)
        except OSError:
            scan.unreadable.append(folder)
            return
        if is_root and not names and not children:
            scan.empty_roots.append(folder)
            return
        if names and not is_root:
            scan.folders[folder] = sorted(names, key=str.casefold)
        if depth:
            for child in sorted(children):
                if child not in skipped:
                    look(child, depth - 1, False)

    for root in dict.fromkeys(path.resolve() for path in roots):
        if root not in scan.folders:
            look(root, SEARCH_DEPTH, True)
    return scan


def is_special_edition(folder: Path) -> bool:
    """A color edition has the title and numbers of the normal one, so neither can tell them apart."""
    return bool(SPECIAL_EDITION.search(folder.name))


def title_from_folder(folder: Path) -> str:
    """The series name in a folder name, without tags such as [Digital] or (2023)."""
    if PART_FOLDER.fullmatch(folder.name.strip()) and folder.parent.name:
        folder = folder.parent
    cleaned = BRACKETS.sub(" ", folder.name).replace("_", " ")
    cleaned = " ".join(cleaned.split()).strip(" -.")
    return (cleaned or folder.name)[:120]


def _without_title(stem: str, titles: Iterable[str]) -> str:
    """Drop the series name, whose own digits must not be read as a chapter number."""
    text = " ".join(BRACKETS.sub(" ", stem).replace("_", " ").split())
    for title in sorted({" ".join(str(item).replace("_", " ").split()) for item in titles if item}, key=len, reverse=True):
        match = re.match(rf"{re.escape(title)}(?=$|[\s\-:.#])", text, re.IGNORECASE)
        rest = text[match.end() :] if match else ""
        if match and rest.strip(" -:."):
            return rest.strip(" -:.")
    return text.strip()


def chapter_range(name: str, titles: Iterable[str] = ()) -> list[str]:
    """The chapters in a name such as "Title 237-238.cbz", or nothing for a single chapter."""
    text = _without_title(Path(name).stem, titles)
    match = CHAPTER_RANGE.search(text)
    if not match or VOLUME.search(text):
        return []
    first, last = int(match.group(1)), int(match.group(2))
    return [str(number) for number in range(first, last + 1)] if first < last <= first + MAX_RANGE else []


def chapter_in_name(name: str, titles: Iterable[str], known: Iterable[str]) -> str:
    """Read which chapter a file holds. An unclear name gives an empty text, never a guess.

    ``known`` are the chapter numbers of the series. They decide whether "S2 5" is
    chapter 5 or, in a series that starts over every season, S2-5.
    """
    known = set(known)
    text = _without_title(Path(name).stem, titles)
    if chapter_range(name, titles) or text.casefold() in {str(title).casefold() for title in titles}:
        return ""
    text = RELEASE_VERSION.sub("", text)
    season_number = SEASON_PREFIX.search(text)
    if season_number and int(season_number.group(1)) > 1:
        season, number = int(season_number.group(1)), season_number.group(2)
    else:
        marked = scraper.CHAPTER_NUMBER.search(text) or CHAPTER_LETTER.search(text)
        if marked:
            number = marked.group(1)
        elif VOLUME.search(text):
            return ""
        else:
            number, _ = scraper.parse_chapter_key(text, text)
        season_name = scraper.SEASON_NUMBER.search(text)
        season = int(season_name.group(1)) if season_name else 1
        if season_name and not marked and season_name.group(1).lstrip("0") == number:
            # The only number is the season's own.
            return ""
    if not re.fullmatch(r"\d+(?:\.\d+)?", number):
        # An extra counts only when the source calls it exactly the same.
        return number if number in known else ""
    number = canonical_chapter_key(number)
    if season > 1:
        restarted = f"S{season}-{number}"
        if restarted in known:
            return restarted
        if any(key.startswith("S") and re.match(r"S\d+-", key) for key in known):
            return ""
    return number


def by_preference(name: str) -> tuple[bool, int, str]:
    """Sort order for several files of one chapter: a plain name before a v2 or a copy."""
    return bool(RELEASE_VERSION.search(name)), len(name), name.casefold()


def chapters_in_names(names: Iterable[str], titles: Iterable[str], known: Iterable[str]) -> dict[str, list[str]]:
    """Sort file names by the chapter they hold, the best name first. Unclear names are left out."""
    titles, known = list(titles), {canonical_chapter_key(key) for key in known}
    found: dict[str, list[str]] = {}
    for name in sorted(names, key=by_preference):
        chapter = chapter_in_name(name, titles, known)
        if chapter:
            found.setdefault(chapter, []).append(name)
    return found


def extra_name(name: str, titles: Iterable[str]) -> str:
    """A label for a file that is on no chapter list, such as "Extra 1"."""
    return (_without_title(Path(name).stem, titles) or Path(name).stem)[:120]


def describe_numbers(numbers: Iterable[str]) -> str:
    """"chapters 1–236" for a folder, from the lowest to the highest number."""
    values = sorted({float(number) for number in numbers if re.fullmatch(r"\d+(?:\.\d+)?", number)})
    if not values:
        return ""
    first, last = f"{values[0]:g}", f"{values[-1]:g}"
    return f"chapter {first}" if first == last else f"chapters {first}–{last}"


def read_comic(path: Path) -> FileInfo:
    """Open a comic once for its page count and its own metadata."""
    try:
        with zipfile.ZipFile(path) as archive:
            names = archive.namelist()
            pages = sum(Path(name).suffix.lower() in PAGE_SUFFIXES for name in names)
            if "ComicInfo.xml" not in names:
                return FileInfo(pages)
            try:
                info = ET.fromstring(archive.read("ComicInfo.xml"))
            except (ET.ParseError, KeyError, RuntimeError):
                return FileInfo(pages)
    except (OSError, zipfile.BadZipFile, RuntimeError):
        return FileInfo()
    text = {name: str(info.findtext(name) or "").strip() for name in ("Series", "Volume", "Number")}
    return FileInfo(pages, text["Series"], text["Volume"], text["Number"])


def number_disagrees(info: FileInfo, chapter_key: Any) -> bool:
    """Tell whether a file's own metadata names a different chapter than its file name."""
    if not re.fullmatch(r"\d+(?:\.\d+)?", info.number):
        return False
    season = re.match(r"S(\d+)-", str(chapter_key))
    if season and info.volume.isdigit() and int(info.volume) != int(season.group(1)):
        return True
    number = re.sub(r"^S\d+-", "", str(chapter_key))
    return not re.fullmatch(r"\d+(?:\.\d+)?", number) or float(info.number) != float(number)


def name_chapters(keys: Iterable[str]) -> str:
    """"chapters 143 and 144", or a count when there are many."""
    names = sorted(
        {str(key) for key in keys},
        key=lambda key: (not re.match(r"S?\d", key), [float(part) for part in re.findall(r"\d+(?:\.\d+)?", key)]),
    )
    names = [name if re.match(r"S?\d", name) else name.replace("-", " ") for name in names]
    if len(names) == 1:
        return f"chapter {names[0]}"
    if len(names) <= 5:
        return f"chapters {', '.join(names[:-1])} and {names[-1]}"
    return f"{len(names):,} chapters"


def local_chapters(names: Iterable[str], titles: Iterable[str], known: Iterable[str]) -> list[dict[str, Any]]:
    """Describe files with a clear number as chapters, for a series that has no source."""
    titles, known = list(titles), {canonical_chapter_key(key) for key in known}
    chapters: list[dict[str, Any]] = []
    for name in sorted(names, key=by_preference):
        number = chapter_in_name(name, titles, known)
        if number:
            stem = Path(name).stem
            sort_key = float(number) if re.fullmatch(r"\d+(?:\.\d+)?", number) else 0.0
            chapters.append({"url": f"local://{name}", "chapter_key": number, "sort_key": sort_key, "title": stem, "name": name})
    if not known:
        chapters = scraper.separate_restarted_seasons(chapters)
    unique: dict[str, dict[str, Any]] = {}
    for chapter in chapters:
        if chapter["chapter_key"] not in known:
            unique.setdefault(str(chapter["chapter_key"]), chapter)
    return list(unique.values())
