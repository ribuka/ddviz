"""The flag columns by expression: the check of their types and their parts (`ddcommon.shared.flagexpr`, Issue #404).

Their values are built as `ddcommon.compute.flagexpr` builds them: a float
column read takes NaN for null, and the result keeps its type when it is a
number or temporal and is a string otherwise (`kept_type`, Issue #534).
"""

from __future__ import annotations

from pathlib import Path

import polars as pl

from ddcommon.compute.flagexpr import first_paragraph, flag_expression, typed
from ddviz.compute.parts import sink_part
from ddviz.compute.progress import Emit
from ddviz.compute.temporal import listed_type
from ddviz.shared.manifest import write_manifest
from ddviz.shared.tasks import FlagCheckTask, FlagExpressionTask


def run_flag_check(task: FlagCheckTask, out: Path, emit: Emit) -> None:  # noqa: ARG001 - a runner's signature
    """Check the types of a flag by expression against the types of the columns it reads, reading no row.

    The expression is run on a frame of those types without a row: polars
    resolves the type of ``str.split`` of a column that is no string
    without an error, and tells it only when run (Issue #444).

    Parameters
    ----------
    task : FlagCheckTask
        The expression and where the type of each column it reads is.
    out : pathlib.Path
        Directory to write the result into: the manifest, ``{"ok": true,
        "dtype", "numeric", "temporal"}`` with the type of the column made
        (`kept_type`, listed as `ddviz.compute.temporal.listed_type`), or
        ``{"ok": false, "message"}`` with polars' message after
        ``型が合いません（polars）：``.
    emit : callable
        Unused: the check sends no progress.
    """
    schema = {
        column: pl.read_parquet_schema(path)[name] for column, (path, name) in task.schemas.items()
    } | dict.fromkeys(task.texts, pl.String)
    try:
        values, _ = flag_expression(task.expr)
        found = typed(pl.LazyFrame(schema=schema), values, "flag").collect()
    except Exception as error:  # noqa: BLE001 - polars' error of any kind is the answer
        message = f"型が合いません（polars）：{first_paragraph(error)}"
        write_manifest(out, {"kind": "flag-check", "ok": False, "message": message})
        return
    write_manifest(out, {"kind": "flag-check", "ok": True, **listed_type(found.schema["flag"])})


def run_flag_expression(task: FlagExpressionTask, out: Path, emit: Emit) -> None:
    """Write each part of a flag by expression from the parts of the same file of the columns it reads, and count its non-null values.

    A part has the type the column keeps (`kept_type`), as the check
    found it. A part is streamed to a temporary name, then renamed, so that
    it appears only once complete. An expression that fails on a value (a
    cast of a text that is no number) fails the task.

    Parameters
    ----------
    task : FlagExpressionTask
        The expression, the parts of the columns it reads and the parts to write.
    out : pathlib.Path
        Directory to write the result into: the manifest, with ``nonnull``,
        the non-null values of each part written.
    emit : callable
        Receives a ``progress`` message before each part, with ``done`` and
        ``total`` counts.
    """
    values, columns = flag_expression(task.expr)
    nonnull: dict[str, int] = {}
    total = len(task.parts)
    for done, part in enumerate(task.parts):
        emit({"type": "progress", "stage": "convert", "column": task.name, "done": done, "total": total})
        frame = pl.concat([pl.scan_parquet(task.sources[c][done]) for c in columns], how="horizontal")
        sink_part(typed(frame, values, task.name), part)
        nonnull[part] = pl.scan_parquet(part).select(pl.col(task.name).is_not_null().sum()).collect().item()
    write_manifest(out, {"kind": "flag-expression", "nonnull": nonnull})
