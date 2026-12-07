"""Routes of the selection table: `awesome_datatable_large`'s requests, answered by a worker each.

The page's large table (`static/js/table.js`, `mountLargeTable`) reads the
table's columns, ranges of cells, and a column's summary, and cancels a
request by its ``seq``; each table it mounts names itself in the URLs of
its reads, summaries and cancels (``?table=<id>``), since every table
numbers its requests from 1 (`ddviz.server.tablerequests`). Each request
runs one task
(`ddviz.shared.tasks.LargeTableTask`): the columns and the reads in the
``table`` pool, the summaries in the ``tablestats`` pool, since the page
asks for both at once and a task kills the one running in its pool. The
selected rows are a hidden column of the worker's input: a read gets the
filter ``equals`` of that column to ``["true"]`` here, so that the page
never sees it. While the plot's data is exported in the ``table`` pool, the
requests wait for it to end, and an export waits for the requests' work in
that pool that began before it (`Exporting.table_work`).
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import replace

from awesome_datatable_large import (
    CancelRequest,
    ColumnStatsRequest,
    ReadRequest,
    View,
    ViewFilters,
)
from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import JSONResponse

from ddviz.server.broker import Pool, TaskBroker, TaskEnd
from ddviz.server.errors import ensure_done
from ddviz.server.exporting import Exporting
from ddviz.server.results import Layer, Results
from ddviz.server.source import Source
from ddviz.server.tablerequests import Key, TableRequests
from ddviz.shared.scatter import PSEUDO_COLUMNS, Selection
from ddviz.shared.tasks import LargeTableTask

# Name of the hidden column of the selected rows; ``_`` is added in front
# while a column of the table has it.
SELECTED = "__selected__"


def table_order(layer: Layer, schema: list[dict]) -> tuple[list[str], list[str]]:
    """Return the plot's columns, and every column in the table's order.

    The table shows the plot's columns first, then the others in the
    source's order.
    """
    first = list(dict.fromkeys(layer.spec.hover))
    return first, first + [c["name"] for c in schema if c["name"] not in first]


def table_position(layer: Layer | None, schema: list[dict], column: str) -> dict:
    """Return the table's index of `column` and its count of columns.

    Raises 409 ``no selection`` without a selection, and 404 ``unknown
    column`` for a name the table does not show.
    """
    if layer is None:
        raise HTTPException(409, "no selection")
    _, order = table_order(layer, schema)
    if column not in order:
        raise HTTPException(404, "unknown column")
    return {"position": order.index(column), "total_columns": len(order)}


def hidden_name(names: list[str]) -> str:
    """Return the name of the hidden column of the selected rows: `SELECTED`, with ``_`` in front while `names` has it."""
    taken = set(names)
    name = SELECTED
    while name in taken:
        name = f"_{name}"
    return name


def view_columns(view: View) -> list[str]:
    """Return the columns a view sorts or filters by, each once."""
    sort = [] if view.sort is None else [view.sort.column]
    return list(dict.fromkeys([*sort, *view.filters.columns()]))


def with_selected(view: View, name: str) -> View:
    """Return a view that also keeps only the rows whose hidden column `name` is true."""
    filters = view.filters
    return View(
        sort=view.sort,
        filters=ViewFilters(
            text=dict(filters.text),
            equals={**filters.equals, name: ("true",)},
            ranges=dict(filters.ranges),
            nulls=dict(filters.nulls),
        ),
    )


def _bad_request(error: ValueError | str) -> JSONResponse:
    """Return the 400 of a request the table cannot take, as the large table reads it."""
    return JSONResponse({"error": str(error)}, status_code=400)


def _cancelled(seq: int) -> dict:
    """Return the answer of a cancelled read or summary (``CancelledResponse``)."""
    return {"seq": seq, "cancelled": True}


async def _json(request: Request) -> object:
    """Return the request's JSON, or raise ValueError when it is none."""
    try:
        return await request.json()
    except ValueError as error:
        raise ValueError(f"the body is not JSON: {error}") from error


def _table_id(request: Request) -> str:
    """Return the table that sent a request: the ``table`` of its URL, empty without one."""
    return request.query_params.get("table", "")


def _check_view(view: View, order: list[str]) -> None:
    """Raise ValueError for a column of the view the table does not show."""
    shown = set(order)
    for name in view_columns(view):
        if name not in shown:
            raise ValueError(f"unknown column: {name!r}")


