"""Answering one task of the table with `awesome_datatable_large`'s reader.

Each task runs in a child process of its own, so the reader is made for it
from the dataset's files: it reads the schema and counts the rows again
(from the files' metadata), and finds the caches of sorts and filters that
earlier tasks made in the process's cache folder (the reader names them by
the files and the view).
"""

from __future__ import annotations

from awesome_datatable_large import ColumnStatsRequest, ReadRequest
from awesome_datatable_large.reader import LargeTableReader

from ddviewer.shared.tasks import TableTask


def answer(data: dict) -> dict:
    """Return the answer of a task of the table.

    Parameters
    ----------
    data : dict
        The task as JSON (`TableTask.to_dict`): the request and the
        dataset's files.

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
    reader = LargeTableReader(list(task.files), cache_dir=task.cache_dir)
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
