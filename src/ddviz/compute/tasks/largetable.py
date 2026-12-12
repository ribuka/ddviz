"""Task that answers one request of the large table of the selected rows or of every row with `awesome_datatable_large`'s reader, kept in the process for the next read of the same table.

The reader reads a lazy frame over every row of the input
(`ddviz.compute.tableframe`), so its row numbers are the input's. The
rows shown (the selected rows, or the rows that pass the local filter) are
a hidden boolean column, which the server's filter ``equals`` keeps: the
reader makes the cache of their row numbers once, and the later reads read
rows through it. The table of every row without a condition has no hidden
column: its reads are the reader's own. The frame holds the columns the
request reads only; the task moves the request's range of columns of the
table to those of the frame, and the response's back.

The worker of the ``tableread`` pool answers read after read
(`ddviz.server.broker`), so the process keeps the reader of the last read
with its key (`ReaderKey`): what the table shows, the data of its frames
(the files, the version of the columns, the rows' condition), the hidden
column and the frame's columns. A read of the same key reads with it, and
needs neither the frame built again nor its schema and rows read again;
another key makes a new reader, which replaces it. Scrolling down reads the same
columns, so it reuses the reader; scrolling across a table wider than the
columns read at once makes a new one, as before the reader was kept.

The copy of the input (`ddviz.compute.tablecopy`) is made by a task of its
own; once it is made, the frames of the reads read the columns of the
source files from it, and the reader of the next read is made again over
it (the copy is part of the key). While it is made, it waits while a read
runs (`ddviz.compute.tablecopy.reading`). The readers here make no copy of
their own (``copy_mode="never"``).
"""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import polars as pl
from awesome_datatable_large import (
    ColumnStatsRequest,
    ReadRequest,
    ReadResponse,
    View,
    ViewFilters,
)
from awesome_datatable_large.reader import LargeTableReader

from ddviz.compute.progress import Emit
from ddviz.compute.tablecopy import made_copy, reading
from ddviz.compute.tableframe import (
    cache_key,
    parse_dtype,
    selected_frame,
    stand_in,
    table_frame,
    with_selected,
)
from ddviz.shared.manifest import write_manifest
from ddviz.shared.tasks import LargeTableTask

#: What tells the readers of reads apart: what the table shows
#: (`LargeTableTask.table`), the cache folder, the key of the data of its
#: frames (`ddviz.compute.tableframe.cache_key`), the hidden column, the
#: frame's columns and the copy it reads (empty for the source files).
ReaderKey = tuple[str, str, str, str, tuple[str, ...], str]

# The reader of the last read made in this process, with its key.
_kept: tuple[ReaderKey, LargeTableReader] | None = None


def _view_columns(view: View) -> list[str]:
    """Return the columns a view sorts or filters by, each once."""
    sort = [] if view.sort is None else [view.sort.column]
    return list(dict.fromkeys([*sort, *view.filters.columns()]))


def _without(view: View, name: str) -> View:
    """Return a view without the sort and the filters of column `name`."""
    filters = view.filters
    return View(
        sort=None if view.sort is not None and view.sort.column == name else view.sort,
        filters=ViewFilters(
            text={c: v for c, v in filters.text.items() if c != name},
            equals={c: v for c, v in filters.equals.items() if c != name},
            ranges={c: v for c, v in filters.ranges.items() if c != name},
            nulls={c: v for c, v in filters.nulls.items() if c != name},
        ),
    )


def _info(task: LargeTableTask, key: str) -> dict:
    """Return the table's columns, from their types alone (a frame without a row)."""
    schema = {c: parse_dtype(task.dtypes[c]) for c in task.columns}
    reader = LargeTableReader(pl.LazyFrame(schema=schema), cache_dir=task.cache_dir, cache_key=key, copy_mode="never")
    return reader.info().to_json()


def _every_row(task: LargeTableTask) -> pl.LazyFrame:
    """Return a frame of no column of the table over every row of the input, to count its rows."""
    return pl.LazyFrame().select(pl.int_range(sum(task.source.rows)).alias("row"))


def _shown(task: LargeTableTask, data: pl.LazyFrame | None) -> pl.LazyFrame:
    """Return the frame a read reads: `data` and the hidden column's stand-in (`stand_in`), or `data` alone without one."""
    if not task.selected:
        return _every_row(task) if data is None else data
    if data is None:
        return pl.LazyFrame(schema={task.selected: pl.Boolean})
    return data.with_columns(stand_in(task.selected))


