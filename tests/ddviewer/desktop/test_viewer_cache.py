"""Tests of the process's own cache folder: made, removed at the end, and those of processes that ended removed at the start."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from ddviewer.desktop.cache import process_alive, process_cache, remove_stale


def _folders(root: Path) -> set[str]:
    """Return the names of the folders in `root`."""
    return {p.name for p in root.iterdir()}


def test_the_folders_of_processes_that_ended_are_removed_at_the_start(tmp_path: Path) -> None:
    """Only the ended ids go: a running id, this process's own and other names stay."""
    root = tmp_path / "cache"
    own = str(os.getpid())
    for name in ("101", "202", own, "notes"):
        (root / name).mkdir(parents=True)
        (root / name / "rows.parquet").write_bytes(b"x")
    running = {202, os.getpid()}
    with process_cache(tmp_path, alive=lambda pid: pid in running) as folder:
        assert folder == root / own
        assert folder.is_dir()
        assert _folders(root) == {"202", own, "notes"}


def test_the_own_folder_is_removed_at_the_end(tmp_path: Path) -> None:
    """The folder and the caches written in it go when the run ends, an exception too."""
    try:
        with process_cache(tmp_path, alive=lambda pid: True) as folder:
            (folder / "rows.parquet").write_bytes(b"x")
            raise RuntimeError("the window failed")
    except RuntimeError:
        pass
    assert _folders(tmp_path / "cache") == set()


def test_no_cache_folder_yet_is_nothing_to_remove(tmp_path: Path) -> None:
    """The first run of the Viewer finds no ``cache`` folder."""
    remove_stale(tmp_path / "cache", lambda pid: False)
    assert not (tmp_path / "cache").exists()


def test_this_process_runs() -> None:
    """The real check sees this process running."""
    assert process_alive(os.getpid()) is True


def test_a_process_that_ended_does_not_run() -> None:
    """The real check sees a process that exited as not running."""
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    assert process_alive(process.pid) is False
