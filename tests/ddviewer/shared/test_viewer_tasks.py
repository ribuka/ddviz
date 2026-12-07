"""Tests of the table's tasks as JSON."""

from __future__ import annotations

import json

import pytest

from ddviewer.shared.tasks import TableTask


def test_a_task_comes_back_from_its_json() -> None:
    """The child reads the task the server wrote; the pool's ``out`` is ignored."""
    task = TableTask("read", ("C:/d/a.parquet", "C:/d/b.parquet"), "C:/cache/1", {"seq": 3, "rows": [0, 5], "columns": [0, 2]})
    data = json.loads(json.dumps({**task.to_dict(), "out": "C:/tasks/1"}))
    assert TableTask.from_dict(data) == task


def test_an_unknown_op_is_refused() -> None:
    """A task of another kind is an error, not a guess."""
    with pytest.raises(ValueError, match="unknown table task: 'plot'"):
        TableTask.from_dict({"op": "plot", "files": [], "cache_dir": "", "request": {}})