class TableAnswers:
    """Answers the table's requests, each with one task.

    Parameters
    ----------
    source : Source
        The file plotted.
    results : Results
        The selection and its layer.
    broker : TaskBroker
        Runs the table's tasks.
    exporting : Exporting
        The export of the plot's data running in the table's pool: the
        requests wait for it to end.
    """

    def __init__(self, source: Source, results: Results, broker: TaskBroker, exporting: Exporting) -> None:
        self.source = source
        self.results = results
        self.broker = broker
        self.exporting = exporting
        self.requests = TableRequests()
        # The columns answered last: (layer, version of the columns, answer).
        self._kept: tuple[Layer, int, dict] | None = None

    def selection(self) -> tuple[Layer, Selection]:
        """Return the selection's layer and the selection, or raise 409 ``no selection``."""
        layer, chosen = self.results.layer, self.results.selection
        if layer is None or chosen is None:
            raise HTTPException(409, "no selection")
        return layer, chosen

    async def ended_export(self, mark: asyncio.Event) -> bool:
        """Wait for the export running to end; return False when the request is cancelled first."""
        waits = [asyncio.ensure_future(self.exporting.ended()), asyncio.ensure_future(mark.wait())]
        _, pending = await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        for wait in pending:
            wait.cancel()
        return not mark.is_set()

    async def task(self, op: str, layer: Layer, request: dict, shown: list[str], read: list[str], total: int) -> LargeTableTask:
        """Return a task of the table reading the columns `read` (`shown` is its ``columns``).

        The flag columns and the columns a join added among them are read
        from the column cache: they are converted first, with the columns
        the selection reads from the cache, which the conversion's
        eviction keeps then.
        """
        source = self.source
        added = source.joined.names if source.joined is not None else {}
        flags = set(source.flag_columns(read))
        cached = [c for c in read if c in added or c in flags]
        if cached:
            kept = [c for c in layer.spec.files if c not in PSEUDO_COLUMNS]
            await source.convert(list(dict.fromkeys([*cached, *kept])), "table")
        directory = source.table_cache_dir()
        return LargeTableTask(
            op=op,
            spec=layer.spec,
            columns=shown,
            dtypes={},
            total_columns=total,
            parts={c: source.parts(c) for c in cached},
            source=source.source_files([c for c in read if c not in cached]),
            selected=hidden_name([c["name"] for c in await source.schema()]),
            request=request,
            cache_dir=str(directory),
            version=source.columns_version,
        )

    async def _ended(self, make: Callable[[], Awaitable[LargeTableTask]], pool: Pool, key: Key | None, mark: asyncio.Event) -> TaskEnd | None:
        """Make and run a task once no export runs; None when the request is cancelled.

        The task is made after the export's end, since making it converts
        columns in the export's pool. Its work in the table's pool (the
        conversion, and the task when `pool` is that pool) is counted
        from a check that no export runs, with no wait between
        (`Exporting.table_work`): an export that starts meanwhile waits
        for it, so neither kills the other. A cancel that comes before
        the pool has the task kills nothing: its end is dropped all the
        same.
        """
        while self.exporting.active:
            if not await self.ended_export(mark):
                return None
        if mark.is_set():
            return None
        with self.exporting.table_work():
            made = await make()
            if pool == "table":
                return await self._submitted(made, pool, key, mark)
        return await self._submitted(made, pool, key, mark)

    async def _submitted(self, made: LargeTableTask, pool: Pool, key: Key | None, mark: asyncio.Event) -> TaskEnd | None:
        """Run a task in its pool, cancelled by `key`; None when the request is cancelled."""
        if key is not None:
            self.requests.submitted(pool, key)
        try:
            end = await self.broker.run(made, pool)
        finally:
            if key is not None:
                self.requests.ended(pool, key)
        if mark.is_set():
            end.discard()
            return None
        return end

    async def run(self, make: Callable[[], Awaitable[LargeTableTask]], pool: Pool, key: Key | None, chosen: Selection) -> dict | JSONResponse:
        """Make and run a task of the table (`make`) once no export runs, and return its answer.

        A task killed by a newer task of its pool, or by a cancel of its
        `key` (None for a request that cannot be cancelled), answers
        ``{"seq", "cancelled": true}``. So does a read or a summary whose
        selection changed meanwhile (a new box, a new plot, the selection
        ended): the page shows another table, or none, at once, and the
        large table drops a cancelled answer without an error. The
        table's columns (`key` None) raise 409 ``stale`` then.
        """
        seq = None if key is None else key[1]
        mark = asyncio.Event() if key is None else self.requests.begin(key)
        try:
            end = await self._ended(make, pool, key, mark)
        finally:
            if key is not None:
                self.requests.end(key, mark)
        if end is None or end.type == "cancelled":
            if end is not None:
                end.discard()
            return _cancelled(seq)
        ensure_done(end)
        answer = end.take()
        if self.results.selection is not chosen:
            if key is None:
                raise HTTPException(409, "stale")
            return _cancelled(seq)
        if "error" in answer:
            return _bad_request(answer["error"])
        return answer["response"]

    async def info(self) -> dict:
        """Return the table's rows and columns (``TableInfo``): the selected rows, every column in the table's order.

        The answer is kept for the same layer and version of the columns.
        """
        layer, chosen = self.selection()
        schema = await self.source.schema()
        version = self.source.columns_version
        if self._kept is not None and self._kept[0] is layer and self._kept[1] == version:
            return self._kept[2]
        _, order = table_order(layer, schema)
        dtypes = {c["name"]: c["dtype"] for c in schema}

        async def make() -> LargeTableTask:
            made = await self.task("info", layer, {}, order, [], len(order))
            return replace(made, dtypes={c: dtypes[c] for c in order})

        answer = await self.run(make, "table", None, chosen)
        if not isinstance(answer, dict) or answer.get("cancelled"):
            raise HTTPException(409, "cancelled")
        answer = {**answer, "total_rows": layer.rows}
        self._kept = (layer, version, answer)
        return answer

    async def read(self, request: Request) -> dict | JSONResponse:
        """Return a range of cells of the selected rows (``ReadResponse``), or ``{"seq", "cancelled": true}``."""
        layer, chosen = self.selection()
        schema = await self.source.schema()
        _, order = table_order(layer, schema)
        try:
            asked = ReadRequest.from_json(await _json(request))
            _check_view(asked.view, order)
        except ValueError as error:
            return _bad_request(error)
        start, stop = (min(c, len(order)) for c in asked.columns)
        shown = order[start:stop]
        sent = {
            "seq": asked.seq,
            "rows": list(asked.rows),
            "columns": list(asked.columns),
            "view": with_selected(asked.view, hidden_name([c["name"] for c in schema])).to_json(),
        }
        read = list(dict.fromkeys([*shown, *view_columns(asked.view)]))
        key = (_table_id(request), asked.seq)
        return await self.run(lambda: self.task("read", layer, sent, shown, read, len(order)), "table", key, chosen)

    async def stats(self, request: Request) -> dict | JSONResponse:
        """Return the summary of a column over the selected rows (``ColumnStatsResponse``), or ``{"seq", "cancelled": true}``."""
        layer, chosen = self.selection()
        schema = await self.source.schema()
        _, order = table_order(layer, schema)
        try:
            asked = ColumnStatsRequest.from_json(await _json(request))
            _check_view(asked.view, order)
            if asked.column >= len(order):
                raise ValueError(f"column must be below {len(order)}, not {asked.column}")
        except ValueError as error:
            return _bad_request(error)
        name = order[asked.column]
        sent = {
            "seq": asked.seq,
            "column": asked.column,
            "view": with_selected(asked.view, hidden_name([c["name"] for c in schema])).to_json(),
        }
        read = list(dict.fromkeys([name, *view_columns(asked.view)]))
        key = (_table_id(request), asked.seq)
        return await self.run(lambda: self.task("stats", layer, sent, [name], read, len(order)), "tablestats", key, chosen)

    async def cancel(self, request: Request) -> dict | JSONResponse:
        """Cancel the read or summary of a ``seq`` of the table of the URL: ``{"cancelled": <whether it was in progress>}``."""
        try:
            asked = CancelRequest.from_json(await _json(request))
        except ValueError as error:
            return _bad_request(error)
        return {"cancelled": await self.requests.cancel((_table_id(request), asked.seq), self.broker)}


