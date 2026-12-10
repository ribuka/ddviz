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

The reader filters the rows by an expression (Issue #579): its
``compile_expression`` (`RowFilter`) checks the text as a column by
expression is checked (`ddcommon.shared.flagexpr`, the same allow list) and
builds it (`ddcommon.compute.flagexpr`), reading any column of the table
(those of the files and of every transform). The expression is used as it
is, as ``LazyFrame.filter`` would: a float column's NaN stays NaN, unlike a
column by expression's. A read or a summary whose expression filter is
refused answers ``{"error": ...}`` (400), so that the page drops it; the
page's dialog checks the expression with the same reader (``filter-check``).
"""

from __future__ import annotations

from collections.abc import Callable

import polars as pl
from awesome_datatable_large import ColumnStatsRequest, ReadRequest, View, ViewFilters
from awesome_datatable_large.reader import LargeTableReader

from ddcommon.compute.flagexpr import flag_expression
from ddcommon.compute.largetable import reader_without_copy
from ddcommon.shared.flagexpr import ExpressionError, Position, check_expression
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
    """Make the reader of a task's files, with its transforms' columns when it has any, filtering rows by `RowFilter`."""
    row_filter = RowFilter()
    if transforms_key is None:
        reader = reader_without_copy(list(task.files), cache_dir=task.cache_dir, compile_expression=row_filter)
    else:
        reader = reader_without_copy(
            table_frame(task.files, task.transforms),
            cache_dir=task.cache_dir,
            cache_key=transforms_key,
            compile_expression=row_filter,
        )
    row_filter.columns = _columns(reader)
    return reader


def _columns(reader: LargeTableReader) -> frozenset[str]:
    """Return the names of the columns of a reader's table."""
    return frozenset(column.name for column in reader.info().columns)


class RowFilter:
    """The reader's ``compile_expression``: the polars expression of an expression filter's text, reading any column of the table.

    Parameters
    ----------
    columns : frozenset of str
        The table's columns, which the expression may read; a reader's
        filter gets them once the reader has read them.
    """

    def __init__(self, columns: frozenset[str] = frozenset()) -> None:
        self.columns = columns

    def __call__(self, text: str) -> pl.Expr:
        """Return the expression of `text`, not cast and its NaN kept (as ``LazyFrame.filter`` takes it).

        Parameters
        ----------
        text : str
            The expression, as written.

        Returns
        -------
        polars.Expr
            The expression; the reader checks that it gives true or false.

        Raises
        ------
        ExpressionError
            With what is wrong and where: the text's refusal
            (`check_expression`), or ``Column not found: <column>`` at its
            ``pl.col(...)`` for a column the table does not have.
        ValueError
            ``The expression filter cannot be used: <polars' message>``
            when polars cannot build the expression (an argument the
            function does not take).
        """
        checked = check_expression(text)
        for column in checked.columns:
            if column not in self.columns:
                raise ExpressionError(f"Column not found: {column}", *checked.places[column])
        try:
            values, _ = flag_expression(text)
        except (TypeError, ValueError, pl.exceptions.PolarsError) as error:
            lines = str(error).strip().splitlines()
            message = lines[0] if lines else type(error).__name__
            raise ValueError(f"The expression filter cannot be used: {message}") from error
        return values


def _place(position: Position | None) -> dict | None:
    """Return a place in an expression as JSON: ``{"line", "column"}``, or None."""
    return None if position is None else {"line": position.line, "column": position.column}


def _filter_check(reader: LargeTableReader, text: str) -> dict:
    """Return whether the table can be filtered by an expression, as the page's dialog is told.

    The text as written is checked first (`RowFilter`; a blank text, which
    is no filter for the reader, is refused there), so that the places are
    those of the text with its surrounding white space; then as a read
    checks it (the type of its result).

    Returns
    -------
    dict
        ``{"ok": true}``, or ``{"ok": false, "message", "start", "end"}``
        with where it went wrong (``{"line", "column"}``, or null).
    """
    try:
        RowFilter(_columns(reader))(text)
        reader.expression_filter(View(filters=ViewFilters(expression=text)))
    except ExpressionError as error:
        return {"ok": False, "message": error.message, "start": _place(error.start), "end": _place(error.end)}
    except ValueError as error:
        return {"ok": False, "message": str(error), "start": None, "end": None}
    return {"ok": True}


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
        JSON, or the answer of a filter check (`_filter_check`)>}``, or
        ``{"error": <message>}`` for a request that does not fit the table: a
        view of an unknown column, a sort or filter the column's kind does
        not take, a bound that cannot be read, an expression filter refused
        (`RowFilter`, a result that is not true or false, or, for a read,
        an expression that fails on the values), a column past the last.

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
    if task.op == "filter-check":
        return {"response": _filter_check(reader, task.request["expr"])}
    if task.op == "read":
        request = ReadRequest.from_json(task.request)
        try:
            reader.table_state(request.view)
            reader.expression_filter(request.view)
        except ValueError as error:
            return {"error": str(error)}
        return _filtered(request.view, lambda: reader.read(request).to_json())
    asked = ColumnStatsRequest.from_json(task.request)
    total = reader.info().total_columns
    try:
        if asked.column >= total:
            raise ValueError(f"column must be below {total}, not {asked.column}")
        reader.table_state(asked.view)
        reader.expression_filter(asked.view)
    except ValueError as error:
        return {"error": str(error)}
    # A summary does not filter by the expression (the component's rule):
    # only its check above can refuse it.
    return {"response": reader.column_stats(asked).to_json()}


def _filtered(view: View, answer: Callable[[], dict]) -> dict:
    """Return ``{"response": answer()}`` of a read; with an expression filter, a polars error refuses it as the filter's.

    The check of the expression (`LargeTableReader.expression_filter`)
    evaluates it over no row, so an expression that fails on the values (a
    strict ``cast`` of a text that is no number) is only found while the
    rows are filtered. Refused (400), the page's table drops the filter as
    when the check refuses it, so that what the page tells is what it shows.
    """
    try:
        return {"response": answer()}
    except pl.exceptions.PolarsError as error:
        if view.filters.expression is None:
            raise
        lines = str(error).strip().splitlines()
        message = lines[0] if lines else type(error).__name__
        return {"error": f"The expression filter cannot be used: {message}"}
