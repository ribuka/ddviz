"""Task that writes the rows of a drawn plot as a file to save.

The rows are those the plot draws (`drawn_rows`), every row the local
filter keeps, or the rows a box selects, as the selection table lists them
(`ddviz.compute.selection.selection_filter`); the columns are those the
task lists, with the row index first. The rows are in the order of the
first X column (`ddviz.compute.keyorder`). With the empty band as X, they
are in row order: found from the column cache, their indices streamed to a
file (`sink_parquet`, the streaming engine the selection table collects
its pages with), then read a chunk after another
(`ddviz.compute.rowsread`) and written as `ddviz.compute.savefile` writes
a file to save. A file of many columns of large values is written a batch
of its columns after another instead (`ddviz.compute.batchwrite`), in the
same order.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import polars as pl

from ddviz.compute.aggregate import INDEX
from ddviz.compute.axisposition import on_axis
from ddviz.compute.batchwrite import batch_plan, key_order, write_in_batches
from ddviz.compute.keyorder import write_in_key_order
from ddviz.compute.missing import drawn_conditions
from ddviz.compute.progress import Emit
from ddviz.compute.rowfilter import filter_columns, filter_conditions
from ddviz.compute.rowsread import ColumnReader
from ddviz.compute.savefile import VALUE_BYTES, index_name, write_rows
from ddviz.compute.scan import scan_columns
from ddviz.compute.selection import selection_columns, selection_filter
from ddviz.shared.manifest import write_manifest
from ddviz.shared.scatter import ONE_BAND, PSEUDO_COLUMNS, ScatterSpec
from ddviz.shared.tasks import PlotDataTask


def _on_axis(spec: ScatterSpec, column: str, log: list[str]) -> pl.Expr:
    """Return whether a row has a place along an axis of a column, as the aggregation draws it."""
    # The pseudo columns place every row: the one band, and the counts' axis
    # of the histograms of X alone.
    if column in PSEUDO_COLUMNS:
        return pl.lit(True)
    if column in spec.categorical:
        return pl.col(column).is_not_null()
    return on_axis(pl.col(column).cast(pl.Float64), column in log)


def drawn_rows(spec: ScatterSpec) -> list[pl.Expr]:
    """Return the conditions of the rows a plot draws.

    A row is drawn when the local filter keeps it, its color, symbol, row
    and col are drawn (`ddviz.compute.missing.drawn_conditions`), and some
    panel places it: its x and y have a place on that panel's axes (finite,
    positive on a log axis, not null on a categorical axis). A row placed on
    several panels is one row.

    Parameters
    ----------
    spec : ScatterSpec
        The spec of the drawn result.

    Returns
    -------
    list of polars.Expr
        Conditions to filter on.
    """
    placed = [
        _on_axis(spec, x, spec.log_x) & _on_axis(spec, y, spec.log_y)
        for x in spec.x
        for y in spec.y
    ]
    return [
        *drawn_conditions(spec),
        *filter_conditions(spec.filters),
        pl.any_horizontal(placed),
    ]


def _row_conditions(task: PlotDataTask) -> tuple[list[pl.Expr], list[str]]:
    """Return the conditions of the rows of the file, on the columns of the column cache, and the columns they read."""
    spec = task.spec
    if task.rows == "selected":
        # As the selection table reads its pages (`run_table`).
        return selection_filter(spec, INDEX), selection_columns(spec)
    if task.rows == "drawn":
        roles = [spec.color, spec.symbol, spec.row, spec.col]
        read = [
            c
            for c in dict.fromkeys([*spec.x, *spec.y, *roles, *filter_columns(spec.filters)])
            if c is not None and c not in PSEUDO_COLUMNS
        ]
        return drawn_rows(spec), read
    return filter_conditions(spec.filters), filter_columns(spec.filters)


def _indices(
    task: PlotDataTask, conditions: list[pl.Expr], read: list[str], out: Path
) -> pl.LazyFrame:
    """Return the row indices (`INDEX`) of the rows of the file, in order: streamed to ``rows.parquet`` in `out` when only some rows are."""
    spec = task.spec
    if conditions:
        rows = out / "rows.parquet"
        scan_columns({c: spec.files[c] for c in read}, INDEX).filter(
            *conditions
        ).select(INDEX).sink_parquet(rows)
        return pl.scan_parquet(rows)
    # Every row: counted from the footers of any column of the plot.
    column = next(c for c in spec.files if c not in PSEUDO_COLUMNS)
    n = scan_columns({column: spec.files[column]}).select(pl.len()).collect()
    return pl.LazyFrame().select(
        pl.int_range(n.item(), dtype=pl.get_index_type()).alias(INDEX)
    )


def _write_in_row_order(
    task: PlotDataTask,
    conditions: list[pl.Expr],
    read: list[str],
    out: Path,
    path: Path,
    counted: Callable[[int], None],
    received: Callable[[int], None],
) -> None:
    """Write the rows of the file in row order (`ddviz.compute.savefile.write_rows`), read by their row indices a chunk after another (`ColumnReader`)."""
    indices = _indices(task, conditions, read, out)
    total = indices.select(pl.len()).collect().item()
    counted(total)
    reader = ColumnReader(task.source, task.parts, task.columns)
    name = index_name(task.columns)

    def read_chunk(chunk: pl.DataFrame, measure: bool) -> pl.DataFrame:
        """Return the values of the rows of `chunk`, the row index first, or with `measure` the bytes of their values of variable size."""
        frames = reader.read(chunk[INDEX], measure=measure)
        if measure:
            return pl.concat(frames, how="horizontal")
        # Columns picked by name keep their chunks; a `select` of
        # expressions would copy the chunk's values into one chunk a
        # column, as its columns are chunked apart.
        return pl.concat([chunk, *frames], how="horizontal").rename({INDEX: name})[
            [name, *task.columns]
        ]

    # Every value counts VALUE_BYTES, the row index too; texts, binaries and
    # nested values count their bytes besides.
    fixed = VALUE_BYTES * (len(task.columns) + 1)
    write_rows(indices, total, fixed, read_chunk, path, task.file_format, received)
    (out / "rows.parquet").unlink(missing_ok=True)


def _order(task: PlotDataTask, conditions: list[pl.Expr], read: list[str], out: Path) -> pl.Series:
    """Return the row indices of the rows of the file, in order, held in memory: in the order of the first X column, or in row order with the empty band as X."""
    if task.spec.x[0] != ONE_BAND:
        return key_order(task, conditions, read)
    order = _indices(task, conditions, read, out).collect().to_series()
    (out / "rows.parquet").unlink(missing_ok=True)
    return order


def _write(
    task: PlotDataTask,
    out: Path,
    path: Path,
    counted: Callable[[int], None],
    received: Callable[[int], None],
) -> str | None:
    """Write the rows of the file: a batch of its columns after another for many columns of large values (`ddviz.compute.batchwrite`), else a chunk of its rows after another; return why it was refused, or None once written."""
    conditions, read = _row_conditions(task)
    plan = batch_plan(task)
    if plan is not None:
        order = _order(task, conditions, read, out)
        return write_in_batches(task, plan, order, out, path, counted, received)
    if task.spec.x[0] == ONE_BAND:
        _write_in_row_order(task, conditions, read, out, path, counted, received)
    else:
        write_in_key_order(task, conditions, read, path, counted, received)
    return None


def run_plot_data(task: PlotDataTask, out: Path, emit: Emit) -> None:
    """Write the rows of a plot, or of a selection, as a file, in the order of the first X column (`ddviz.compute.keyorder`), or in row order with the empty band as X.

    The rows are those of the task's ``spec``, the spec the server had when
    asked (the overview's with the page's local filter, or the selection
    layer's): no result's directory is read, so a result or a layer
    replaced meanwhile changes nothing.

    Progress messages carry the stage ``"export"`` and the task's
    ``export``; once the rows are counted, also ``done`` and ``total``,
    the rows written (for a Parquet file, those the sink received) and to
    write. A file written a batch of its columns after another whose
    temporary files would not fit in the free space is not written: the
    manifest says why (``refused``) instead of naming a file.

    Parameters
    ----------
    task : PlotDataTask
        The spec and the rows to write, the columns, and where to
        read them from.
    out : pathlib.Path
        Directory to write the file into; the manifest names it.
    emit : callable
        Receives progress messages.
    """
    progress = {"type": "progress", "stage": "export", "export": task.export}
    emit(progress)
    total = 0

    def counted(rows: int) -> None:
        """Report the rows of the file, none written yet."""
        nonlocal total
        total = rows
        emit({**progress, "done": 0, "total": total})

    def received(done: int) -> None:
        """Report the rows written so far."""
        emit({**progress, "done": done, "total": total})

    file = f"data.{task.file_format}"
    refusal = _write(task, out, out / file, counted, received)
    if refusal is None:
        write_manifest(out, {"kind": "plot_data", "file": file})
    else:
        write_manifest(out, {"kind": "plot_data", "refused": refusal})
