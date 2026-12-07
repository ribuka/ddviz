"""Tests of the processes the Viewer starts: another Viewer, and ddviz, in the exe and in development."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

import pytest

from ddviewer.desktop import launch


@pytest.fixture
def started(monkeypatch: pytest.MonkeyPatch) -> list[tuple[list[str], dict | None]]:
    """Record the commands started (and their environment) instead of starting them."""
    calls: list[tuple[list[str], dict | None]] = []
    monkeypatch.setattr(subprocess, "Popen", lambda command, env=None: calls.append((command, env)))
    return calls


@pytest.fixture
def exe(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> Path:
    """Run as ``ddviewer.exe`` in a folder of its own; return the folder."""
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "ddviewer.exe"))
    return tmp_path


@pytest.fixture
def development(monkeypatch: pytest.MonkeyPatch) -> str:
    """Run outside the exe; return the interpreter."""
    monkeypatch.delattr(sys, "frozen", raising=False)
    return sys.executable


def test_the_exe_opens_another_viewer_with_itself(started: list, exe: Path) -> None:
    """``[ddviewer.exe, path]``, started as an app of its own."""
    launch.open_viewer("D:/data/b.parquet")
    command, env = started[0]
    assert command == [str(exe / "ddviewer.exe"), "D:/data/b.parquet"]
    assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


def test_development_opens_another_viewer_with_the_module(started: list, development: str) -> None:
    """``[python, -m, ddviewer, path]``, in this process's environment."""
    launch.open_viewer("D:/data/b.parquet")
    assert started == [([development, "-m", "ddviewer", "D:/data/b.parquet"], None)]


def test_the_exe_opens_a_file_in_ddviz_next_to_it(started: list, exe: Path, tmp_path: Path) -> None:
    """``[ddviz.exe, path]`` for a file."""
    (exe / "ddviz.exe").write_bytes(b"")
    data = tmp_path / "a.parquet"
    data.write_bytes(b"")
    launch.open_in_ddviz(str(data), pytest.fail)
    command, env = started[0]
    assert command == [str(exe / "ddviz.exe"), str(data)]
    assert env["PYINSTALLER_RESET_ENVIRONMENT"] == "1"


def test_the_exe_opens_a_folder_in_ddviz_with_its_subfolders(started: list, exe: Path, tmp_path: Path) -> None:
    """``--recursive`` at the end for a folder, as the Viewer reads its subfolders."""
    (exe / "ddviz.exe").write_bytes(b"")
    launch.open_in_ddviz(str(tmp_path), pytest.fail)
    assert started[0][0] == [str(exe / "ddviz.exe"), str(tmp_path), "--recursive"]


def test_development_opens_a_file_in_ddviz_with_the_module(started: list, development: str, tmp_path: Path) -> None:
    """``[python, -m, ddviz, path]`` for a file."""
    data = tmp_path / "a.parquet"
    data.write_bytes(b"")
    launch.open_in_ddviz(str(data), pytest.fail)
    assert started == [([development, "-m", "ddviz", str(data)], None)]


def test_development_opens_a_folder_in_ddviz_with_its_subfolders(started: list, development: str, tmp_path: Path) -> None:
    """``[python, -m, ddviz, folder, --recursive]``."""
    launch.open_in_ddviz(str(tmp_path), pytest.fail)
    assert started == [([development, "-m", "ddviz", str(tmp_path), "--recursive"], None)]


def test_the_exe_without_ddviz_tells_it_and_starts_nothing(started: list, exe: Path, tmp_path: Path) -> None:
    """No ``ddviz.exe`` next to the Viewer's: the message names where it was looked for."""
    shown: list[str] = []
    launch.open_in_ddviz(str(tmp_path), shown.append)
    assert started == []
    assert shown == [f'ddviz.exe was not found next to ddviewer.exe: "{exe / "ddviz.exe"}"']
