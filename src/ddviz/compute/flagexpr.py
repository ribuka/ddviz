"""The flag columns by expression and the columns transformed: the check of their types and their parts (`ddcommon.shared.flagexpr`, Issue #404, #632).

The values of a flag are built as `ddcommon.compute.flagexpr` builds them:
a float column read takes NaN for null, and the result keeps its type when
it is a number or temporal and is a string otherwise (`kept_type`, Issue
#534). Those of a column transformed are polars' ``with_columns`` of the
expression: NaN kept, of the type the expression gives (`values`, Issue
#632), as the Viewer replaces a column.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl

from ddcommon.compute.flagexpr import first_paragraph, flag_expression, typed
from ddviz.compute.parts import sink_part
from ddviz.compute.progress import Emit
from ddviz.compute.temporal import listed_type
from ddviz.shared.manifest import write_manifest
from ddviz.shared.tasks import CHECK_TYPES, CHECKED, FlagCheckTask, FlagExpressionTask


def values(frame: pl.LazyFrame, expr: pl.Expr, name: str, *, replace: bool) -> pl.LazyFrame:
    """Return the values of an expression over `frame` as the column `name`: as ``with_columns`` gives them for a column transformed, else as a flag by expression keeps them (`typed`)."""
    return frame.select(expr.alias(name)) if replace else typed(frame, expr, name)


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
        (`kept_type`, listed as `ddviz.compute.temporal.listed_type`; for a
        column transformed, the type the expression gives, with
        `ddviz.shared.tasks.CHECK_TYPES` beside it), or ``{"ok": false, "message"}`` with polars' message
        after ``型が合いません（polars）：``.
    emit : callable
        Unused: the check sends no progress.
    """
    schema = {
        column: pl.read_parquet_schema(path)[name] for column, (path, name) in task.schemas.items()
    } | dict.fromkeys(task.texts, pl.String)
    try:
        expr, _ = flag_expression(task.expr)
        found = values(pl.LazyFrame(schema=schema), expr, CHECKED, replace=task.replace).collect()
    except Exception as error:  # noqa: BLE001 - polars' error of any kind is the answer
        message = f"型が合いません（polars）：{first_paragraph(error)}"
        write_manifest(out, {"kind": "flag-check", "ok": False, "message": message})
        return
    if task.replace:
        found.write_parquet(out / CHECK_TYPES)
    write_manifest(out, {"kind": "flag-check", "ok": True, **listed_type(found.schema[CHECKED])})


def run_flag_expression(task: FlagExpressionTask, out: Path, emit: Emit) -> None:
    """Write each part of a flag by expression or of a column transformed from the parts of the same file of the columns it reads, and count its non-null values.

    A part has the type the column keeps (`kept_type`), as the check
    found it; that of a column transformed, the type the expression gives.
    A part is streamed to a temporary name, then renamed, so that it
    appears only once complete. An expression that fails on a value (a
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
    expr, columns = flag_expression(task.expr)
    nonnull: dict[str, int] = {}
    total = len(task.parts)
    for done, part in enumerate(task.parts):
        emit({"type": "progress", "stage": "convert", "column": task.name, "done": done, "total": total})
        frame = pl.concat([pl.scan_parquet(task.sources[c][done]) for c in columns], how="horizontal")
        sink_part(values(frame, expr, task.name, replace=task.replace), part)
        nonnull[part] = pl.scan_parquet(part).select(pl.col(task.name).is_not_null().sum()).collect().item()
    write_manifest(out, {"kind": "flag-expression", "nonnull": nonnull})
