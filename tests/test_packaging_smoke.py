"""Tests of the smoke test's checks of the distribution folder, of the Viewer's exe (its times with a time zone too), and of a copy of the exe with DLLs marked as from the internet.

The exe is replaced by a function in place of `subprocess.run`, so these run
off Windows too (the mark is then a file named ``<dll>:Zone.Identifier``).
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from types import ModuleType

import pytest

PACKAGING = Path(__file__).resolve().parents[1] / "packaging"
_DLLS = (
    "pythonnet/runtime/Python.Runtime.dll",
    "webview/lib/Microsoft.Web.WebView2.Core.dll",
    "webview/lib/Microsoft.Web.WebView2.WinForms.dll",
    "ClrLoader.DLL",
)
_OK = '{"type":"desktop_runtime_ok"}\n'


@pytest.fixture
def modules(monkeypatch: pytest.MonkeyPatch) -> tuple[ModuleType, ModuleType]:
    """Import ``packaging/desktop_check.py`` and ``zone_mark.py``, which are not in a package."""
    monkeypatch.syspath_prepend(str(PACKAGING))
    for name in ("desktop_check", "zone_mark"):
        monkeypatch.delitem(sys.modules, name, raising=False)
    import desktop_check
    import zone_mark

    return desktop_check, zone_mark


@pytest.fixture
def smoke(modules: tuple, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """Import ``packaging/smoke.py``, which is not in a package."""
    monkeypatch.delitem(sys.modules, "smoke", raising=False)
    import smoke

    return smoke


@pytest.fixture
def layout(tmp_path: Path) -> tuple[Path, Path]:
    """Make a distribution folder that passes `check_layout`, and the folder of the .NET support files.

    Returns
    -------
    tuple of pathlib.Path
        The distribution folder and the support files' folder.
    """
    folder = tmp_path / "dist" / "ddviz"
    netfx = tmp_path / "netfx"
    netfx.mkdir()
    (netfx / "netstandard.dll").write_bytes(b"MZ netstandard")
    runtime = folder / "_internal" / "pythonnet" / "runtime"
    runtime.mkdir(parents=True)
    (runtime / "netstandard.dll").write_bytes(b"MZ netstandard")
    for name in ("ddviz.exe", "ddviewer.exe"):
        (folder / name).write_bytes(b"MZ")
    for name in (
        "LICENSE-WebView2-SDK.txt",
        "LICENSE-NETStandard.txt",
        "THIRD-PARTY-NOTICES-NETStandard.txt",
        "NOTICE.txt",
    ):
        (folder / name).write_text("notice", encoding="utf-8")
    return folder, netfx


@pytest.fixture
def dist(tmp_path: Path) -> Path:
    """Make a distribution folder with an exe and the DLLs, unmarked."""
    folder = tmp_path / "dist" / "ddviz"
    for name in _DLLS:
        path = folder / "_internal" / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"MZ" + name.encode())
    (folder / "_internal" / "x.pyd").write_bytes(b"x")
    (folder / "ddviz.exe").write_bytes(b"MZ")
    return folder


def _proc(returncode: int = 0, stdout: str = _OK, stderr: str = "") -> Callable:
    """Return a `subprocess.run` that answers once with this result."""

    def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        return subprocess.CompletedProcess(args, returncode, stdout, stderr)

    return run


def _unblocking(zone_mark: ModuleType, calls: list[list[str]], change: bool = False) -> Callable:
    """Return a `subprocess.run` that unblocks the exe's DLLs as the real check does."""

    def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        calls.append(args)
        for dll in zone_mark.dlls(Path(args[0]).parent / "_internal"):
            if zone_mark.is_marked(dll):
                os.remove(zone_mark.stream(dll))
            if change:
                dll.write_bytes(b"changed")
        return subprocess.CompletedProcess(args, 0, _OK, "")

    return run


# --- the layout of the distribution folder


def test_check_layout_passes_with_both_exes_on_one_internal(smoke: ModuleType, layout: tuple) -> None:
    """ddviz.exe and ddviewer.exe side by side, with one _internal, pass."""
    smoke.check_layout(*layout)


