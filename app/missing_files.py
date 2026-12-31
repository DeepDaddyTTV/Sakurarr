"""Finds downloaded chapters whose file is gone, without trusting a drive that is offline."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from .library_folders import chapter_range
from .store import canonical_chapter_key

# A drive that is offline shows an empty folder, and new downloads can land in it. Only a
# file saved longer ago than this proves that the real drive is there.
PROOF_AGE = timedelta(days=2)


def find_missing(series_id: int, files: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Check one series' files on disk. Slow on network drives, so call it off the main loop.

    ``files`` holds every downloaded chapter in the library. Returns the chapters
    whose file is gone, and those whose drive may only be offline.
    """
    gone: list[dict[str, Any]] = []
    unsure: list[dict[str, Any]] = []
    overwritten = overwritten_ids([item for item in files if int(item["series_id"]) == series_id])
    proven: dict[Path, bool] = {}
    for item in files:
        if int(item["series_id"]) != series_id:
            continue
        if int(item["id"]) in overwritten:
            gone.append(item)
            continue
        path = Path(str(item["cbz_path"]))
        if is_on_disk(path) is not False:
            continue
        folder = path.parent
        if folder not in proven:
            proven[folder] = drive_is_online(folder, files)
        if proven[folder]:
            gone.append(item)
        else:
            unsure.append(item)
    return gone, unsure


def overwritten_ids(files: list[dict[str, Any]]) -> set[int]:
    """Find chapters recorded at a path that a later chapter was saved to as well.

    An early version gave every chapter of a series the same file name, so each download
    replaced the one before. One file holds one chapter: the last one saved. Without the
    file, none of them has one, whichever drive it was on.
    """
    by_path: dict[str, list[dict[str, Any]]] = {}
    for item in files:
        by_path.setdefault(str(item["cbz_path"]), []).append(item)
    overwritten: set[int] = set()
    for sharing in by_path.values():
        last = max(sharing, key=lambda item: (str(item["downloaded_at"] or ""), item["id"]))
        number = canonical_chapter_key(last["chapter_key"])
        # A file called "237-238" holds both, and a person linked it to both.
        together = {number, *chapter_range(Path(str(last["cbz_path"])).name)}
        # So does a whole volume that was imported as one file.
        others = [
            item
            for item in sharing
            if canonical_chapter_key(item["chapter_key"]) not in together
            and not (item.get("whole_volume") and last.get("whole_volume"))
        ]
        if others and is_on_disk(Path(str(last["cbz_path"]))) is False:
            others = sharing
        overwritten.update(int(item["id"]) for item in others)
    return overwritten


def is_on_disk(path: Path) -> bool | None:
    """Return None when the drive gives an error, which says nothing about the file."""
    try:
        path.stat()
    except (FileNotFoundError, NotADirectoryError):
        return False
    except OSError:
        return None
    return True


def drive_is_online(folder: Path, files: list[dict[str, Any]]) -> bool:
    """Look for an older chapter file in the series folder, or in one beside it."""
    saved_before = (datetime.now(timezone.utc) - PROOF_AGE).isoformat(timespec="seconds")
    has_own_drive = folder.is_mount()
    for item in files:
        path = Path(str(item["cbz_path"]))
        nearby = path.parent == folder or (not has_own_drive and path.parent.parent == folder.parent)
        if nearby and str(item["downloaded_at"] or "") < saved_before and is_on_disk(path):
            return True
    return False
