"""Answering one task of the table with `awesome_datatable_large`'s reader, kept in the process for the next task of the same table.

Making a reader reads the schema and counts the rows (from the files'
metadata: on a table of 100,000 columns, about 0.4 seconds). The child of
the ``table`` pool answers task after task (`ddviewer.server.broker`), so
the process keeps the last reader with its key: the files, the cache folder
and the transforms' key. A task of the same key reads with it; another key
makes a new reader, which replaces it. The reader finds the caches of sorts
and filters that earlier tasks made in the process's cache folder (it names
them by the files and the view). The reader makes no copy of the table for
sorted reads (`ddcommon.compute.largetable.reader_without_copy`). Without transforms the reader gets the
list of files, as before them; with transforms, the table with their
columns (`ddviewer.compute.transforms.table_frame`) and its key
(`ddviewer.shared.transforms.cache_key`), which changes as a transform is
added or removed. The dataset's files are taken not to change while the
Viewer runs.
"""

from __future__ import annotations

from awesome_datatable_large import ColumnStatsRequest, ReadRequest
from awesome_datatable_large.reader import LargeTableReader

from ddcommon.compute.largetable import reader_without_copy
from ddviewer.compute.transforms import table_frame
from ddviewer.shared.tasks import TableTask
from ddviewer.shared.transforms import cache_key

#: What tells the tables of tasks apart: the files, the cache folder and the
#: transforms' key (None without transforms).
ReaderKey = tuple[tuple[str, ...], str, str | None]

# The last reader made in this process, with its key.
_kept: tuple[ReaderKey, LargeTableReader] | None = None


def reader_key(task: TableTask) -> ReaderKey:
    """Return the key of the table of a task, which the kept reader must have to answer it.

    Parameters
    ----------
    task : TableTask
        The task.

    Returns
    -------
    tuple
        The files, the cache folder, and the transforms' key
        (`ddviewer.shared.transforms.cache_key`; None without transforms).
    """
    key = cache_key(task.files, task.transforms) if task.transforms else None
    return task.files, task.cache_dir, key


def table_reader(task: TableTask) -> LargeTableReader:
    """Return the reader of the table of a task: the kept one when its key is the task's, else a new one, kept from then on.

    Parameters
    ----------
    task : TableTask
        The task.

    Returns
    -------
    awesome_datatable_large.reader.LargeTableReader
        The reader of the task's files, with its transforms' columns when it
        has any, whose caches are in the task's ``cache_dir``.
    """
    global _kept
    key = reader_key(task)
    if _kept is not None and _kept[0] == key:
        return _kept[1]
    reader = _new_reader(task, key[2])
    # The reader before is closed and dropped: one table at a time is read.
    # Its copy of the table was stopped when it was made
    # (`reader_without_copy`); closing it here keeps that so should the
    # readers ever make their copies (#587).
    if _kept is not None:
        _kept[1].close()
    _kept = (key, reader)
    return reader


def _new_reader(task: TableTask, transforms_key: str | None) -> LargeTableReader:
    """Make the reader of a task's files, with its transforms' columns when it has any."""
    if transforms_key is None:
        return reader_without_copy(list(task.files), cache_dir=task.cache_dir)
    return reader_without_copy(
        table_frame(task.files, task.transforms),
        cache_dir=task.cache_dir,
        cache_key=transforms_key,
    )


def answer(data: dict) -> dict:
    """Return the answer of a task of the table.

    Parameters
    ----------
    data : dict
        The task as JSON (`TableTask.to_dict`): the request, the
        dataset's files and the transforms.

    Returns
    -------
    dict
        ``{"response": <TableInfo, ReadResponse or ColumnStatsResponse as
        JSON>}``, or ``{"error": <message>}`` for a request that does not fit
        the table: a view of an unknown column, a sort or filter the column's
        kind does not take, a bound that cannot be read, a column past the
        last.

    Raises
    ------
    ValueError
        If the task is not one (`TableTask.from_dict`), or its request is
        not a request of its kind (the server checks it first).
    Exception
        What polars raises while reading (a file that cannot be read, files
        whose schemas differ).
    """
    task = TableTask.from_dict(data)
    reader = table_reader(task)
    if task.op == "info":
        return {"response": reader.info().to_json()}
    if task.op == "read":
        request = ReadRequest.from_json(task.request)
        try:
            reader.table_state(request.view)
        except ValueError as error:
            return {"error": str(error)}
        return {"response": reader.read(request).to_json()}
    asked = ColumnStatsRequest.from_json(task.request)
    total = reader.info().total_columns
    try:
        if asked.column >= total:
            raise ValueError(f"column must be below {total}, not {asked.column}")
        reader.table_state(asked.view)
    except ValueError as error:
        return {"error": str(error)}
    return {"response": reader.column_stats(asked).to_json()}