def test_check_layout_fails_without_the_viewer(smoke: ModuleType, layout: tuple) -> None:
    """A folder without ddviewer.exe fails, naming it."""
    folder, netfx = layout
    (folder / "ddviewer.exe").unlink()
    with pytest.raises(RuntimeError, match="missing: .*ddviewer.exe"):
        smoke.check_layout(folder, netfx)


@pytest.mark.parametrize("name", ["_internal-ddviewer", "_internal2"])
def test_check_layout_fails_with_a_second_internal(smoke: ModuleType, layout: tuple, name: str) -> None:
    """A second folder of the runtime and the libraries (the exes not sharing one) fails, naming it."""
    folder, netfx = layout
    (folder / name).mkdir()
    with pytest.raises(RuntimeError, match=f"not one _internal.*{name}"):
        smoke.check_layout(folder, netfx)


def test_check_layout_fails_without_internal(smoke: ModuleType, layout: tuple, tmp_path: Path) -> None:
    """A folder whose libraries are all elsewhere (no _internal at all) fails."""
    folder, _ = layout
    (folder / "_internal").rename(tmp_path / "moved")
    with pytest.raises(RuntimeError, match="not one _internal"):
        smoke.check_layout(folder, tmp_path / "netfx")


# --- running the Viewer's exe


def _viewer_child(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, seen: list, change: Callable[[dict], dict] = lambda task: task
) -> None:
    """Stand in for ``ddviewer.exe --worker``: answer each task of the input (`change`d first) with the Viewer's own code."""
    from ddviewer.compute.tasks import answer

    def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        seen.append((args, kwargs))
        tasks = [json.loads(line) for line in kwargs["input"].splitlines()]
        messages = [{"type": "ready"}, *({"type": "done", "answer": answer(change(task))} for task in tasks)]
        return subprocess.CompletedProcess(args, 0, "".join(json.dumps(m) + "\n" for m in messages), "")

    monkeypatch.setattr(smoke.subprocess, "run", run)


