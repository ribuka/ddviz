"""Write the parts of a flag column from the parts of the column it cuts (`ddviz.shared.flags`, Issue #387, #403)."""

from __future__ import annotations

import os
from pathlib import Path

import polars as pl

from ddviz.compute.progress import Emit
from ddviz.compute.rowfilter import contains_keywords
from ddviz.compute.temporal import as_number, temporal_kind
from ddviz.shared.cache import PARTIAL
from ddviz.shared.flags import RANGE_OP
from ddviz.shared.manifest import write_manifest
from ddviz.shared.tasks import FlagTask

# How each operator compares a value with the threshold or the text.
_COMPARE = {
    "gt": lambda c, v: c > v,
    "ge": lambda c, v: c >= v,
    "lt": lambda c, v: c < v,
    "le": lambda c, v: c <= v,
    RANGE_OP: lambda c, v: c.is_between(*v),
    "eq": lambda c, v: c.cast(pl.String) == v,
    "ne": lambda c, v: c.cast(pl.String) != v,
    "contains": contains_keywords,
}


def _values(column: str, dtype: pl.DataType) -> tuple[pl.Expr, pl.Expr]:
    """Return the values a flag compares, and whether each is missing.

    A temporal column's values are its numbers (`as_number`); a value is
    missing where null, or NaN for a float (polars takes NaN for more than
    any number).
    """
    values = pl.col(column)
    if temporal_kind(dtype) is not None:
        values = as_number(column, dtype)
    missing = values.is_null()
    if dtype.is_float():
        missing = missing | values.is_nan()
    return values, missing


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
        The flag (String): null where the value is missing (`_values`), else
        ``texts[0]`` where the condition holds, ``texts[1]`` elsewhere;
        ±inf compare as numbers. Then whether a row's value is not missing.
    """
    values, missing = _values(task.column, dtype)
    held, other = task.texts
    flag = (
        pl.when(missing)
        .then(pl.lit(None, dtype=pl.String))
        .when(_COMPARE[task.op](values, task.value))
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
