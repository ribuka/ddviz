"""Write the rows of a plot's file to save a batch of its columns after another (`write_in_batches`), for a file of many columns of large values (`batch_plan`).

Reading the file a chunk of rows after another (`ddviz.compute.savefile`,
`ddviz.compute.keyorder`) reads every column for each chunk: on 500k rows
of 5,000 columns, in the order of X the whole input was held for each
segment (past 14GiB), and the rows of a join spread over its table were
read from most of the table for each chunk (961 seconds in row order).
Instead, every row of a batch of columns of `BATCH_BYTES` at most is read
at once, put in the order of the file (`key_order`, or row order) and
written to a temporary file in ``batches``; then each chunk of the file is
the same rows of every batch side by side (`ddviz.compute.savefile.write_cut_tables`).
A join's table is read once a batch. Files of few columns, or of a column
too long for a batch, are written as before: reading every row of a batch
took longer than reading a chunk of the rows (8.3 seconds against 2.9 on
25M rows of 7 columns in the order of X).
"""

from __future__ import annotations

import shutil
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import Path

import numpy as np
import polars as pl

from ddviz.compute.aggregate import INDEX
from ddviz.compute.joinread import ReadRight, joined_values
from ddviz.compute.keyorder import SAMPLE_ROWS, Names, order_key, scan_conditions
from ddviz.compute.progress import ExportProgress
from ddviz.compute.rowscan import scan_source
from ddviz.compute.rowsread import ColumnReader
from ddviz.compute.savefile import (
    CHUNK_BYTES,
    VALUE_BYTES,
    chunk_budget,
    cut_rows,
    index_name,
    value_bytes,
    write_cut_tables,
)
from ddviz.compute.scan import scan_columns
from ddviz.shared.joined import MAP_COLUMN
from ddviz.shared.tasks import JoinedFiles, PlotDataTask

# Bytes of the values of a batch of columns at most (`batch_plan`): the
# values read and their copy in the file's order are held at once, so half
# a chunk of a CSV, as a chunk of a Parquet file.
BATCH_BYTES = CHUNK_BYTES // 2
# Bytes of the values of a file at least for it to be written a batch after
# another (`batch_plan`).
BATCH_MIN_BYTES = CHUNK_BYTES * 4
# The folder of the batches in the task's directory.
BATCHES = "batches"


@dataclass(frozen=True)
class BatchPlan:
    """The bytes of each column of a file written a batch of its columns after another.

    Parameters
    ----------
    bytes : dict of str to float
        The bytes of a row of each column: `VALUE_BYTES`, and the mean of
        its values of variable size besides.
    rows : dict of str to int
        The rows each column is read from: those of the joined table for a
        column of it, those of the input for another (`_joined` included).
    """

    bytes: dict[str, float]
    rows: dict[str, int]

    def size(self, column: str) -> float:
        """Return the bytes of every row a column is read from."""
        return self.rows[column] * self.bytes[column]


def _joined(task: PlotDataTask) -> list[str]:
    """Return the columns of the file a join added, not converted: read through its map."""
    added = task.source.joined.columns if task.source.joined is not None else {}
    return [c for c in task.columns if c not in task.parts and c in added]


def _row_counts(task: PlotDataTask) -> dict[str, int]:
    """Return the rows each column of the file is read from (`BatchPlan.rows`).

    `_joined` (a column of no column of the joined table) is made from the
    map, a row of the input each: its rows are those of the input.
    """
    rows = sum(task.source.rows)
    joined = task.source.joined
    right = [c for c in _joined(task) if joined.columns[c] is not None]
    count = sum(joined.source.rows) if right else 0
    return {c: count if c in right else rows for c in task.columns}