def read_reader(task: LargeTableTask, key: str, columns: list[str], copy: str | None = None) -> LargeTableReader:
    """Return the reader of a read of `columns`: the kept one when its key is the read's, else a new one, kept from then on.

    Parameters
    ----------
    task : LargeTableTask
        The read.
    key : str
        The key of the data of its frames (`ddviz.compute.tableframe.cache_key`).
    columns : list of str
        The frame's columns: the request's, then those its view sorts or
        filters by, without the hidden column.
    copy : str or None
        The copy of the input the frame reads the columns of the source
        files from (`ddviz.compute.tablecopy.made_copy`); None for the
        files.

    Returns
    -------
    awesome_datatable_large.reader.LargeTableReader
        The reader of the frame of `columns` with the hidden column's
        stand-in (`stand_in`).
    """
    global _kept
    found: ReaderKey = (task.table, task.cache_dir, key, task.selected, tuple(columns), copy or "")
    if _kept is not None and _kept[0] == found:
        return _kept[1]
    reader = LargeTableReader(
        _shown(task, table_frame(task, columns, copy)), cache_dir=task.cache_dir, cache_key=key, copy_mode="never"
    )
    # One table at a time is read: the reader before is closed and dropped.
    if _kept is not None:
        _kept[1].close()
    _kept = (found, reader)
    return reader


def _read(task: LargeTableTask, key: str) -> dict:
    """Return the cells of the request, through the cache of the view's row numbers (made first when missing), from the copy once it is made."""
    copy = made_copy(task.copy)
    with reading(None if copy else task.copy):
        return _read_from(task, key, copy)


def _read_from(task: LargeTableTask, key: str, copy: str | None) -> dict:
    """Return the answer of `_read`, reading the columns of the source files from `copy` (None for the files)."""
    request = ReadRequest.from_json(task.request)
    view = request.view
    used = [c for c in _view_columns(view) if c != task.selected]
    reader = read_reader(task, key, list(dict.fromkeys([*task.columns, *used])), copy)
    try:
        reader.table_state(view)
    except ValueError as error:
        return {"error": str(error)}
    if view and not reader.cache_path(view).exists():
        columns = table_frame(task, used, copy)
        making = LargeTableReader(
            with_selected(columns, selected_frame(task.spec, task.selected)) if task.selected else columns,
            cache_dir=task.cache_dir,
            cache_key=key,
            copy_mode="never",
        )
        making.read(ReadRequest(seq=request.seq, rows=(0, 0), columns=(0, 0), view=view))
    response = reader.read(replace(request, columns=(0, len(task.columns))))
    if isinstance(response, ReadResponse):
        response = replace(response, total_columns=task.total_columns)
    return {"response": response.to_json()}


def _stats(task: LargeTableTask) -> dict:
    """Return the summary of the request's column over the rows shown (a frame of those alone, with caches of its own)."""
    request = ColumnStatsRequest.from_json(task.request)
    view = _without(request.view, task.selected) if task.selected else request.view
    used = list(dict.fromkeys([*task.columns, *_view_columns(view)]))
    frame = table_frame(task, used)
    if task.selected:
        frame = (
            with_selected(frame, selected_frame(task.spec, task.selected))
            .filter(pl.col(task.selected))
            .drop(task.selected)
        )
    key = cache_key(task, task.spec, selected_only=bool(task.selected))
    reader = LargeTableReader(frame, cache_dir=task.cache_dir, cache_key=key, copy_mode="never")
    try:
        reader.table_state(view)
    except ValueError as error:
        return {"error": str(error)}
    response = reader.column_stats(replace(request, column=0, view=view))
    return {"response": response.to_json()}


def run_large_table(task: LargeTableTask, out: Path, emit: Emit) -> None:
    """Answer a request of the table and write the answer as the manifest.

    Parameters
    ----------
    task : LargeTableTask
        The request, the rows' condition and where the columns are.
    out : pathlib.Path
        Directory to write the result into: the manifest, ``{"kind":
        "large_table", "response": <the reader's answer as JSON>}``, or
        ``{"kind": "large_table", "error": <message>}`` for a view that
        does not fit the columns (a filter the column's kind does not take,
        a bound that cannot be read).
    emit : callable
        Receives progress messages.
    """
    emit({"type": "progress", "stage": task.op})
    if task.op == "info":
        answer = {"response": _info(task, cache_key(task, task.spec))}
    elif task.op == "read":
        answer = _read(task, cache_key(task, task.spec))
    else:
        answer = _stats(task)
    write_manifest(out, {"kind": "large_table", **answer})