def table_router(source: Source, results: Results, broker: TaskBroker, exporting: Exporting) -> APIRouter:
    """Return the routes of the selection table.

    Parameters
    ----------
    source : Source
        The file plotted.
    results : Results
        The selection and its layer.
    broker : TaskBroker
        Runs the table's tasks.
    exporting : Exporting
        The export of the plot's data running in the table's pool: the
        requests wait for it to end.

    Returns
    -------
    fastapi.APIRouter
        The routes.
    """
    router = APIRouter()
    answers = TableAnswers(source, results, broker, exporting)
    router.add_api_route("/api/table/info", answers.info, methods=["GET"], response_model=None)
    router.add_api_route("/api/table/read", answers.read, methods=["POST"], response_model=None)
    router.add_api_route("/api/table/stats", answers.stats, methods=["POST"], response_model=None)
    router.add_api_route("/api/table/cancel", answers.cancel, methods=["POST"], response_model=None)

    @router.get("/api/table/position")
    async def position(column: str) -> dict:
        """Return where the table shows a column (its position from 0, without the row numbers), and its count of columns.

        The column list orders the columns otherwise, and the page jumps to
        a column clicked there by its position. The schema answers it,
        without a worker, even during an export.
        """
        return table_position(results.layer, await source.schema(), column)

    return router
