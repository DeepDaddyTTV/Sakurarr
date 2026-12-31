"""Works out which chapters a torrent or Usenet release holds, from its name and its files' names."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Iterable
from dataclasses import dataclass, field

from .store import canonical_chapter_key

# Volume number -> the chapters in it.
VolumeMap = dict[str, list[str]]

BRACKETS = re.compile(r"\[[^\]]*\]|\([^)]*\)|\{[^}]*\}")
RANGE_SIGN = r"\s*(?:-|–|~|\bto\b)\s*"
VOLUMES = re.compile(
    rf"(?<![a-z0-9])(?:volumes?|vols?|v)[\s.]*0*(\d{{1,3}})(?:{RANGE_SIGN}(?:volumes?|vols?|v)?[\s.]*0*(\d{{1,3}}))?(?![\d.]*\d)",
    re.IGNORECASE,
)
CHAPTERS = re.compile(
    rf"(?<![a-z0-9])(?:chapters?|chap|ch|c)[\s.]*0*(\d{{1,4}}(?:\.\d+)?)(?:{RANGE_SIGN}(?:chapters?|chap|ch|c)?[\s.]*0*(\d{{1,4}}(?:\.\d+)?))?(?!\d)",
    re.IGNORECASE,
)
BARE_RANGE = re.compile(rf"(?<![\w.])(\d{{1,4}}){RANGE_SIGN}(\d{{1,4}})(?![\w])")
BARE_NUMBER = re.compile(r"(?<![\w.])\d{1,4}(?![\w])")
# One chapter number in a page or folder name, such as "c012", "c012x1" or "Chapter 12".
PAGE_CHAPTER = re.compile(
    r"(?:^|[\s_\-./\\\[(])(?:chapter|chap|ch|c)[\s._-]*0*(\d{1,4})(?:([.x])(\d{1,2}))?(?=$|[\s_\-./\\\])(])", re.IGNORECASE
)
COMIC_FORMAT = re.compile(r"\b(?:cbz|cbr|zip|rar)\b", re.IGNORECASE)
OTHER_FORMAT = re.compile(r"\b(pdf|epub|mobi|azw3|kfx)\b", re.IGNORECASE)
NOVEL = re.compile(r"\b(?:light novels?|web novels?|novels?|ln|audiobook|m4b|mp3)\b", re.IGNORECASE)
# Editions whose volume numbers or pages are not those of the normal one.
EDITION = re.compile(
    r"\b(omnibus|[23]-in-1|deluxe|collector'?s|kanzenban|bunkoban|perfect edition|fan[\s-]?colou?red|(?:full[\s-]*)?colou?r(?:ed)?)\b",
    re.IGNORECASE,
)
LANGUAGE = re.compile(
    r"\b(french|german|deutsch|spanish|español|italian|italiano|portuguese|polish|russian|japanese|raws?|chinese|korean|"
    r"indonesian|vietnamese|turkish|thai|arabic|vostfr)\b",
    re.IGNORECASE,
)
# Words between the title and the numbers that say nothing about the series.
FILLER = re.compile(r"\b(?:digital|manga|manhwa|manhua|complete|official|english|eng|batch|series|scans?|hq|web)\b", re.IGNORECASE)
MOST_VOLUMES = 200
MOST_CHAPTERS = 3000


@dataclass
class ReleaseContents:
    """What a name says. ``state`` is sure, unsure or unusable, and ``reason`` explains the last two."""

    volumes: list[str] = field(default_factory=list)
    chapters: list[str] = field(default_factory=list)
    state: str = "sure"
    reason: str = ""

    @property
    def label(self) -> str:
        parts = [describe_range("Volume", self.volumes)]
        if not self.volumes:
            parts = [describe_range("Chapter", self.chapters)]
        return ", ".join(filter(None, parts))


def title_key(value: str) -> str:
    """Compare titles without case, accents or punctuation."""
    plain = "".join(char for char in unicodedata.normalize("NFKD", value) if not unicodedata.combining(char))
    return " ".join(re.sub(r"[^\w]+", " ", plain.casefold().replace("&", " and ").replace("'", "").replace("’", "")).split())


def spaced(name: str) -> str:
    """Turn "Some.Title.v01" into words, and leave "Chapter 10.5" as it is."""
    if " " not in name.strip():
        name = re.sub(r"(?<!\d)\.|\.(?!\d)", " ", name)
    return " ".join(name.replace("_", " ").split())


def names_something_else(extra: str) -> bool:
    for pattern in (EDITION, LANGUAGE, NOVEL, OTHER_FORMAT, COMIC_FORMAT, FILLER):
        extra = pattern.sub(" ", extra)
    return bool(title_key(extra))


def describe_range(word: str, numbers: Iterable[str]) -> str:
    """"Volumes 1–6", "Volume 3" or "Chapters 1–9 and 12"."""
    values = sorted({float(number) for number in numbers if re.fullmatch(r"\d+(?:\.\d+)?", number)})
    if not values:
        return ""
    runs: list[list[float]] = []
    for value in values:
        if runs and value - runs[-1][1] <= 1:
            runs[-1][1] = value
        else:
            runs.append([value, value])
    names = [f"{first:g}" if first == last else f"{first:g}–{last:g}" for first, last in runs]
    if len(names) > 3:
        names = [f"{values[0]:g}–{values[-1]:g}"]
    text = names[0] if len(names) == 1 else f"{', '.join(names[:-1])} and {names[-1]}"
    return f"{word} {text}" if len(values) == 1 else f"{word}s {text}"


def chapters_between(first: str, last: str, known: Iterable[str]) -> list[str]:
    """The listed chapters from one number to another. Without a list, the whole numbers."""
    low, high = float(first), float(last)
    listed = [key for key in known if re.fullmatch(r"\d+(?:\.\d+)?", key) and low <= float(key) <= high]
    if listed:
        return sorted(listed, key=float)
    return [str(number) for number in range(int(low), int(high) + 1)] if high - low <= MOST_CHAPTERS else []


def volumes_in(text: str) -> list[str]:
    found: set[int] = set()
    for match in VOLUMES.finditer(text):
        first = int(match.group(1))
        last = int(match.group(2) or first)
        if first <= last <= first + MOST_VOLUMES:
            found.update(range(first, last + 1))
    return [str(number) for number in sorted(found)]


def chapters_in(text: str, known: Iterable[str]) -> list[str]:
    found: set[str] = set()
    for match in CHAPTERS.finditer(text):
        first, last = match.group(1), match.group(2) or match.group(1)
        if float(first) <= float(last):
            found.update(chapters_between(first, last, known) if last != first else [canonical_chapter_key(first)])
    return sorted(found, key=float)


def name_before_numbers(text: str) -> tuple[str, str]:
    """Split a name into the title and the rest, which starts at the first volume or chapter."""
    starts = [match.start() for pattern in (VOLUMES, CHAPTERS) if (match := pattern.search(text))]
    if not starts:
        starts = [match.start() for match in [BARE_RANGE.search(text) or BARE_NUMBER.search(text)] if match]
    cut = min(starts, default=len(text))
    return text[:cut], text[cut:]


def read_release(name: str, titles: Iterable[str], volume_map: VolumeMap, known: Iterable[str]) -> ReleaseContents | None:
    """Read a release name. Returns nothing when it is about another series."""
    known = [canonical_chapter_key(key) for key in known]
    keys = {title_key(title) for title in titles if title_key(title)}
    text = spaced(name)
    outside = " ".join(BRACKETS.sub(" ", text).split())
    # The series' own digits, as in "20th Century Boys", are not a number of anything.
    title, rest = "", ""
    exact = False
    for part in re.split(r"\s[/|]\s", outside):
        for wanted in sorted(titles, key=len, reverse=True):
            match = re.match(rf"\W*{re.escape(' '.join(wanted.split()))}(?!\w)", part, re.IGNORECASE)
            if match:
                extra, _ = name_before_numbers(part[match.end() :])
                title, rest, exact = wanted, outside[outside.index(part) + match.end() :], not names_something_else(extra)
                break
        if not title:
            before, after = name_before_numbers(part)
            if title_key(before) in keys:
                title, rest, exact = before, after, True
        if title:
            break
    if not title:
        return None

    contents = ReleaseContents(volumes=volumes_in(rest) or volumes_in(text))
    numbered = chapters_in(rest, known)
    if contents.volumes:
        for volume in contents.volumes:
            contents.chapters += [key for key in volume_map.get(volume, []) if key not in contents.chapters]
        contents.chapters += [key for key in numbered if key not in contents.chapters]
        if any(volume not in volume_map for volume in contents.volumes):
            contents.state, contents.reason = "unsure", "the chapters in these volumes are not known yet"
    elif numbered:
        contents.chapters = numbered
    else:
        match = BARE_RANGE.search(rest)
        # "001-040" counts chapters, while "01-12" is mostly used for volumes.
        if match and len(match.group(1)) >= 3 and int(match.group(1)) <= int(match.group(2)):
            contents.chapters = chapters_between(match.group(1), match.group(2), known)
        else:
            contents.state = "unsure"
            contents.reason = "the name does not say if it means volumes or chapters" if match else "the name does not say which chapters it has"

    edition, language = EDITION.search(text), LANGUAGE.search(text)
    if not exact:
        contents.state, contents.reason = "unsure", "it may be another series"
    elif edition:
        contents.state = "unsure"
        word = edition.group(1).casefold()
        contents.reason = "an omnibus joins several volumes" if word == "omnibus" else f"it is another edition: {edition.group(1)}"
    elif language:
        contents.state, contents.reason = "unsure", f"it may be in another language: {language.group(1)}"
    other = OTHER_FORMAT.search(text)
    if NOVEL.search(outside if title_key(title) in keys else text) and not NOVEL.search(title):
        contents.state, contents.reason = "unusable", "A novel. Sakurarr only reads comics"
    elif other and not COMIC_FORMAT.search(text):
        contents.state = "unusable"
        contents.reason = f"{other.group(1).upper()} files. Sakurarr needs CBZ, ZIP or CBR"
    if contents.state != "sure":
        # Numbers that may mean something else must not look like a promise.
        if contents.reason != "the chapters in these volumes are not known yet":
            contents.chapters = []
    return contents


def chapters_by_page(names: list[str], known: Iterable[str]) -> dict[str, list[str]] | None:
    """Sort a volume's pages by the chapter in their names, or nothing when the names do not say.

    Pages without a number belong to the chapter around them, so that no page is lost. The
    names must count upwards, or the numbers mean something else.
    """
    known = {canonical_chapter_key(key) for key in known}
    current = ""
    numbered = 0
    result: dict[str, list[str]] = {}
    waiting: list[str] = []
    for name in names:
        chapter = page_chapter(name, known)
        if chapter:
            numbered += 1
            if current and float(chapter) < float(current):
                return None
            current = chapter
        if not current:
            waiting.append(name)
            continue
        result.setdefault(current, []).extend([*waiting, name])
        waiting = []
    if len(result) < 2 or numbered < 0.8 * len(names):
        return None
    return result


def page_chapter(name: str, known: set[str]) -> str:
    match = None
    # The last number counts: a folder "c001-009" may hold pages named "c003".
    for match in PAGE_CHAPTER.finditer(name):
        pass
    if not match:
        return ""
    whole, sign, part = match.groups()
    if sign == "." or (sign == "x" and f"{int(whole)}.{int(part)}" in known):
        return f"{int(whole)}.{part}"
    return str(int(whole))


def natural_key(name: str) -> list[tuple[int, int, str]]:
    """Sort page 10 after page 9."""
    return [(0, int(part), "") if part.isdigit() else (1, 0, part) for part in re.split(r"(\d+)", name.casefold()) if part]


def complete_volumes(volumes: dict[str, list[str]], known: Iterable[str]) -> VolumeMap:
    """Keep the volumes whose first and last chapter are certain.

    A catalog can lack chapters. A volume counts only when it follows on from the one before
    it, and the one after it follows on from this one.
    """
    known = [canonical_chapter_key(key) for key in known]
    whole: dict[int, tuple[float, float]] = {}
    for volume, chapters in volumes.items():
        numbers = [float(key) for key in chapters if re.fullmatch(r"\d+(?:\.\d+)?", key)]
        if volume.isdigit() and numbers:
            whole[int(volume)] = (min(numbers), max(numbers))
    result: VolumeMap = {}
    for volume, (first, last) in whole.items():
        before, after = whole.get(volume - 1), whole.get(volume + 1)
        starts_well = first <= 1 if volume <= 1 else bool(before) and 0 < first - before[1] <= 1
        ends_well = after is None or 0 < after[0] - last <= 1
        if starts_well and ends_well:
            result[str(volume)] = chapters_between(f"{first:g}", f"{last:g}", known)
    return result