def _means(task: PlotDataTask, rows: int) -> dict[str, float]:
    """Return the mean bytes of the values of variable size of each column with such values, counted on rows of the input taken evenly, `SAMPLE_ROWS` at most."""
    every = max(1, -(-rows // SAMPLE_ROWS))
    index = pl.int_range(0, rows, every, dtype=pl.get_index_type(), eager=True)
    # A column of the column cache at a time (`_scans`).
    readers = [ColumnReader(task.source, task.parts, [c]) for c in task.columns if c in task.parts]
    readers.append(ColumnReader(task.source, {}, [c for c in task.columns if c not in task.parts]))
    found = [f for r in readers for f in r.read(index, measure=True)]
    return {
        c: float(frame[c].fill_null(0).mean() or 0)
        for frame in found
        for c in frame.columns
    }


def batch_plan(task: PlotDataTask) -> BatchPlan | None:
    """Return the bytes of each column of a plot's file when it is written a batch of its columns after another (`write_in_batches`); None to write it a chunk of rows after another.

    A file is written a batch after another when every column's rows are
    within `BATCH_BYTES` and the values of its rows, the input's rows of
    every column, are `BATCH_MIN_BYTES` at least.

    Parameters
    ----------
    task : PlotDataTask
        The columns and where to read them from.

    Returns
    -------
    BatchPlan or None
        The bytes of each column, or None.
    """
    rows = _row_counts(task)
    if not rows or max(rows.values()) * VALUE_BYTES > BATCH_BYTES:
        return None
    means = _means(task, sum(task.source.rows))
    plan = BatchPlan({c: VALUE_BYTES + means.get(c, 0.0) for c in task.columns}, rows)
    values = sum(task.source.rows) * sum(plan.bytes.values())
    if max(plan.size(c) for c in task.columns) > BATCH_BYTES or values < BATCH_MIN_BYTES:
        return None
    return plan


def key_order(task: PlotDataTask, conditions: list[pl.Expr], read: list[str]) -> pl.Series:
    """Return the row indices of the rows of a plot's file in the order of its first X column, as `ddviz.compute.keyorder` writes them.

    The rows are sorted by the key (`ddviz.compute.keyorder.order_key`),
    rows of the same key by row index; rows without a value of the key
    come last, in row order.

    Parameters
    ----------
    task : PlotDataTask
        The spec, whose first X column is not the empty band.
    conditions : list of polars.Expr
        The conditions of the rows of the file, on the columns `read` of
        the column cache (temporal ones as numbers) and the row index.
    read : list of str
        The columns the conditions read.

    Returns
    -------
    polars.Series
        The row indices (`INDEX`).
    """
    at = Names.apart_from([task.spec.x[0], *read])
    frame = scan_conditions(task, read, at)
    rows = frame.filter(*conditions) if conditions else frame
    key = order_key(task, rows, at)
    # Read in row order, sorted stably: rows of a key, and those of none,
    # keep their row order.
    by = [key.missing, pl.when(~key.missing).then(key.value)]
    return rows.select(pl.col(INDEX).sort_by(by, maintain_order=True)).collect().to_series()


def _batches(plan: BatchPlan, columns: list[str]) -> list[list[str]]:
    """Return the columns in runs, in order, whose bytes are within `BATCH_BYTES`, at least one column each."""
    batches: list[list[str]] = []
    held = 0.0
    for c in columns:
        size = plan.size(c)
        if batches and held + size <= BATCH_BYTES:
            batches[-1].append(c)
            held += size
        else:
            batches.append([c])
            held = size
    return batches


def _map(task: PlotDataTask, order: pl.Series) -> pl.Series:
    """Return the row of the joined table of each row of `order`, null for none (`MAP_COLUMN`, UInt64): the map of a join by keys read whole, the same row for a join by rows."""
    maps = task.source.joined.maps
    if not maps:
        return order.cast(pl.UInt64).alias(MAP_COLUMN)
    every = scan_columns({MAP_COLUMN: maps}, numbers=False).collect().to_series()
    return every.cast(pl.UInt64).gather(order).alias(MAP_COLUMN)


@dataclass(frozen=True)
class _Batches:
    """The batches of the columns of the file (`_batches`): those of the column cache, of the source files, then of the join."""

    cached: list[list[str]]
    others: list[list[str]]
    joined: list[list[str]]

    @classmethod
    def of(cls, task: PlotDataTask, plan: BatchPlan) -> _Batches:
        """Return the batches of the columns of `task`."""
        joined = _joined(task)
        cached = [c for c in task.columns if c in task.parts]
        others = [c for c in task.columns if c not in task.parts and c not in joined]
        return cls(_batches(plan, cached), _batches(plan, others), _batches(plan, joined))

    def __len__(self) -> int:
        return len(self.cached) + len(self.others) + len(self.joined)


def _readers(
    task: PlotDataTask, batches: _Batches, order: pl.Series
) -> Iterator[Callable[[], pl.DataFrame]]:
    """Yield what reads each batch of the columns of the file, every row in the order of `order`."""
    for batch in batches.cached:
        yield lambda batch=batch: _gathered(_scans(task.parts, batch), order)
    for batch in batches.others:
        yield lambda batch=batch: _gathered([scan_source(task.source, batch)], order)
    if not batches.joined:
        return
    found = pl.DataFrame([order.alias(INDEX), _map(task, order)])
    read_right = _right_reader(task.source.joined)
    for batch in batches.joined:
        yield lambda batch=batch: joined_values(
            task.source.joined, batch, found, read_right
        ).drop(INDEX)


def _scans(parts: dict[str, list[str]], columns: list[str]) -> list[pl.LazyFrame]:
    """Return a scan of the parts of each column of the column cache, read alone (`_gathered`).

    Scans read together (side by side in one query, or with
    `polars.collect_all`) left every later read in the process holding more
    memory: the commit grew by about 70MB a batch of 256MiB after the 7
    columns of the column cache were read together, to 4.8GB over 77
    batches, against 1.8GB without (polars 2.1.0, Windows).
    """
    return [scan_columns({c: parts[c]}, numbers=False) for c in columns]


def _gathered(frames: list[pl.LazyFrame], rows: pl.Series) -> pl.DataFrame:
    """Return the rows `rows` of every row of each frame, read one after another, side by side in their order (`_scans`)."""
    taken = [frame.collect().select(pl.all().gather(rows)) for frame in frames]
    return pl.concat(taken, how="horizontal")


def _right_reader(joined: JoinedFiles) -> ReadRight:
    """Return what reads rows of the joined table (`ddviz.compute.joinread.ReadRight`) from every row of its columns, read at once.

    Its column cache and its files are read as `ddviz.compute.rowsread`
    reads them, but whole: the rows of a batch spread over the table, and
    picking them in each file (an `is_in` of every row) took about twice
    the time.
    """

    def read_right(held: list[str], rows: pl.Series) -> pl.DataFrame:
        """Return the joined table's rows `rows` of the columns `held`, the row index first."""
        frames = _scans(joined.parts, [c for c in held if c in joined.parts])
        others = [c for c in held if c not in joined.parts]
        if others:
            frames.append(scan_source(joined.source, others))
        found = _gathered(frames, rows)
        return pl.concat([rows.alias(INDEX).to_frame(), found], how="horizontal")

    return read_right


def _value_bytes(table: pl.DataFrame) -> np.ndarray | None:
    """Return the bytes of the values of variable size of each row of `table` (`value_bytes`), or None without such values."""
    sizes = [
        size for c, d in table.schema.items() if (size := value_bytes(pl.col(c), d)) is not None
    ]
    if not sizes:
        return None
    return table.select(pl.sum_horizontal(sizes).cast(pl.Int64)).to_series().to_numpy()


def _refusal(task: PlotDataTask, plan: BatchPlan, rows: int, out: Path) -> str | None:
    """Return why the batches of `rows` rows do not fit in the free space of the drive of `out`, or None when they do.

    The space is that of their values in memory, `BatchPlan.bytes` for
    each row: more than the batches take, compressed.
    """
    need = rows * sum(plan.bytes[c] for c in task.columns)
    free = shutil.disk_usage(out).free
    if need <= free:
        return None
    return f"Not enough free disk space (the temporary files need {need / 1e9:.1f} GB, {free / 1e9:.1f} GB free)"


def write_in_batches(
    task: PlotDataTask,
    plan: BatchPlan,
    order: pl.Series,
    out: Path,
    path: Path,
    progress: ExportProgress,
) -> str | None:
    """Write the rows of a plot's file a batch of its columns after another, or refuse it when the batches do not fit in the free space.

    Each batch's rows, in the order of the file, go to a temporary file in
    ``batches`` in `out`, removed at the end, even when an error stops it;
    then each chunk of the file (`ddviz.compute.savefile.cut_rows`) is the
    row index and the same rows of every batch side by side. The file holds
    the rows and values `ddviz.compute.savefile.write_rows` would.

    Parameters
    ----------
    task : PlotDataTask
        The columns, where to read them from and the format.
    plan : BatchPlan
        The bytes of each column (`batch_plan`).
    order : polars.Series
        The row indices of the rows of the file, in order.
    out : pathlib.Path
        The task's directory.
    path : pathlib.Path
        The file to write.
    progress : ExportProgress
        Told of the batches written (``batches``), then of the rows
        written (``write``).

    Returns
    -------
    str or None
        Why the file was not written (too little free space for the
        batches), or None once it is.
    """
    refusal = _refusal(task, plan, len(order), out)
    if refusal is not None:
        return refusal
    progress.counted(len(order))
    folder = out / BATCHES
    folder.mkdir()
    try:
        files, sizes = _write_batches(task, plan, order, folder, progress)
        budget, max_rows = chunk_budget(task.file_format)
        chunks = cut_rows(sizes, budget, max_rows)
        tables = _tables(task, order, files, chunks)
        write_cut_tables(tables, chunks, sizes, path, task.file_format, progress.write)
    finally:
        shutil.rmtree(folder, ignore_errors=True)
    return None


def _write_batches(
    task: PlotDataTask, plan: BatchPlan, order: pl.Series, folder: Path, progress: ExportProgress
) -> tuple[list[Path], np.ndarray]:
    """Write every batch's rows in the order of `order` into `folder`, reporting the batches written; return the files and the bytes of each row of the file, counted as `ddviz.compute.savefile.write_rows` counts them.

    A batch's row groups hold as many rows as the budget of a chunk of the
    file holds of a row of the mean bytes, so that a chunk reads little
    more than its rows.
    """
    budget, max_rows = chunk_budget(task.file_format)
    fixed = VALUE_BYTES * (len(task.columns) + 1)
    mean = fixed + sum(plan.bytes[c] - VALUE_BYTES for c in task.columns)
    group = max(1, min(max_rows, int(budget // mean)))
    sizes = np.full(len(order), fixed, dtype=np.int64)
    files = []
    batches = _Batches.of(task, plan)
    progress.batches(0, len(batches))
    for i, read in enumerate(_readers(task, batches, order)):
        table = read()
        variable = _value_bytes(table)
        if variable is not None:
            sizes += variable
        files.append(folder / f"batch_{i}.parquet")
        table.write_parquet(files[-1], row_group_size=group)
        del table, variable
        progress.batches(i + 1, len(batches))
    return files, sizes


def _tables(
    task: PlotDataTask, order: pl.Series, files: list[Path], chunks: list[int]
) -> Iterator[pl.DataFrame]:
    """Yield the table of each chunk of the file: the row index, then the columns, from the same rows of every batch."""
    name = index_name(task.columns)
    # Scans made once, each read alone (`_scans`): a scan made again for
    # each chunk took about 25% longer.
    scans = [pl.scan_parquet(f) for f in files]
    start = 0
    for rows in chunks:
        parts = [order.slice(start, rows).alias(name).to_frame()]
        parts += [s.slice(start, rows).collect() for s in scans]
        # Columns picked by name keep their chunks.
        table = pl.concat(parts, how="horizontal")[[name, *task.columns]]
        del parts
        yield table
        del table
        start += rows
