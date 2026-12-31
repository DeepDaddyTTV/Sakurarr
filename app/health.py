"""Finds problems worth telling the person about, in plain words."""

from __future__ import annotations

import os
import shutil
from pathlib import Path
from typing import Any

from .site_limits import plain_duration

LOW_SPACE_BYTES = 5 * 1024**3


def folder_problems(library_roots: list[Path], work_dir: Path) -> list[dict[str, Any]]:
    """Check the folders Sakurarr writes to. Slow on network drives, so call it off the main loop."""
    problems = []
    for path, name in [*((root, "library") for root in library_roots), (work_dir, "work")]:
        if not path.is_dir():
            problems.append(problem("error", f"The {name} folder {path} cannot be found", "Check that the drive is connected and mapped in Docker."))
        elif not os.access(path, os.W_OK):
            problems.append(problem("error", f"Sakurarr cannot save to {path}", "Check the folder's permissions."))
        elif name == "library":
            try:
                free = shutil.disk_usage(path).free
            except OSError:
                continue
            if free < LOW_SPACE_BYTES:
                problems.append(problem("warning", f"{path} is almost full", f"{free / 1024**3:.1f} GB left."))
    return problems


def site_problems(paused: dict[str, float]) -> list[dict[str, Any]]:
    """``paused`` holds the seconds left for each site that refused requests."""
    return [
        problem("warning", f"Downloads from {site} are paused", f"The site refused requests because there were too many. Sakurarr tries again in {plain_duration(seconds)}, and queued chapters are kept.")
        for site, seconds in sorted(paused.items())
    ]


def series_problems(series_list: list[dict[str, Any]], missing_files: dict[int, int]) -> list[dict[str, Any]]:
    """``missing_files`` counts downloaded chapters per series whose file was not found."""
    problems = []
    paused = []
    for series in sorted(series_list, key=lambda item: str(item["title"]).casefold()):
        if series.get("last_error"):
            if series["enabled"]:
                problems.append(
                    problem("error", f"{series['title']} cannot be checked", str(series["last_error"]), series["id"])
                )
            else:
                paused.append(series)
        lost = missing_files.get(int(series["id"]), 0)
        if lost:
            files = "1 file is" if lost == 1 else f"{lost:,} files are"
            problems.append(
                problem("warning", f"{series['title']}: {files} missing from disk", "They are listed as downloaded, but were not found in the folder.", series["id"])
            )
    if paused:
        names = ", ".join(str(series["title"]) for series in paused)
        count = "1 unmonitored series has" if len(paused) == 1 else f"{len(paused)} unmonitored series have"
        problems.append(
            problem("warning", f"{count} a source that stopped working", f"{names}.", paused[0]["id"] if len(paused) == 1 else None)
        )
    return sorted(problems, key=lambda item: item["level"] != "error")


def problem(level: str, title: str, detail: str, series_id: int | None = None) -> dict[str, Any]:
    return {"level": level, "title": title, "detail": detail, "series_id": series_id}
