"""Tests of the tasks the UI server hands to workers."""

from __future__ import annotations

import json

import pytest

from ddviz.shared.scatter import ExpressionFilter, Filter, ScatterSpec, as_read
from ddviz.shared.tasks import (
    TASKS,
    ConvertTask,
    DuplicateFlagTask,
    FilterFlagTask,
    FlagCheckTask,
    FlagExpressionTask,
    FlagTask,
    JoinConvertTask,
    JoinedFiles,
    JoinEqualTask,
    JoinRowsTask,
    JoinSummaryTask,
    JoinTask,
    LargeTableTask,
    LevelIndexTask,
    LevelSearchTask,
    NonnullTask,
    PlotDataTask,
    PlotTask,
    SchemaTask,
    SelectionFlagTask,
    SelectionTask,
    SourceFiles,
    StatisticsTask,
    SummaryTask,
    Task,
    task_from_dict,
    task_to_dict,
)


def _every_task(spec: ScatterSpec) -> list[Task]:
    """Return one task of each kind."""
    return [
        SchemaTask(["a.parquet", "b.parquet"]),
        NonnullTask(["a.parquet", "b.parquet"], ["x", "y"], []),
        ConvertTask(
            "schema.parquet",
            {"x": "Float64"},
            ["a.parquet"],
            [{"x": "a/x.parquet", "source": "a/s.parquet"}],
            {"source": "source"},
        ),
        JoinTask(
            [{"left": "k", "right": "lot"}],
            {"k": ["a/k.parquet", "b/k.parquet"]},
            {"lot": ["r/lot.parquet"]},
            [3, 4],
            5,
            ["a/m.parquet", "b/m.parquet"],
            "_joined",
            ["a/j.parquet", "b/j.parquet"],
        ),
        JoinConvertTask(
            {"v_joined": "v"},
            {"v": ["r/v.parquet"]},
            [3, 4],
            [1],
            ["b/m.parquet"],
            [{"v_joined": "b/v.parquet"}],
        ),
        FlagTask("t", "t_ge_10", "ge", 10.0, [">= 10", "< 10"], ["a/t.parquet"], ["a/f.parquet"]),
        FlagCheckTask('pl.col("t")', {"t": ["schema.parquet", "t"]}, ["label"]),
        FlagExpressionTask('pl.col("t")', "f", {"t": ["a/t.parquet"]}, ["a/f.parquet"]),
        SelectionFlagTask("s", "unselected", "B", spec, ["a/p.parquet"], ["a/s.parquet"], [10]),
        DuplicateFlagTask(
            {"t": ["a/t.parquet", "b/t.parquet"], "u": ["a/u.parquet", "b/u.parquet"]},
            "duplicated",
            ["duplicated", "unique"],
            ["a/d.parquet", "b/d.parquet"],
            [10, 20],
        ),
        FilterFlagTask(
            Filter("g", levels=["a", "b"], nulls=True),
            {"g": ["a/g.parquet", "b/g.parquet"]},
            "g_in_a_b_or_null",
            ["True", "False"],
            ["a/f.parquet", "b/f.parquet"],
        ),
        JoinEqualTask(
            [{"left": "v", "right": "v"}],
            {"v": ["a/v.parquet", "b/v.parquet"]},
            {"v": ["r/v.parquet"]},
            [3, 4],
            ["a/m.parquet", "b/m.parquet"],
        ),
        JoinSummaryTask(
            [{"left": "k", "right": "id"}],
            {"k": ["a/k.parquet", "b/k.parquet"]},
            {"id": ["r/id.parquet"]},
            ["a/m.parquet", "b/m.parquet"],
            7,
            5,
        ),
        JoinRowsTask(
            "parquet",
            "key",
            [{"left": "k", "right": "id"}],
            ["a/m.parquet", "b/m.parquet"],
            ["k", "x", "source", "filename"],
            {"source": "source", "filename": "filename"},
            {"k": ["a/k.parquet", "b/k.parquet"]},
            SourceFiles(["a.parquet", "b.parquet"], [3, 4], "a/schema.parquet", {"x": "Float64"}, {"source": "source"}),
            ["id", "v"],
            {},
            {"id": ["r/id.parquet"]},
            SourceFiles(["r.parquet"], [5], "r/schema.parquet", {"v": "Float64"}, {}),
            "token",
        ),
        PlotTask(spec),
        SelectionTask(spec),
        LargeTableTask(
            "read",
            spec,
            ["x", "y"],
            {},
            40,
            {"flag": ["a/flag.parquet", "b/flag.parquet"]},
            SourceFiles(
                ["a.parquet", "b.parquet"],
                [3, 4],
                "schema.parquet",
                {"y": "Int64", "filename": "String"},
                {"filename": "filename"},
            ),
            "__selected__",
            {"seq": 3, "rows": [0, 100], "columns": [10, 12], "view": {"filters": {"equals": {"__selected__": ["true"]}}}},
            "cache/table",
            2,
            "all:3",
        ),
        SummaryTask([["a/x.parquet", "b/x.parquet"], ["a/y.parquet", "b/y.parquet"]], ["x", "y"]),
        LevelIndexTask(["a/g.parquet", "b/g.parquet"], "g", "level-index/1.parquet", "id 7", "count"),
        LevelSearchTask("level-index/1.parquet", "id 7", "count"),
        PlotDataTask(
            "csv",
            "drawn",
            ["x", "y"],
            {"x": ["a/x.parquet"]},
            SourceFiles(
                ["a.parquet"],
                [3],
                "schema.parquet",
                {"y": "Int64"},
                {},
                JoinedFiles(
                    {"_joined": None, "v": "v"},
                    ["a/m.parquet"],
                    {},
                    SourceFiles(["r.parquet"], [5], "r/schema.parquet", {"v": "Float64"}, {}),
                ),
            ),
            "token",
            spec,
        ),
        StatisticsTask("parquet", "token", spec),
    ]


def test_every_kind_has_a_task(scatter_spec: ScatterSpec) -> None:
    """Each kind names one task type, and every type is listed."""
    assert sorted(TASKS) == sorted(t.KIND for t in _every_task(scatter_spec))


def test_a_flag_of_an_expression_card_survives_json() -> None:
    """A flag of a card of an expression, reading its column as it is, comes back the same: its condition read back as an expression (Issue #680)."""
    task = FilterFlagTask(ExpressionFilter('pl.col("t") > 1', ["t"]), {as_read("t"): ["a/t.parquet"]}, "expr_filter", ["in", "out"], ["a/e.parquet"])
    assert task_from_dict({**json.loads(json.dumps(task_to_dict(task))), "out": "tasks/1"}) == task


def test_tasks_survive_json(scatter_spec: ScatterSpec) -> None:
    """A task sent as JSON with the pool's ``"out"`` comes back the same."""
    for task in _every_task(scatter_spec):
        data = json.loads(json.dumps(task_to_dict(task)))
        assert data["kind"] == task.KIND
        assert task_from_dict({**data, "out": "tasks/1"}) == task


def test_unknown_kind() -> None:
    """An unknown kind is refused."""
    with pytest.raises(ValueError, match="unknown task kind"):
        task_from_dict({"kind": "nope"})
