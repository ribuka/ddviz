"""Write the parts of a flag of the selected rows: the base value, painted over by each step's selected rows (Issue #464).

A step picks the rows `ddviz.compute.selection.selection_filter` selects in
the spec of its selection layer, as the selection table and the file of
the selected rows do, as row numbers across the source files: a
categorical axis stacks the points in the order of every row
(`ddviz.compute.selection._stacked`), so a file's rows are not selected
apart from the others. Each row holds the value of the last step that
selected it, or the base value; no row is null.
"""

from __future__ import annotations

import dataclasses
from pathlib import Path

import numpy as np
import polars as pl

from ddviz.compute.aggregate import INDEX
from ddviz.compute.parts import sink_part
from ddviz.compute.progress import Emit
from ddviz.compute.scan import scan_columns
from ddviz.compute.selection import selection_columns, selection_filter
from ddviz.shared.manifest import write_manifest
from ddviz.shared.scatter import ScatterSpec
from ddviz.shared.tasks import SelectionFlagTask

# The column of the value of the step that painted each row last (its place
# among the values, -1 for none), beside the value of the rows no step
# painted.
_STEP = "__step"
_BEFORE = "__before"


def selected_rows(spec: ScatterSpec) -> np.ndarray:
    """Return the row numbers across the source files that the selection of `spec` picks, in order."""
    found = (
        scan_columns({c: spec.files[c] for c in selection_columns(spec)}, INDEX)
        .filter(*selection_filter(spec, INDEX))
        .select(INDEX)
        .collect(engine="streaming")[INDEX]
    )
    return np.sort(found.to_numpy())


def _value_dtype(count: int) -> type[np.signedinteger]:
    """Return the smallest integer type of the places of `count` values, -1 included."""
    return np.int8 if count <= np.iinfo(np.int8).max else np.int32


def _write(
    painted: np.ndarray, values: list[str], name: str, before: str | None, base: str, part: str
) -> None:
    """Write a part: the value painted on each row, or the value before (a part's column, or the base).

    The values are a chain of ``when``, one per value: on 100M rows,
    ``replace_strict`` of the places peaked at about 1.8 GiB, as it holds
    the whole column, and the chain at about 0.4 GiB (docs/spec.md,
    "範囲選択のフラグ").
    """
    frame = pl.LazyFrame({_STEP: painted})
    fallback = pl.lit(base, pl.String)
    if before is not None:
        frame = pl.concat([pl.scan_parquet(before).select(pl.col(name).alias(_BEFORE)), frame], how="horizontal")
        fallback = pl.col(_BEFORE)
    chain = None
    for i, value in enumerate(values):
        chain = (pl.when if chain is None else chain.when)(pl.col(_STEP) == i).then(pl.lit(value, pl.String))
    sink_part(frame.select((fallback if chain is None else chain.otherwise(fallback)).alias(name)), part)


def run_selection_flag(task: SelectionFlagTask, out: Path, emit: Emit) -> None:
    """Write each part of a flag of the selected rows, painting its steps over the parts before or over the base, and count its non-null values.

    With the parts before the last step (`SelectionFlagTask.previous`), the
    last step alone is painted over them; without, every step over the
    base. A step that reads the flag itself (a later one, on Color) reads it
    as the steps before it left it: the parts before, or those steps
    written to `out`. Each part is written under a temporary name, then
    renamed.

    Parameters
    ----------
    task : SelectionFlagTask
        The flag, its steps, the parts before and the parts to write.
    out : pathlib.Path
        Directory to write the result into: the manifest, with ``nonnull``,
        the non-null values of each part written (its rows).
    emit : callable
        Receives a ``progress`` message before each step and each part, with
        ``done`` and ``total`` counts.
    """
    specs, labels = task.specs, task.labels
    if task.previous is not None:
        specs, labels = specs[-1:], labels[-1:]
    values = list(dict.fromkeys(labels))
    starts = np.cumsum([0, *task.rows])
    painted = [np.full(n, -1, dtype=_value_dtype(len(values))) for n in task.rows]
    total = len(specs) + len(task.parts)
    for k, spec in enumerate(specs):
        emit({"type": "progress", "stage": "convert", "column": task.name, "done": k, "total": total})
        if task.name in spec.files:
            spec = dataclasses.replace(spec, files={**spec.files, task.name: _state(task, painted, values, k, out)})
        rows = selected_rows(spec)
        for i, steps in enumerate(painted):
            lo, hi = np.searchsorted(rows, starts[i : i + 2])
            steps[rows[lo:hi] - starts[i]] = values.index(labels[k])
    for i, part in enumerate(task.parts):
        emit({"type": "progress", "stage": "convert", "column": task.name, "done": len(specs) + i, "total": total})
        before = None if task.previous is None else task.previous[i]
        _write(painted[i], values, task.name, before, task.base, part)
    write_manifest(out, {"kind": "selection-flag", "nonnull": dict(zip(task.parts, task.rows, strict=True))})


def _state(task: SelectionFlagTask, painted: list[np.ndarray], values: list[str], k: int, out: Path) -> list[str]:
    """Return the parts of the flag as the steps before step `k` left it: the parts before, or those steps written to `out`."""
    if k == 0:
        if task.previous is None:
            raise ValueError(f"the first step reads the flag itself: {task.name}")
        return task.previous
    parts = [str(out / f"state{k}" / f"{i}.parquet") for i in range(len(painted))]
    for i, part in enumerate(parts):
        before = None if task.previous is None else task.previous[i]
        _write(painted[i], values, task.name, before, task.base, part)
    return parts
