"""The table with its transforms' columns, the tasks of a column by expression or a replacement, and the save of the table.

The table with transforms is the dataset's files with each transform's
columns beside them, in the order made, and each replaced column's values
swapped in place (`table_frame`): a transform's file, or the joined table's
files of a join by rows, has the rows of the table in the same order. A
column by expression reads its columns from that table, so that it may read
the columns a readable transform added. Its values are those of ddviz's
flags by expression (`ddcommon.compute.flagexpr`): a float column read
takes NaN for null, and the result keeps its type when it is a number or
temporal and is a string otherwise. A replacement of a column (Issue #578)
reads that table too, and its values are those of polars' ``with_columns``
of the expression: NaN kept, the type the expression gives. A save writes
that table, every row and column in its order, to a Parquet file (Issue
#561).
"""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path

import polars as pl

from ddcommon.compute.flagexpr import first_paragraph, flag_expression, typed
from ddviewer.shared.tasks import ExpressionCheckTask, ExpressionWriteTask, SaveTask
from ddviewer.shared.transforms import Transform, partial_file


def table_frame(files: Sequence[str], transforms: Sequence[Transform]) -> pl.LazyFrame:
    """Return the table: the dataset's files read as one, with each transform's columns on their right and each replaced column's values swapped in.

    Parameters
    ----------
    files : sequence of str
        Absolute paths of the dataset's Parquet files, in their order.
    transforms : sequence of Transform
        The transforms, in the order made.

    Returns
    -------
    polars.LazyFrame
        The files' columns, then each added column's, in the order made; a
        column replaced keeps its name and place and holds the values of
        its last replacement (``with_columns``). A slice and a choice of
        columns reach each file's scan.
    """
    # The last replacement of a column holds its values: those before it
    # were read by it, and are read by no column of the table.
    last = {t.definition["column"]: t for t in transforms if t.kind == "replace"}
    added = [_columns(t) for t in transforms if t.kind != "replace"]
    scans = [pl.scan_parquet(list(files)), *added, *(_replaced(t) for t in last.values())]
    frame = pl.concat(scans, how="horizontal") if len(scans) > 1 else scans[0]
    if not last:
        return frame
    held = {column: _held(t) for column, t in last.items()}
    return frame.with_columns(pl.col(h).alias(column) for column, h in held.items()).drop(held.values())


def _held(transform: Transform) -> str:
    """Return the name a replacement's values are read under before they replace its column: no column's name begins with NUL."""
    return f"\0replace {transform.id}"


def _replaced(transform: Transform) -> pl.LazyFrame:
    """Return a replacement's values, from its file, under the name `_held` gives."""
    return pl.scan_parquet(transform.file).select(pl.col(transform.definition["column"]).alias(_held(transform)))


def _columns(transform: Transform) -> pl.LazyFrame:
    """Return a transform's columns: its file, or the columns of the joined table's files renamed."""
    if transform.file is not None:
        return pl.scan_parquet(transform.file)
    joined = transform.joined
    return pl.scan_parquet(list(joined.files)).select(pl.col(held).alias(name) for name, held in joined.names.items())


def check_expression_types(data: dict) -> dict:
    """Answer the check of the types of a column by expression or a replacement, run on a frame of the types of the columns it reads without a row.

    polars resolves the type of ``str.split`` of a column that is no string
    without an error, and tells it only when run (ddviz's Issue #444).

    Parameters
    ----------
    data : dict
        The task as JSON (`ExpressionCheckTask.to_dict`).

    Returns
    -------
    dict
        ``{"response": {}}``, or ``{"error": "Types do not match (polars):
        <the first paragraph of polars' message>"}``, also when the
        expression cannot be built (a call with arguments polars does not
        take).
    """
    task = ExpressionCheckTask.from_dict(data)
    schema = table_frame(task.files, task.transforms).collect_schema()
    try:
        # Building the expression may fail too: a call the allow list lets
        # through with arguments polars does not take.
        values, columns = flag_expression(task.expr)
        empty = pl.LazyFrame(schema={c: schema[c] for c in columns})
        _values(empty, values, "check", replace=task.replace).collect()
    except Exception as error:  # noqa: BLE001 - polars' error of any kind is the answer
        return {"error": f"Types do not match (polars): {first_paragraph(error)}"}
    return {"response": {}}


def write_expression_column(data: dict) -> dict:
    """Answer the writing of a column by expression or a replacement: its values over every row, in the table's order.

    The values are streamed to the file's partial name, then renamed, so
    that the file appears only once complete. An expression that fails on a
    value (a cast of a text that is no number) leaves no file.

    Parameters
    ----------
    data : dict
        The task as JSON (`ExpressionWriteTask.to_dict`).

    Returns
    -------
    dict
        ``{"response": {}}``, or ``{"error": "Could not make the column:
        <the first paragraph of polars' message>"}``.
    """
    task = ExpressionWriteTask.from_dict(data)
    partial = partial_file(task.path)
    partial.parent.mkdir(parents=True, exist_ok=True)
    try:
        values, columns = flag_expression(task.expr)
        frame = table_frame(task.files, task.transforms).select(columns)
        _values(frame, values, task.name, replace=task.replace).sink_parquet(partial)
    except Exception as error:  # noqa: BLE001 - polars' error of any kind is the answer
        partial.unlink(missing_ok=True)
        return {"error": f"Could not make the column: {first_paragraph(error)}"}
    partial.replace(Path(task.path))
    return {"response": {}}


def _values(frame: pl.LazyFrame, values: pl.Expr, name: str, *, replace: bool) -> pl.LazyFrame:
    """Return the values of an expression over `frame` as the column `name`: as ``with_columns`` gives them for a replacement, else as a column by expression keeps them (`typed`)."""
    return frame.select(values.alias(name)) if replace else typed(frame, values, name)


def save_table(data: dict) -> dict:
    """Answer a save: stream the table, every row and column in its order, to the task's file.

    The file is written with polars' defaults (zstd, its row groups) under
    the temporary name the UI server gave, which the server renames to the
    file chosen. A save that fails leaves no file.

    Parameters
    ----------
    data : dict
        The task as JSON (`SaveTask.to_dict`).

    Returns
    -------
    dict
        ``{"response": {"rows", "columns"}}``, read from the file written,
        or ``{"error": "Could not save: <the first paragraph of the
        message>"}``.
    """
    task = SaveTask.from_dict(data)
    path = Path(task.path)
    try:
        table_frame(task.files, task.transforms).sink_parquet(path)
        written = pl.scan_parquet(path)
        rows = written.select(pl.len()).collect().item()
        columns = written.collect_schema().len()
    except Exception as error:  # noqa: BLE001 - the error of any kind is the answer
        path.unlink(missing_ok=True)
        return {"error": f"Could not save: {first_paragraph(error)}"}
    return {"response": {"rows": int(rows), "columns": columns}}
