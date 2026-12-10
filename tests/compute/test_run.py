"""Tests of running a task the UI server described."""

from __future__ import annotations

from pathlib import Path

import pytest

from ddviz.compute.tasks import run
from ddviz.compute.tasks.run import RUNNERS, preload, run_task
from ddviz.shared.manifest import read_manifest
from ddviz.shared.tasks import TASKS, SchemaTask, task_to_dict


def test_run_task_makes_the_directory_and_runs_the_task(
    tmp_path: Path, scatter_path: Path
) -> None:
    """A schema task writes its manifest into a directory it makes."""
    out = tmp_path / "tasks" / "1"
    run_task({**task_to_dict(SchemaTask([str(scatter_path)])), "out": str(out)}, print)
    names = [c["name"] for c in read_manifest(out)["columns"]]
    assert names == ["x", "y", "label", "color", "facet"]


def test_run_task_refuses_an_unknown_kind(tmp_path: Path) -> None:
    """An unknown kind is an error."""
    with pytest.raises(ValueError, match="unknown task kind"):
        run_task({"kind": "nope", "out": str(tmp_path / "out")}, print)


def test_every_task_type_has_a_runner() -> None:
    """Each type of task the server can send has its function."""
    assert set(RUNNERS) == set(TASKS.values())


def test_the_loader_of_each_type_gives_its_function() -> None:
    """The loader of each type of task imports its module and returns that type's function."""
    for kind, load in RUNNERS.items():
        assert callable(load()[kind])


def test_preload_calls_each_loader_once_in_order(monkeypatch: pytest.MonkeyPatch) -> None:
    """A loader that two types share is called once, in the order of `RUNNERS`."""
    loaded = []

    def first() -> dict:
        loaded.append("first")
        return {}

    def second() -> dict:
        loaded.append("second")
        return {}

    monkeypatch.setattr(run, "RUNNERS", {int: first, float: second, str: first})
    preload(lambda: False)
    assert loaded == ["first", "second"]


def test_preload_stops_when_told(monkeypatch: pytest.MonkeyPatch) -> None:
    """Once `stop` says True (the task came), no further loader is called."""
    loaded = []
    monkeypatch.setattr(
        run, "RUNNERS", {int: lambda: loaded.append("first"), float: lambda: loaded.append("second")}
    )
    answers = iter([False, True])
    preload(lambda: next(answers))
    assert loaded == ["first"]


def test_preload_loads_nothing_when_the_task_came_first(monkeypatch: pytest.MonkeyPatch) -> None:
    """A task already there when the worker is ready skips every loader."""
    loaded = []
    monkeypatch.setattr(run, "RUNNERS", {int: lambda: loaded.append("first")})
    preload(lambda: True)
    assert loaded == []