def test_check_viewer_passes_on_the_tables_answers(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The child gets the columns' task, the cells', both in one child that is reused, a column by expression's and the cells' with it, a flag of duplicates' and the cells' with it, a join's and the cells' with it, without a splash screen and with a limit."""
    seen: list = []
    _viewer_child(smoke, monkeypatch, seen)
    smoke.check_viewer(Path("ddviewer.exe"), tmp_path)
    child, reused = ["ddviewer.exe", "--worker"], ["ddviewer.exe", "--worker", "--reuse"]
    assert [args for args, _ in seen] == [child, child, reused] + [child] * 6
    tasks = [[json.loads(line) for line in kwargs["input"].splitlines()] for _, kwargs in seen]
    assert [[task["op"] for task in given] for given in tasks] == [
        ["info"], ["read"], ["info", "read"], ["expression-write"], ["read"], ["duplicate-write"], ["read"], ["join"], ["read"],
    ]
    assert [len(given[-1].get("transforms", [])) for given in tasks] == [0, 0, 0, 0, 1, 0, 1, 0, 1]
    assert all(kwargs["timeout"] == 120 for _, kwargs in seen)
    assert all(kwargs["env"]["PYINSTALLER_SUPPRESS_SPLASH_SCREEN"] == "1" for _, kwargs in seen)


@pytest.mark.parametrize(
    ("returncode", "messages", "error"),
    [
        (1, [], "worker exited 1"),
        (3221225781, [], "worker exited 3221225781"),
        (0, [], "unexpected messages"),
        (0, [{"type": "ready"}], "unexpected messages"),
        (0, [{"type": "ready"}, {"type": "error", "message": "x"}], "unexpected messages"),
        (0, [{"type": "ready"}, {"type": "done", "answer": {"error": "x"}}], "unexpected messages"),
        (0, [{"type": "ready"}, {"type": "done", "answer": {"response": {"total_rows": 0, "columns": []}}}], "columns"),
    ],
    ids=["exit 1", "dll not found", "no output", "no answer", "error", "refused", "other columns"],
)
def test_check_viewer_fails_on_a_child_that_does_not_answer(
    smoke: ModuleType,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    returncode: int,
    messages: list[dict],
    error: str,
) -> None:
    """A child that fails, says nothing or answers something else fails the check."""
    stdout = "".join(json.dumps(m) + "\n" for m in messages)
    monkeypatch.setattr(smoke.subprocess, "run", _proc(returncode, stdout, ""))
    with pytest.raises(RuntimeError, match=error):
        smoke.check_viewer(Path("ddviewer.exe"), tmp_path)


def test_check_viewer_fails_on_other_cells(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A read whose cells are not the file's fails."""
    columns = {"total_rows": 3, "columns": [{"name": "n"}, {"name": "g"}]}

    def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        response = columns if json.loads(kwargs["input"])["op"] == "info" else {"cells": []}
        messages = [{"type": "ready"}, {"type": "done", "answer": {"response": response}}]
        return subprocess.CompletedProcess(args, 0, "".join(json.dumps(m) + "\n" for m in messages), "")

    monkeypatch.setattr(smoke.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="unexpected cells"):
        smoke.check_viewer(Path("ddviewer.exe"), tmp_path)


def test_check_viewer_fails_on_a_reused_child_that_answers_one_task(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A child started with ``--reuse`` that answers its first task only (and exits) fails."""
    seen: list = []
    _viewer_child(smoke, monkeypatch, seen)
    answering = smoke.subprocess.run

    def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        first = kwargs["input"].splitlines(keepends=True)[0]
        return answering(args, **{**kwargs, "input": first})

    monkeypatch.setattr(smoke.subprocess, "run", run)
    with pytest.raises(RuntimeError, match="reused child"):
        smoke.check_viewer(Path("ddviewer.exe"), tmp_path)


def test_check_viewer_fails_on_other_cells_of_the_column_by_expression(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A read of the table with the column by expression that lacks its values fails."""
    _viewer_child(smoke, monkeypatch, [], lambda task: {**task, "transforms": []} if task["op"] == "read" else task)
    with pytest.raises(RuntimeError, match="column by expression"):
        smoke.check_viewer(Path("ddviewer.exe"), tmp_path)


def test_check_viewer_fails_on_other_cells_of_the_flag_of_duplicates(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A flag of duplicates whose rows are not all duplicated (a child that swaps the two values) fails."""
    swapped = ["unique", "duplicated"]
    _viewer_child(smoke, monkeypatch, [], lambda task: {**task, "labels": swapped} if task["op"] == "duplicate-write" else task)
    with pytest.raises(RuntimeError, match="flag of duplicates"):
        smoke.check_viewer(Path("ddviewer.exe"), tmp_path)


def test_check_viewer_fails_on_other_cells_of_the_join(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A join whose rows do not match (a child that joins on another key) fails."""
    other = [{"left": "g", "right": "v"}]
    _viewer_child(smoke, monkeypatch, [], lambda task: {**task, "keys": other} if task["op"] == "join" else task)
    with pytest.raises(RuntimeError, match="join"):
        smoke.check_viewer(Path("ddviewer.exe"), tmp_path)


def test_check_viewer_fails_on_a_timeout(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A child that does not end in time fails."""

    def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        raise subprocess.TimeoutExpired(args, kwargs["timeout"])

    monkeypatch.setattr(smoke.subprocess, "run", run)
    with pytest.raises(subprocess.TimeoutExpired):
        smoke.check_viewer(Path("ddviewer.exe"), tmp_path)


@pytest.mark.usefixtures("no_os_time_zones")
def test_check_viewer_time_zones_passes_on_the_times_on_the_zones_clock(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """The child gets one read of the columns with a time zone, and the Viewer's own code answers it with no time zone data of the OS (as on Windows)."""
    seen: list = []
    _viewer_child(smoke, monkeypatch, seen)
    smoke.check_viewer_time_zones(Path("ddviewer.exe"), tmp_path)
    assert [json.loads(kwargs["input"])["op"] for _, kwargs in seen] == ["read"]


def test_check_viewer_time_zones_fails_on_other_cells(
    smoke: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A read whose times are in UTC, not on the zone's clock, fails."""
    cells = [["2026-01-01 00:00:00", None], ["2026-01-01 00:00:00", None]]
    messages = [{"type": "ready"}, {"type": "done", "answer": {"response": {"cells": cells}}}]
    monkeypatch.setattr(smoke.subprocess, "run", _proc(0, "".join(json.dumps(m) + "\n" for m in messages)))
    with pytest.raises(RuntimeError, match="time zone"):
        smoke.check_viewer_time_zones(Path("ddviewer.exe"), tmp_path)


@pytest.mark.parametrize("which", [0, 1], ids=["viewer", "common"])
@pytest.mark.parametrize("change", ["none", "missing", "changed"])
def test_check_static_assets(smoke: ModuleType, tmp_path: Path, which: int, change: str) -> None:
    """The exe must have each of the Viewer's and the shared static files, with the source's bytes."""
    static, target = smoke.STATIC_FILES[which]
    copies = tmp_path / "ddviz" / target
    copies.mkdir(parents=True)
    sources = sorted(static.iterdir())
    for source in sources:
        (copies / source.name).write_bytes(source.read_bytes())
    if change == "none":
        smoke.check_static_assets(tmp_path / "ddviz", static, target)
        return
    first = copies / sources[0].name
    if change == "missing":
        first.unlink()
    else:
        first.write_bytes(b"old")
    with pytest.raises(RuntimeError, match="missing or changed"):
        smoke.check_static_assets(tmp_path / "ddviz", static, target)


def test_check_static_assets_fails_without_sources(smoke: ModuleType, tmp_path: Path) -> None:
    """No source files to compare fails rather than passes."""
    with pytest.raises(RuntimeError, match="no static files"):
        smoke.check_static_assets(tmp_path, tmp_path / "nothing", Path("_internal"))


# --- the distributions left out

_EXCLUDED = {"charset-normalizer": ("charset_normalizer",), "pytest": ("_pytest", "py", "pytest")}


@pytest.fixture
def kept(tmp_path: Path) -> Path:
    """Make a distribution folder with only kept packages, some named like the excluded ones."""
    folder = tmp_path / "ddviz"
    for name in ("_internal/pyarrow", "_internal/numpy-2.5.4.dist-info", "licenses/pyarrow-26.0.0", "licenses/python-3.13.13"):
        (folder / name).mkdir(parents=True)
    (folder / "_internal" / "pyexpat.pyd").write_bytes(b"MZ")
    return folder


def test_check_excluded_passes_on_kept_packages_named_like_excluded_ones(smoke: ModuleType, kept: Path) -> None:
    """pyarrow, pyexpat and python begin with py, a module of pytest's, and pass."""
    smoke.check_excluded(kept, _EXCLUDED)


@pytest.mark.parametrize(
    "name",
    [
        "_internal/charset_normalizer",
        "_internal/charset_normalizer-3.5.2.dist-info",
        "licenses/charset-normalizer-3.5.2",
        "_internal/_pytest",
        "licenses/pytest-9.1.1",
    ],
)
def test_check_excluded_fails_on_a_folder_of_an_excluded_distribution(
    smoke: ModuleType, kept: Path, name: str
) -> None:
    """A module's folder, a dist-info or a licenses folder of an excluded distribution fails, naming it."""
    (kept / name).mkdir()
    with pytest.raises(RuntimeError, match=Path(name).name):
        smoke.check_excluded(kept, _EXCLUDED)


def test_check_excluded_fails_on_an_extension_module_of_an_excluded_distribution(
    smoke: ModuleType, kept: Path
) -> None:
    """A module as a file in _internal, an extension module, fails too."""
    (kept / "_internal" / "py.cp313-win_amd64.pyd").write_bytes(b"MZ")
    with pytest.raises(RuntimeError, match=r"py\.cp313-win_amd64\.pyd"):
        smoke.check_excluded(kept, _EXCLUDED)


def test_check_excluded_names_every_bundled_one(smoke: ModuleType, kept: Path) -> None:
    """All the bundled ones are named, not only the first."""
    for name in ("_internal/pytest", "licenses/charset-normalizer-3.5.2"):
        (kept / name).mkdir()
    with pytest.raises(RuntimeError) as error:
        smoke.check_excluded(kept, _EXCLUDED)
    assert str(kept / "_internal" / "pytest") in str(error.value)
    assert str(kept / "licenses" / "charset-normalizer-3.5.2") in str(error.value)


def test_check_excluded_checks_the_shared_list_by_default(smoke: ModuleType, kept: Path) -> None:
    """Without a list, it checks packaging/excluded_packages.py's, which has requests."""
    (kept / "licenses" / "requests-2.34.2").mkdir()
    with pytest.raises(RuntimeError, match="requests"):
        smoke.check_excluded(kept)


# --- running the exe's check


def test_run_check_passes_on_the_success_line(modules: tuple) -> None:
    """Exit 0 with the one JSON line passes, and the exe gets the option with a timeout."""
    desktop_check, _ = modules
    seen = {}

    def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        seen.update(args=args, **kwargs)
        return subprocess.CompletedProcess(args, 0, _OK, "")

    desktop_check.run_check(Path("ddviz.exe"), run)
    assert seen["args"] == ["ddviz.exe", "--check-desktop-runtime"]
    assert seen["timeout"] == 120


@pytest.mark.parametrize(
    ("result", "message"),
    [
        ({"returncode": 1, "stdout": "", "stderr": "Failed to resolve"}, "exited 1"),
        ({"stdout": ""}, "printed"),
        ({"stdout": "ok\n"}, "printed"),
        ({"stdout": '{"type":"other"}\n'}, "printed"),
        ({"stdout": _OK + _OK}, "printed"),
    ],
    ids=["non-zero exit", "no output", "not json", "other json", "twice"],
)
def test_run_check_fails_without_the_success_line(
    modules: tuple, result: dict, message: str
) -> None:
    """A non-zero exit or any output but the success line fails."""
    desktop_check, _ = modules
    with pytest.raises(RuntimeError, match=message):
        desktop_check.run_check(Path("ddviz.exe"), _proc(**result))


def test_run_check_fails_on_a_timeout(modules: tuple) -> None:
    """A check that does not end in time fails."""
    desktop_check, _ = modules

    def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        raise subprocess.TimeoutExpired(args, kwargs["timeout"])

    with pytest.raises(RuntimeError, match="took over"):
        desktop_check.run_check(Path("ddviz.exe"), run)


# --- marking


def test_mark_reads_back(modules: tuple, tmp_path: Path) -> None:
    """The mark is written and found."""
    _, zone_mark = modules
    dll = tmp_path / "a.dll"
    dll.write_bytes(b"MZ")
    zone_mark.mark(dll)
    assert zone_mark.is_marked(dll)
    with open(zone_mark.stream(dll), "rb") as f:
        assert f.read() == b"[ZoneTransfer]\r\nZoneId=3\r\n"


def test_mark_fails_when_it_cannot_be_written(modules: tuple, tmp_path: Path) -> None:
    """A mark that cannot be written fails instead of being skipped."""
    _, zone_mark = modules
    with pytest.raises(RuntimeError, match="cannot mark"):
        zone_mark.mark(tmp_path / "missing" / "a.dll")


def test_mark_fails_when_it_does_not_read_back(
    modules: tuple, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """A mark that reads back differently (a file system that drops it) fails."""
    _, zone_mark = modules
    dll = tmp_path / "a.dll"
    dll.write_bytes(b"MZ")
    monkeypatch.setattr(zone_mark, "MARK", b"[ZoneTransfer]")
    real_open = open

    def short_open(path: str, mode: str = "r", *args: object) -> object:
        f = real_open(path, mode, *args)
        if "r" in mode:
            f.read = lambda *a: b""
        return f

    monkeypatch.setattr("builtins.open", short_open)
    with pytest.raises(RuntimeError, match="reads back"):
        zone_mark.mark(dll)


# --- the marked copy


def test_check_marked_copy_marks_the_copy_and_checks_twice(
    modules: tuple, dist: Path, tmp_path: Path
) -> None:
    """Every DLL of the copy is marked, unblocked by the exe, and checked again; the original stays unmarked."""
    desktop_check, zone_mark = modules
    calls: list[list[str]] = []
    work = tmp_path / "tmp" / "exe-smoke"
    marked_seen = []

    unblock = _unblocking(zone_mark, calls)

    def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        internal = Path(args[0]).parent / "_internal"
        marked_seen.append([zone_mark.is_marked(d) for d in zone_mark.dlls(internal)])
        return unblock(args, **kwargs)

    assert desktop_check.check_marked_copy(dist, work, run) == len(_DLLS)
    assert len(calls) == 2
    assert Path(calls[0][0]).parent.parent.parent == work
    assert calls[0][0] != str(dist / "ddviz.exe")
    assert marked_seen == [[True] * len(_DLLS), [False] * len(_DLLS)]
    assert not any(zone_mark.is_marked(d) for d in zone_mark.dlls(dist))
    assert list(work.iterdir()) == []


def test_check_marked_copy_fails_when_marks_remain(
    modules: tuple, dist: Path, tmp_path: Path
) -> None:
    """A check that passes but leaves the marks fails."""
    desktop_check, _ = modules
    work = tmp_path / "work"
    with pytest.raises(RuntimeError, match="still marked"):
        desktop_check.check_marked_copy(dist, work, _proc())
    assert list(work.iterdir()) == []


def test_check_marked_copy_fails_when_a_dll_changes(
    modules: tuple, dist: Path, tmp_path: Path
) -> None:
    """Unblocking must not change the DLLs' content."""
    desktop_check, zone_mark = modules
    with pytest.raises(RuntimeError, match="changed"):
        desktop_check.check_marked_copy(
            dist, tmp_path / "work", _unblocking(zone_mark, [], change=True)
        )


def test_check_marked_copy_fails_when_marking_fails(
    modules: tuple, dist: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A mark that cannot be written fails the smoke test without running the exe."""
    desktop_check, zone_mark = modules

    def fail(path: Path) -> None:
        raise RuntimeError(f"cannot mark {path}")

    monkeypatch.setattr(zone_mark, "mark", fail)
    work = tmp_path / "work"
    with pytest.raises(RuntimeError, match="cannot mark"):
        desktop_check.check_marked_copy(dist, work, lambda *a, **k: pytest.fail("ran"))
    assert list(work.iterdir()) == []


def test_check_marked_copy_fails_without_the_required_dlls(
    modules: tuple, dist: Path, tmp_path: Path
) -> None:
    """A copy without pythonnet's or the SDK's DLLs fails, not passes with less to check."""
    desktop_check, _ = modules
    (dist / "_internal" / "webview" / "lib" / "Microsoft.Web.WebView2.Core.dll").unlink()
    with pytest.raises(RuntimeError, match="Microsoft.Web.WebView2.Core.dll"):
        desktop_check.check_marked_copy(
            dist, tmp_path / "work", lambda *a, **k: pytest.fail("ran")
        )


def test_check_marked_copy_fails_on_a_timeout_and_cleans_up(
    modules: tuple, dist: Path, tmp_path: Path
) -> None:
    """A check that times out fails, and the folder of the run is removed."""
    desktop_check, _ = modules
    work = tmp_path / "work"
    (work / "other").mkdir(parents=True)

    def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess:
        raise subprocess.TimeoutExpired(args, kwargs["timeout"])

    with pytest.raises(RuntimeError, match="took over"):
        desktop_check.check_marked_copy(dist, work, run)
    assert [p.name for p in work.iterdir()] == ["other"]
