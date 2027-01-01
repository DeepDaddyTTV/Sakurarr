"""Opens the files of a finished download, and works out which chapters are in each."""

from __future__ import annotations

import re
import shutil
import subprocess
import zipfile
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from .library_folders import PAGE_SUFFIXES, UNFINISHED, _without_title, chapter_in_name, chapter_range
from .release_names import CHAPTERS, VolumeMap, chapters_between, chapters_by_page, describe_range, natural_key, spaced, volumes_in

ARCHIVES = {".cbz", ".zip", ".cbr", ".rar"}
EXTRA = re.compile(r"\b(?:extras?|omake|bonus|art ?book|illustrations?|side stor(?:y|ies)|guide ?book|data ?book)\b", re.IGNORECASE)
# A file with more pages than this and a bare number in its name is more likely a volume.
MOST_CHAPTER_PAGES = 100
FEWEST_FOLDER_PAGES = 5
MOST_PAGE_BYTES = 100 * 1024 * 1024
UNPACK_SECONDS = 600


class UnreadableComic(Exception):
    pass


class Comic:
    """The pages of a CBZ, ZIP, CBR, or folder of pictures, in reading order."""

    def __init__(self, path: Path, scratch: Path) -> None:
        self.path, self.scratch = path, scratch
        self._archive: zipfile.ZipFile | None = None
        self._folder: Path | None = path if path.is_dir() else None
        try:
            if self._folder:
                names = [item.name for item in path.iterdir() if item.is_file() and not item.is_symlink()]
            elif zipfile.is_zipfile(path):
                self._archive = zipfile.ZipFile(path)
                names = self._archive.namelist()
            else:
                names = run_unpacker("-tf", str(path)).splitlines()
        except (OSError, zipfile.BadZipFile, RuntimeError) as exc:
            raise UnreadableComic("This file is damaged.") from exc
        self.pages = sorted((name for name in names if is_page(name)), key=natural_key)

    def __enter__(self) -> Comic:
        return self

    def __exit__(self, *_: object) -> None:
        if self._archive:
            self._archive.close()
        shutil.rmtree(self.scratch, ignore_errors=True)

    def read(self, name: str) -> bytes:
        try:
            if self._archive:
                if self._archive.getinfo(name).file_size > MOST_PAGE_BYTES:
                    raise UnreadableComic("A page in this file is far too large.")
                return self._archive.read(name)
            if not self._folder:
                self.scratch.mkdir(parents=True, exist_ok=True)
                run_unpacker("-xf", str(self.path), "-C", str(self.scratch), "-s", f",[^/]$,~{UNFINISHED},")
                self._folder = self.scratch
            page = self._folder / (name + UNFINISHED if self._folder == self.scratch else name)
            if page.is_symlink() or not page.resolve().is_relative_to(self._folder.resolve()):
                raise UnreadableComic("This file holds links instead of pages.")
            return page.read_bytes()
        except (OSError, KeyError, zipfile.BadZipFile, RuntimeError, NotImplementedError) as exc:
            raise UnreadableComic("This file is damaged.") from exc


def run_unpacker(*arguments: str) -> str:
    """bsdtar reads RAR files, and never writes outside the folder it is given."""
    try:
        done = subprocess.run(["bsdtar", *arguments], capture_output=True, timeout=UNPACK_SECONDS, check=False)
    except FileNotFoundError as exc:
        raise UnreadableComic("CBR files cannot be opened here, because bsdtar is not installed.") from exc
    except subprocess.TimeoutExpired as exc:
        raise UnreadableComic("This file took too long to open.") from exc
    if done.returncode:
        raise UnreadableComic("This file is damaged.")
    return done.stdout.decode("utf-8", "replace")


def is_page(name: str) -> bool:
    parts = [part for part in name.replace("\\", "/").split("/") if part != "."]
    return Path(name).suffix.lower() in PAGE_SUFFIXES and not any(part.startswith((".", "__MACOSX")) for part in parts)


