"""Tests of the Viewer's command line: what opens for no path, one, several, a path that cannot be opened, ``--port`` and ``--worker``; no start writes the registry."""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Self

import pytest
import webview

from ddcommon.desktop import dll_access, offline
from ddviewer import __main__ as entry
from ddviewer.desktop import appdir, association, window


@pytest.fixture
def run(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, list]:
    """Replace the window, the processes started and the message box; record what they would do."""
    calls: dict[str, list] = {"windows": [], "started": [], "warnings": [], "caches": []}
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(dll_access, "unblock_or_warn", lambda warn: True)
    monkeypatch.setattr(appdir, "show_warning", calls["warnings"].append)
    monkeypatch.setattr(subprocess, "Popen", lambda command, env=None: calls["started"].append(command))

    def run_window(path: str | None, make_app: object, check: object, label: object, shutdown_seconds: float) -> int:
        calls["windows"].append(path)
        calls["caches"] += sorted((tmp_path / "local" / "ddviewer" / "cache").iterdir())
        return 0

    monkeypatch.setattr(window, "run_window", run_window)
    return calls


@pytest.fixture
def development(monkeypatch: pytest.MonkeyPatch) -> None:
    """Run outside the exe."""
    monkeypatch.delattr(sys, "frozen", raising=False)


def test_no_path_shows_the_start_screen(run: dict, development: None) -> None:
    """The window opens without a dataset (the start screen and its dialog), and nothing else starts."""
    assert entry.main([]) == 0
    assert (run["windows"], run["started"], run["warnings"]) == ([None], [], [])


def test_one_path_opens_in_this_window(run: dict, development: None, table_file: Path) -> None:
    """The dataset opens here, by its absolute path, in this process's cache folder."""
    assert entry.main([str(table_file)]) == 0
    assert run["windows"] == [str(table_file.resolve())]
    assert run["started"] == []
    assert [p.name for p in run["caches"]] == [str(os.getpid())]


def test_the_cache_folder_is_removed_when_the_window_closes(run: dict, development: None, table_file: Path, tmp_path: Path) -> None:
    """After the run, the process's folder is gone."""
    entry.main([str(table_file)])
    assert list((tmp_path / "local" / "ddviewer" / "cache").iterdir()) == []


def test_several_paths_open_the_first_here_and_each_other_in_a_process(
    run: dict, development: None, table_file: Path, hive_folder: Path, tmp_path: Path
) -> None:
    """The second and third start a Viewer each, ``-m ddviewer <path>`` in development."""
    third = tmp_path / "third.parquet"
    assert entry.main([str(table_file), str(hive_folder), str(third)]) == 0
    assert run["windows"] == [str(table_file.resolve())]
    assert run["started"] == [
        [sys.executable, "-m", "ddviewer", str(hive_folder.resolve())],
        [sys.executable, "-m", "ddviewer", str(third.resolve())],
    ]


def test_the_exe_starts_itself_for_each_other_path(
    run: dict, monkeypatch: pytest.MonkeyPatch, table_file: Path, hive_folder: Path, tmp_path: Path
) -> None:
    """In the exe, ``[ddviewer.exe, <path>]``."""
    monkeypatch.setattr(sys, "frozen", True, raising=False)
    monkeypatch.setattr(sys, "executable", str(tmp_path / "ddviewer.exe"))
    entry.main([str(table_file), str(hive_folder)])
    assert run["started"] == [[str(tmp_path / "ddviewer.exe"), str(hive_folder.resolve())]]


def test_a_missing_path_tells_it_and_ends_with_1(run: dict, development: None, tmp_path: Path) -> None:
    """A message box in ddviz's words, and no window."""
    missing = tmp_path / "nope.parquet"
    assert entry.main([str(missing)]) == 1
    assert run["warnings"] == [f'"{missing.resolve()}" was not found.']
    assert run["windows"] == []


def test_a_folder_without_parquet_tells_it_and_ends_with_1(run: dict, development: None, tmp_path: Path) -> None:
    """The folder and its subfolders are named; no window."""
    empty = tmp_path / "empty"
    empty.mkdir()
    assert entry.main([str(empty)]) == 1
    assert run["warnings"] == [f'No .parquet files in "{empty.resolve()}" or its subfolders.']
    assert run["windows"] == []


def test_the_other_paths_open_though_the_first_cannot(run: dict, development: None, table_file: Path, tmp_path: Path) -> None:
    """Each other path opens in its own process, which checks it; this one tells its own."""
    missing = tmp_path / "nope.parquet"
    assert entry.main([str(missing), str(table_file)]) == 1
    assert run["started"] == [[sys.executable, "-m", "ddviewer", str(table_file.resolve())]]
    assert len(run["warnings"]) == 1


