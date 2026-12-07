"""Tests of the table's tasks as JSON."""

from __future__ import annotations

import json

import pytest

from ddviewer.shared.tasks import (
    EXPRESSION_CHECK,
    EXPRESSION_WRITE,
    ExpressionCheckTask,
    ExpressionWriteTask,
    JoinSourceTask,
    JoinTask,
    TableTask,
)
from ddviewer.shared.transforms import JoinedFiles, Transform


def test_a_task_comes_back_from_its_json() -> None:
    """The child reads the task the server wrote; the pool's ``out`` is ignored."""
    task = TableTask("read", ("C:/d/a.parquet", "C:/d/b.parquet"), "C:/cache/1", {"seq": 3, "rows": [0, 5], "columns": [0, 2]})
    data = json.loads(json.dumps({**task.to_dict(), "out": "C:/tasks/1"}))
    assert TableTask.from_dict(data) == task


def test_an_unknown_op_is_refused() -> None:
    """A task of another kind is an error, not a guess."""
    with pytest.raises(ValueError, match="unknown table task: 'plot'"):
        TableTask.from_dict({"op": "plot", "files": [], "cache_dir": "", "request": {}})


ADDED = Transform(2, "expression", {"name": "m", "expr": 'pl.col("n") * 2'}, ("m",), ("n",), "C:/cache/1/transforms/2.parquet")
#: A join by rows: no file, its columns read from the joined table's files.
BY_ROWS = Transform(
    1, "join", {"path": "C:/j", "by": "rows", "keys": []}, ("k_joined", "v"), (), None, True,
    JoinedFiles(("C:/j/a.parquet", "C:/j/b.parquet"), {"k_joined": "k", "v": "v"}),
)


@pytest.mark.parametrize(
    "task",
    [
        TableTask("info", ("C:/d/a.parquet",), "C:/cache/1", {}, (ADDED,)),
        ExpressionCheckTask(("C:/d/a.parquet",), (ADDED,), 'pl.col("m") + 1'),
        ExpressionWriteTask(("C:/d/a.parquet",), (), 'pl.col("n") + 1', " k ", "C:/cache/1/transforms/3.parquet"),
        TableTask("info", ("C:/d/a.parquet",), "C:/cache/1", {}, (BY_ROWS, ADDED)),
        JoinSourceTask(("C:/j/a.parquet",), "C:/cache/1"),
        JoinTask(
            ("C:/d/a.parquet",), (ADDED,), "key", ({"left": "n", "right": "k"},), ("C:/j/a.parquet",), 7, ("n", "m"),
            "C:/cache/1/transforms/3.parquet",
        ),
    ],
    ids=["table with a transform", "expression check", "expression write", "table with a join by rows", "join source", "join"],
)
def test_the_tasks_with_transforms_come_back_from_their_json(task: object) -> None:
    """Each task, its transforms included, is read back as written; the pool's ``out`` is ignored."""
    data = json.loads(json.dumps({**task.to_dict(), "out": "C:/tasks/1"}))
    assert type(task).from_dict(data) == task


def test_the_ops_of_the_expression_tasks() -> None:
    """The child tells the tasks of a column by expression by their ``op``."""
    assert ExpressionCheckTask((), (), "x").to_dict()["op"] == EXPRESSION_CHECK
    assert ExpressionWriteTask((), (), "x", "n", "p").to_dict()["op"] == EXPRESSION_WRITE
