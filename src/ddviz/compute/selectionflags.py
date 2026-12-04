"""Write the parts of a flag of the selected rows: one step's selected rows painted over the parts before, or over the base value (Issue #464).

A step picks the rows `ddviz.compute.selection.selection_filter` selects in
the spec of its selection layer, as the selection table and the file of
the selected rows do, as row numbers across the source files: a
categorical axis stacks the points in the order of every row
(`ddviz.compute.selection._stacked`), so a file's rows are not selected
apart from the others. The server paints the steps one at a time, so each
row holds the value of the last step that selected it, or the base value;
no row is null.
"""

from __future__ import annotations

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

# The column of whether the step picked each row, beside the value before.
_PICKED = "__picked"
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


def _write(picked: np.ndarray, label: str, name: str, before: str | None, base: str, part: str) -> None:
    """Write a part: `label` on the rows picked, the value before (a part's column, or the base) on the others.

    The value is a ``when`` over the rows picked: on 100M rows,
    ``replace_strict`` of a column of numbers peaked at about 1.8 GiB, as it
    holds the whole column, and ``when`` at about 0.4 GiB (docs/spec.md,
    "範囲選択のフラグ").
    """
    frame = pl.LazyFrame({_PICKED: picked})
    fallback = pl.lit(base, pl.String)
    if before is not None:
        frame = pl.concat([pl.scan_parquet(before).select(pl.col(name).alias(_BEFORE)), frame], how="horizontal")
        fallback = pl.col(_BEFORE)
    value = pl.when(pl.col(_PICKED)).then(pl.lit(label, pl.String)).otherwise(fallback)
    sink_part(frame.select(value.alias(name)), part)


def run_selection_flag(task: SelectionFlagTask, out: Path, emit: Emit) -> None:
    """Write each part of a flag of the selected rows, its step painted over the parts before or over the base, and count its non-null values.

    Each part is written under a temporary name, then renamed.

    Parameters
    ----------
    task : SelectionFlagTask
        The flag, its step, the parts before and the parts to write.
    out : pathlib.Path
        Directory to write the result into: the manifest, with ``nonnull``,
        the non-null values of each part written (its rows).
    emit : callable
        Receives a ``progress`` message before the selection and each part,
        with ``done`` and ``total`` counts.
    """
    total = 1 + len(task.parts)
    emit({"type": "progress", "stage": "convert", "column": task.name, "done": 0, "total": total})
    rows = selected_rows(task.spec)
    starts = np.cumsum([0, *task.rows])
    for i, part in enumerate(task.parts):
        emit({"type": "progress", "stage": "convert", "column": task.name, "done": 1 + i, "total": total})
        picked = np.zeros(task.rows[i], dtype=bool)
        lo, hi = np.searchsorted(rows, starts[i : i + 2])
        picked[rows[lo:hi] - starts[i]] = True
        before = None if task.previous is None else task.previous[i]
        _write(picked, task.label, task.name, before, task.base, part)
    write_manifest(out, {"kind": "selection-flag", "nonnull": dict(zip(task.parts, task.rows, strict=True))})