def test_dlls_that_cannot_be_unblocked_end_with_1(run: dict, monkeypatch: pytest.MonkeyPatch, table_file: Path) -> None:
    """The exe's DLLs not unblocked (the user was told): no window."""
    monkeypatch.setattr(dll_access, "unblock_or_warn", lambda warn: False)
    assert entry.main([str(table_file)]) == 1
    assert run["windows"] == []


@pytest.mark.parametrize("count", [0, 2])
def test_port_needs_exactly_one_path(run: dict, table_file: Path, count: int, capsys: pytest.CaptureFixture) -> None:
    """None or two paths with ``--port`` is argparse's error, exit code 2."""
    with pytest.raises(SystemExit) as ended:
        entry.main(["--port", "8000", *[str(table_file)] * count])
    assert ended.value.code == 2
    assert "--port needs exactly one Parquet file or folder" in capsys.readouterr().err


def test_port_with_a_missing_path_tells_it_and_ends_with_1(run: dict, tmp_path: Path) -> None:
    """The same message as the window's, and no server."""
    missing = tmp_path / "nope.parquet"
    assert entry.main(["--port", "8000", str(missing)]) == 1
    assert run["warnings"] == [f'"{missing.resolve()}" was not found.']


def test_worker_runs_a_child(monkeypatch: pytest.MonkeyPatch) -> None:
    """``--worker`` runs the child's entry point with the arguments, whatever else is given."""
    from ddviewer.workers import worker

    given: list = []
    monkeypatch.setattr(worker, "main", lambda argv: given.append(argv) or 7)
    assert entry.main(["--worker", "--reuse"]) == 7
    assert given == [["--worker", "--reuse"]]


def test_help_names_port_but_not_worker(capsys: pytest.CaptureFixture) -> None:
    """``--worker`` is not for the user to type."""
    with pytest.raises(SystemExit) as ended:
        entry.main(["--help"])
    out = capsys.readouterr().out
    assert ended.value.code == 0
    assert "--port" in out
    assert "--worker" not in out


class _Events:
    """A window's event that takes handlers with ``+=``."""

    def __iadd__(self, handler: object) -> Self:
        return self


class _UnshownWindow:
    """The window `webview.create_window` returns; never shown."""

    def __init__(self) -> None:
        self.events = SimpleNamespace(shown=_Events(), before_show=_Events())


@pytest.fixture
def no_association_writes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every write of the association fail the test: the functions of the menu and `WinRegistry`'s writes."""

    def refuse(*args: object, **kwargs: object) -> None:
        pytest.fail("a start wrote the .parquet association")

    for name in ("associate", "dissociate"):
        monkeypatch.setattr(association, name, refuse)
    for name in ("write_value", "delete_value", "delete_tree"):
        monkeypatch.setattr(association.WinRegistry, name, refuse)


@pytest.fixture
def window_start(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> list[str]:
    """Run the window's start up to the window shown: the runtime, the log, and pywebview's window replaced; return the pages it would show."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setenv(offline.ARGUMENTS_VARIABLE, "")
    monkeypatch.setattr(dll_access, "unblock_or_warn", lambda warn: True)
    monkeypatch.setattr(window, "choose_runtime", lambda *a: "a runtime")
    monkeypatch.setattr(window, "RunLog", lambda *a, **k: SimpleNamespace(start=lambda: False, close=lambda: None))
    monkeypatch.setattr(webview, "settings", dict(webview.settings))
    pages: list[str] = []

    def create_window(title: str, html: str, js_api: object, **kwargs: object) -> _UnshownWindow:
        pages.append(html)
        return _UnshownWindow()

    monkeypatch.setattr(webview, "create_window", create_window)
    monkeypatch.setattr(webview, "start", lambda *a, **k: None)
    return pages


@pytest.mark.parametrize("frozen", [False, True], ids=["development", "exe"])
@pytest.mark.parametrize("given", [False, True], ids=["start-screen", "path"])
def test_a_window_start_writes_no_association(
    monkeypatch: pytest.MonkeyPatch, no_association_writes: None, window_start: list, table_file: Path, frozen: bool, given: bool
) -> None:
    """Starting with or without a path, in the exe or not, only shows the window."""
    monkeypatch.setattr(sys, "frozen", frozen, raising=False)
    assert entry.main([str(table_file)] if given else []) == 0
    assert len(window_start) == 1


def test_port_writes_no_association(monkeypatch: pytest.MonkeyPatch, no_association_writes: None, table_file: Path, tmp_path: Path) -> None:
    """``--port`` only serves the page."""
    import uvicorn

    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    served: list[int] = []
    monkeypatch.setattr(uvicorn, "run", lambda app, host, port, **kwargs: served.append(port))
    assert entry.main(["--port", "8123", str(table_file)]) == 0
    assert served == [8123]
