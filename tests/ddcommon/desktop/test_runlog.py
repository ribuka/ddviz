"""Tests of the log file and the marker of an abnormal end."""

from __future__ import annotations

import logging
import os
import sys
import threading
from pathlib import Path

import pytest

from ddcommon.desktop.runlog import RunLog, app_data_dir


@pytest.fixture
def hooks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Undo the hooks and the log level that a started RunLog sets."""
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    monkeypatch.setattr(threading, "excepthook", threading.excepthook)
    monkeypatch.setattr(logging.getLogger(), "level", logging.getLogger().level)


@pytest.fixture
def run_log(tmp_path: Path, hooks: None) -> RunLog:
    """Return a RunLog under a temporary directory, as the graph builder makes it."""
    return RunLog(tmp_path, "app.log", keep=None, marker=True)


def test_a_run_that_ends_normally_leaves_no_marker(run_log: RunLog) -> None:
    """The marker is placed while running and removed by a normal end."""
    assert run_log.start() is False
    assert run_log.marker.exists()
    run_log.finish()
    run_log.close()
    assert not run_log.marker.exists()
    assert (
        RunLog(run_log.marker.parent, "app.log", keep=None, marker=True).marker.exists()
        is False
    )


def test_the_next_run_sees_an_abnormal_end(run_log: RunLog) -> None:
    """A run that never finishes leaves its marker for the next run to find."""
    run_log.start()
    run_log.close()
    assert run_log.start() is True
    run_log.close()
    assert "did not end normally" in run_log.path.read_text(encoding="utf-8")


def test_uncaught_exceptions_go_to_the_log(run_log: RunLog) -> None:
    """Exceptions escaping a thread are written to the log file."""
    run_log.start()

    def fail() -> None:
        raise ValueError("boom")

    thread = threading.Thread(target=fail, name="failing")
    thread.start()
    thread.join()
    run_log.close()
    text = run_log.path.read_text(encoding="utf-8")
    assert "uncaught exception in thread failing" in text
    assert "ValueError: boom" in text


def test_the_app_directory_is_named_by_the_app(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The directory is under LOCALAPPDATA, or under ~/.cache without it."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))
    assert app_data_dir("app") == tmp_path / "app"
    monkeypatch.delenv("LOCALAPPDATA")
    assert app_data_dir("app") == Path.home() / ".cache" / "app"


def _old_logs(folder: Path, names: list[str]) -> None:
    """Write logs, the first the oldest, a minute apart and an hour before now."""
    folder.mkdir(parents=True, exist_ok=True)
    for i, name in enumerate(names):
        path = folder / name
        path.write_text(name, encoding="utf-8")
        modified = path.stat().st_mtime - 3600 + 60 * i
        os.utime(path, (modified, modified))


def test_keep_leaves_the_newest_logs_with_its_own(tmp_path: Path, hooks: None) -> None:
    """With ``keep=2``, of four logs this run's own and the newest other one stay; other files stay too."""
    _old_logs(tmp_path / "logs", ["a.log", "b.log", "c.log"])
    (tmp_path / "logs" / "notes.txt").write_text("", encoding="utf-8")
    run_log = RunLog(tmp_path, "d.log", keep=2, marker=True)
    run_log.start()
    run_log.close()
    assert sorted(p.name for p in (tmp_path / "logs").iterdir()) == [
        "c.log",
        "d.log",
        "notes.txt",
    ]


def test_keep_skips_a_log_that_cannot_be_removed(
    tmp_path: Path, hooks: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A log that another process holds stays, without an exception; the others are removed."""
    _old_logs(tmp_path / "logs", ["a.log", "b.log", "c.log"])
    unlink = Path.unlink

    def held(path: Path, missing_ok: bool = False) -> None:
        if path.name == "a.log":
            raise PermissionError(13, "in use", str(path))
        unlink(path, missing_ok=missing_ok)

    monkeypatch.setattr(Path, "unlink", held)
    run_log = RunLog(tmp_path, "d.log", keep=1, marker=True)
    run_log.start()
    run_log.close()
    assert sorted(p.name for p in (tmp_path / "logs").iterdir()) == ["a.log", "d.log"]


def test_keep_none_removes_no_log(tmp_path: Path, run_log: RunLog) -> None:
    """Without ``keep``, every old log stays."""
    _old_logs(tmp_path / "logs", ["a.log", "b.log", "c.log"])
    run_log.start()
    run_log.close()
    assert sorted(p.name for p in (tmp_path / "logs").iterdir()) == [
        "a.log",
        "app.log",
        "b.log",
        "c.log",
    ]


def test_without_the_marker_no_abnormal_end_is_told(tmp_path: Path, hooks: None) -> None:
    """With ``marker=False``, the marker is neither placed nor read, even when the last run left one."""
    (tmp_path / "running").write_text("1", encoding="utf-8")
    run_log = RunLog(tmp_path, "app.log", keep=None, marker=False)
    assert run_log.start() is False
    run_log.finish()
    run_log.close()
    assert (tmp_path / "running").read_text(encoding="utf-8") == "1"
    assert "did not end normally" not in run_log.path.read_text(encoding="utf-8")
    (tmp_path / "running").unlink()
    run_log = RunLog(tmp_path, "app.log", keep=None, marker=False)
    run_log.start()
    run_log.close()
    assert not (tmp_path / "running").exists()
