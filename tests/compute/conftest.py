"""Fixtures of the compute tests: the large table's task run on a spec (`ddviz.compute.tasks.largetable`)."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from ddviz.compute.tasks.largetable import run_large_table
from ddviz.shared.manifest import read_manifest
from ddviz.shared.scatter import ScatterSpec
from ddviz.shared.tasks import LargeTableTask, SourceFiles, TableCopy

# The source files of a task whose columns are all read from parts.
NO_SOURCE = SourceFiles([], [], "", {}, {})
# The hidden column of the selected rows, and the view that keeps them.
SELECTED = "__selected__"
KEEP_SELECTED = {"filters": {"equals": {SELECTED: ["true"]}}}

RunTable = Callable[..., dict]


@pytest.fixture
def run_table_task(tmp_path: Path) -> RunTable:
    """Return a function that runs the large table's task and returns its manifest.

    It takes the op, the spec, the columns, the request, and optionally the
    parts, the source files, the types, the version, the hidden
    column's name (empty for a table of every row), what the table
    shows (`LargeTableTask.table`) and the copy (`LargeTableTask.copy`);
    the cache of the
    sorts and filters is a directory of the test's own, kept across calls.
    """
    cache = tmp_path / "table-cache"
    cache.mkdir()
    runs = iter(range(1_000_000))

    def run(
        op: str,
        spec: ScatterSpec,
        columns: list[str],
        request: dict,
        *,
        parts: dict[str, list[str]] | None = None,
        source: SourceFiles = NO_SOURCE,
        dtypes: dict[str, str] | None = None,
        total: int | None = None,
        version: int = 0,
        selected: str = SELECTED,
        table: str = "selection",
        copy: TableCopy | None = None,
    ) -> dict:
        out = tmp_path / f"run-{next(runs)}"
        out.mkdir()
        task = LargeTableTask(
            op=op,
            spec=spec,
            columns=columns,
            dtypes=dtypes or {},
            total_columns=len(columns) if total is None else total,
            parts=parts or {},
            source=source,
            selected=selected,
            request=request,
            cache_dir=str(cache),
            version=version,
            table=table,
            copy=copy,
        )
        run_large_table(task, out, lambda _: None)
        return read_manifest(out)

    return run


@pytest.fixture
def read_selected(run_table_task: RunTable) -> Callable[[ScatterSpec, list[str]], dict]:
    """Return a function that reads every selected row of columns of a spec's files (`ScatterSpec.files`) with the large table's task, and returns the response."""

    def read(spec: ScatterSpec, columns: list[str]) -> dict:
        request = {"seq": 1, "rows": [0, 10**9], "columns": [0, len(columns)], "view": KEEP_SELECTED}
        parts = {c: spec.files[c] for c in columns}
        return run_table_task("read", spec, columns, request, parts=parts)["response"]

    return read
