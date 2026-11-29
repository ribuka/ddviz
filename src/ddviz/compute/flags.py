"""Write the parts of a flag column from the parts of the numeric column it cuts (`ddviz.shared.flags`, Issue #387)."""

from __future__ import annotations

import os
from pathlib import Path

import polars as pl

from ddviz.compute.progress import Emit
from ddviz.shared.cache import PARTIAL
from ddviz.shared.manifest import write_manifest
from ddviz.shared.tasks import FlagTask

# How each operator compares a value with the threshold.
_COMPARE = {
    "gt": lambda c, v: c > v,
    "ge": lambda c, v: c >= v,
    "lt": lambda c, v: c < v,
    "le": lambda c, v: c <= v,
}


def _flag_expr(task: FlagTask, dtype: pl.DataType) -> tuple[pl.Expr, pl.Expr]:
    """Return the values of the flag and whether each row has one, from the values of the column it cuts.

    Parameters
    ----------
    task : FlagTask
        The flag.
    dtype : polars.DataType
        The type of the column it cuts.

    Returns
    -------
    tuple of (polars.Expr, polars.Expr)
        The flag (String): null where the value is null or NaN (polars
        takes NaN for more than any number), else ``texts[0]`` where the
        condition holds, ``texts[1]`` elsewhere; ±inf compare as numbers.
        Then whether a row's value is neither null nor NaN.
    """
    column = pl.col(task.column)
    missing = column.is_null()
    if dtype.is_float():
        missing = missing | column.is_nan()
    held, other = task.texts
    flag = (
        pl.when(missing)
        .then(pl.lit(None, dtype=pl.String))
        .when(_COMPARE[task.op](column, task.value))
        .then(pl.lit(held))
        .otherwise(pl.lit(other))
        .alias(task.name)
    )
    return flag, ~missing


def run_flag(task: FlagTask, out: Path, emit: Emit) -> None:
    """Write each part of a flag column, from the part of the same file of the column it cuts, and count its non-null values.

    A part is streamed from its source part to a temporary name, then
    renamed, so that it appears only once complete.

    Parameters
    ----------
    task : FlagTask
        The flag and the parts to read and write.
    out : pathlib.Path
        Directory to write the result into: the manifest, with ``nonnull``,
        the non-null values of each part written.
    emit : callable
        Receives a ``progress`` message before each part, with ``done`` and
        ``total`` counts.
    """
    nonnull: dict[str, int] = {}
    total = len(task.parts)
    for done, (source, part) in enumerate(zip(task.sources, task.parts, strict=True)):
        emit(
            {
                "type": "progress",
                "stage": "convert",
                "column": task.name,
                "done": done,
                "total": total,
            }
        )
        scan = pl.scan_parquet(source)
        flag, present = _flag_expr(task, scan.collect_schema()[task.column])
        partial = Path(part + PARTIAL)
        partial.parent.mkdir(parents=True, exist_ok=True)
        scan.select(flag).sink_parquet(partial)
        os.replace(partial, part)
        nonnull[part] = scan.select(present.sum()).collect().item()
    write_manifest(out, {"kind": "flag", "nonnull": nonnull})