def find_comics(root: Path, names: Iterable[str] | None = None) -> list[Path]:
    """The comics below a folder: archives, and folders that hold pages themselves.

    ``names`` limits the search to these files, for a torrent that shares its folder.
    """
    root = root.resolve()
    if names is not None:
        files = [root / name for name in names]
    else:
        files = [root] if root.is_file() else sorted(root.rglob("*"))
    comics: set[Path] = set()
    pictures: dict[Path, int] = {}
    for path in files:
        if not path.resolve().is_relative_to(root) or path.is_symlink() or not path.is_file():
            continue
        if path.name.startswith("."):
            continue
        if path.suffix.lower() in ARCHIVES:
            comics.add(path)
        elif is_page(path.name):
            pictures[path.parent] = pictures.get(path.parent, 0) + 1
    # A few loose pictures beside the archives are covers or credits.
    comics.update(folder for folder, count in pictures.items() if count >= FEWEST_FOLDER_PAGES and folder != root)
    return sorted(comics, key=lambda path: natural_key(str(path)))


@dataclass
class FilePlan:
    """What happens to one file. ``action`` is chapters, extra or leave."""

    path: str
    name: str
    pages: int = 0
    size: int = 0
    action: str = "chapters"
    sure: bool = True
    note: str = ""
    volume: str = ""
    # Chapters in the file. With ``split``, the page names say where each one starts.
    chapters: list[str] = field(default_factory=list)
    split: bool = False

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


def has_seasons(known: Iterable[str]) -> bool:
    return any(re.match(r"S\d+-", key) for key in known)


def plan_file(path: Path, scratch: Path, titles: list[str], known: list[str], volume_map: VolumeMap) -> FilePlan:
    is_folder = path.is_dir()
    size = sum(item.stat().st_size for item in path.iterdir() if item.is_file()) if is_folder else path.stat().st_size
    plan = FilePlan(str(path), path.name, size=size)
    try:
        with Comic(path, scratch) as comic:
            plan.pages = len(comic.pages)
            by_page = chapters_by_page(comic.pages, known)
    except UnreadableComic as exc:
        plan.action, plan.sure, plan.note = "leave", False, str(exc)
        return plan
    if not plan.pages:
        plan.action, plan.sure, plan.note = "leave", False, "There are no pages in this file."
        return plan

    stem = path.name if is_folder else path.stem
    text = _without_title(spaced(stem), titles)
    volumes = volumes_in(text)
    plan.volume = volumes[0] if len(volumes) == 1 else ""
    # Volumes count on where a series that starts over every season does not.
    seasons = has_seasons(known)
    if EXTRA.search(text):
        plan.action, plan.note = "extra", "Not on the chapter list. It is kept as an extra."
        return plan
    if by_page and (not known or sum(key in known for key in by_page) * 2 >= len(by_page)):
        plan.chapters, plan.split, plan.sure = list(by_page), True, not seasons
        plan.note = "Read from the page names"
    elif volumes and all(volume in volume_map for volume in volumes) and not seasons:
        plan.chapters = [key for volume in volumes for key in volume_map[volume]]
        plan.note = "From MangaDex’s volume list"
    elif volumes:
        plan.sure, plan.note = False, "Not known. Enter the first and last chapter."
    else:
        name = f"{stem}.cbz"
        numbers = chapter_range(name, titles) or [key for key in [chapter_in_name(name, titles, known)] if key]
        clear = bool(CHAPTERS.search(text)) or plan.pages <= MOST_CHAPTER_PAGES
        if numbers and clear:
            plan.chapters = numbers
            plan.note = "Found by the number in its name"
        else:
            plan.sure, plan.note = False, "Not known. Enter the first and last chapter."
    return plan


def apply_choice(plan: FilePlan, action: str, first: str, last: str, known: list[str]) -> FilePlan:
    """Change a plan to what the person chose."""
    if action != "chapters":
        plan.action, plan.chapters, plan.split, plan.sure = action, [], False, True
        return plan
    pattern = r"\d{1,4}(?:\.\d{1,2})?"
    if not re.fullmatch(pattern, first) or not re.fullmatch(pattern, last or first) or float(last or first) < float(first):
        raise ValueError(f"Enter the first and last chapter in {plan.name}.")
    chapters = chapters_between(first, last or first, known) if last and last != first else [first]
    if not plan.chapters or (float(plan.chapters[0]), float(plan.chapters[-1])) != (float(first), float(last or first)):
        # The page names said something else, so they cannot be used to split this file.
        plan.chapters, plan.split = chapters, False
    plan.action, plan.sure = "chapters", True
    return plan


def describe_plan(plan: FilePlan) -> str:
    return describe_range("Chapter", plan.chapters)
