"""Settings have a SAKURARR_ name, and the older TCB_ name keeps working."""

import os
import tempfile
from pathlib import Path

import pytest

os.environ.setdefault("DATA_DIR", tempfile.mkdtemp())

from app import main


@pytest.fixture(autouse=True)
def no_options(monkeypatch):
    for name in ("SCHEDULER_INTERVAL_SECONDS", "SCHEDULER_INTERVAL_HOURS", "LIBRARY_ROOTS"):
        monkeypatch.delenv(f"SAKURARR_{name}", raising=False)
        monkeypatch.delenv(f"TCB_{name}", raising=False)
    monkeypatch.delenv("LIBRARY_DIRS", raising=False)
    monkeypatch.delenv("LIBRARY_ROOTS", raising=False)


@pytest.mark.parametrize("prefix", ["SAKURARR_", "TCB_"])
def test_both_names_are_read(monkeypatch, tmp_path, prefix):
    monkeypatch.setenv(f"{prefix}SCHEDULER_INTERVAL_HOURS", "2")
    monkeypatch.setenv(f"{prefix}LIBRARY_ROOTS", f"{tmp_path / 'a'},{tmp_path / 'b'}")
    assert main.scheduler_poll_seconds() == 7200
    assert main.parse_library_roots() == [Path(tmp_path / "a"), Path(tmp_path / "b")]


def test_the_new_name_wins(monkeypatch):
    monkeypatch.setenv("SAKURARR_REQUEST_DELAY", "3")
    monkeypatch.setenv("TCB_REQUEST_DELAY", "5")
    assert main.read_option("REQUEST_DELAY") == "3"


def test_a_blank_new_name_leaves_the_old_one_in_use(monkeypatch):
    monkeypatch.setenv("SAKURARR_REQUEST_DELAY", " ")
    monkeypatch.setenv("TCB_REQUEST_DELAY", "5")
    assert main.read_option("REQUEST_DELAY") == "5"


def test_nothing_set_uses_the_default():
    assert main.scheduler_poll_seconds() == 30
