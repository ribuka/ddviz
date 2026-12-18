"""Routes of the table of the selected rows and of every row: `awesome_datatable_large`'s requests, answered by a task each.

The page's large table (`static/js/table.js`, `mountLargeTable`) reads the
table's columns, ranges of cells, and a column's summary, and cancels a
request by its ``seq``; each table it mounts names itself in the URLs of
its reads, summaries and cancels (``?table=<id>``), since every table
numbers its requests from 1 (`ddviz.server.tablerequests`). Each request
runs one task
(`ddviz.shared.tasks.LargeTableTask`): the columns and the reads in the
``tableread`` pool, whose worker stays to answer the next read with its
reader (`ddviz.server.broker`), the summaries in the ``tablestats`` pool,
since the page asks for both at once and a task kills the one running in
its pool. The worker that stays stops once the page hides the table
(``POST /api/table/hide``) or no request comes for a while
(`ddviz.server.tableidle`). The rows shown are a hidden column of the
worker's input: a read gets the filter ``equals`` of that column to
``["true"]`` here, so that the page never sees it. The flag columns and the
joined columns a request reads are converted in the ``table`` pool, where
the plot's data is exported: while an export runs, the requests wait for
it to end, and an export waits for the conversions and the tasks of the
requests that began before it (`Exporting.table_work`), whose parts in the
column cache its own conversion could evict.

The table shows the selected rows, its columns the plot's first; or, with
``?mode=all&generation=<n>`` in the URLs, every row that passes the local
filter the page registered last for the graph tab (``POST /api/table/all``,
which answers ``n``), its columns in the input's order. Every request names
its graph tab in a header or, from the large table, in the URL
(`ddviz.server.tabheader.request_tab`), whose selection and table of every
row it reads (`ddviz.server.results.TabResults`). A registration's number tells a
request of the table of an older one: it is refused with 409 ``stale``.
Without a condition, the table of every row has no hidden column.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, replace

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
from ddviz.server.models import TableAllRequest
from ddviz.server.results import AllRows, Results, TabResults
from ddviz.server.source import Source
from ddviz.server.tabheader import Tab, request_tab
from ddviz.server.tablecache import every_row_table, selection_table
from ddviz.server.tableidle import TableIdle
from ddviz.server.tablerequests import Key, TableRequests
from ddviz.shared.scatter import (
    PSEUDO_COLUMNS,
    ScatterSpec,
    filter_columns,
)
from ddviz.shared.tasks import LargeTableTask, every_row_spec

# Name of the hidden column of the selected rows; ``_`` is added in front
# while a column of the table has it.
SELECTED = "__selected__"


@dataclass(frozen=True)
class Shown:
    """The table a request reads: its rows and its order of columns.

    Parameters
    ----------
    spec : ScatterSpec
        Whose condition picks the rows (`LargeTableTask.spec`): the
        selection layer's, or the table of every row's without the parts of
        its columns (`every_row_spec`, given them by `TableAnswers.task`).
    first : list of str
        The columns shown first, before the others in the input's order:
        the plot's for the selected rows, none for every row.
    shown : object
        What the table shows: the selection, or the `AllRows`; a request is
        stale once the server shows another (`TableAnswers.current`).
    rows : int or None
        The table's rows when known without reading the data: the selected
        rows, or every row without a condition; None otherwise.
    kept : object
        What the table's columns and rows are kept for (`TableAnswers.info`):
        the selection's layer, made again when the filter changes the
        selected rows; the `AllRows`.
    owner : Results
        The results of the graph tab whose table it is, which tell what
        the tab's table shows now.
    cache : str
        The name of the folder of the table's caches (`ddviz.server.tablecache`):
        of the selection's layer, or of the registration of the table of
        every row.
    """

    spec: ScatterSpec
    first: list[str]
    shown: object
    rows: int | None
    kept: object
    owner: Results
    cache: str

    def every_row(self) -> bool:
        """Whether this is the table of every row."""
        return isinstance(self.shown, AllRows)

    def name(self) -> str:
        """Return what the table shows as its task tells it (`LargeTableTask.table`): ``"selection"``, or ``"all:<n>"``."""
        shown = self.shown
        return f"all:{shown.generation}" if isinstance(shown, AllRows) else "selection"


def table_order(first: list[str], schema: list[dict]) -> list[str]:
    """Return every column in the table's order: `first`, then the others in the input's order."""
    return first + [c["name"] for c in schema if c["name"] not in first]


def table_position(order: list[str], column: str) -> dict:
    """Return the table's index of `column` and its count of columns, or raise 404 ``unknown column`` for a name the table does not show."""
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


def with_hidden(view: View, name: str) -> View:
    """Return `view` keeping only the rows whose hidden column `name` is true; `view` itself when `name` is empty (no hidden column)."""
    return with_selected(view, name) if name else view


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


def _encoded(answer: dict | JSONResponse) -> JSONResponse:
    """Return a read's or a summary's answer as the response FastAPI gives a dict, without its `jsonable_encoder`.

    FastAPI passes a dict a route returns through `jsonable_encoder`, which
    walks every cell: 55 to 181 ms for a read of 2,100 rows and 60 to 150
    columns, against 5 to 9 ms for `json.dumps` (Issue #668). The answer is
    read from the worker's JSON manifest, so it holds JSON's types only,
    which `jsonable_encoder` returns as they are: the bytes are the same.
    """
    return answer if isinstance(answer, JSONResponse) else JSONResponse(answer)


def _cancelled(seq: int) -> dict:
    """Return the answer of a cancelled read or summary (``CancelledResponse``)."""
    return {"seq": seq, "cancelled": True}


async def _json(request: Request) -> object:
    """Return the request's JSON, or raise ValueError when it is none."""
    try:
        return await request.json()
    except ValueError as error:
        raise ValueError(f"the body is not JSON: {error}") from error


async def _seq(request: Request) -> int:
    """Return the ``seq`` of a read or summary request's body, 0 when it has none."""
    try:
        body = await _json(request)
    except ValueError:
        return 0
    seq = body.get("seq") if isinstance(body, dict) else None
    return seq if isinstance(seq, int) and not isinstance(seq, bool) else 0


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
    """Answers the table's requests, each with one task, and keeps the table of every row the page registered.

    Parameters
    ----------
    source : Source
        The file plotted.
    tabs : TabResults
        The selection, its layer and the table of every row of each graph
        tab (`ddviz.server.tabheader.request_tab`).
    broker : TaskBroker
        Runs the table's tasks.
    exporting : Exporting
        The export of the plot's data running in the table's pool: the
        requests wait for it to end.
    idle_minutes : callable
        Returns ``table.idle_minutes`` in effect (`ddviz.server.tableidle`).
    """

    def __init__(
        self,
        source: Source,
        tabs: TabResults,
        broker: TaskBroker,
        exporting: Exporting,
        idle_minutes: Callable[[], int],
    ) -> None:
        self.source = source
        self.tabs = tabs
        self.broker = broker
        self.exporting = exporting
        self.requests = TableRequests()
        self.idle = TableIdle(lambda: broker.release("tableread"), idle_minutes)
        # The number of the last table of every row registered, of any tab
        # (each tab keeps its last, `Results.all`).
        self._generation = 0
        # The columns answered last: (what the table shows, version of the
        # columns, answer).
        self._kept: tuple[object, int, dict] | None = None

    async def register(self, body: TableAllRequest, tab: Tab = "") -> dict:
        """Register the table of every row of the graph tab `tab` that passes the local filter `body.filters`, and return its number: ``{"generation"}``.

        A filter `ddviz.server.plan.parse_filters` refuses is 400. The
        caches of the earlier table are of no use to it: the caches of the
        tables no graph tab shows are removed, as for a new selection. The
        answer is this registration's number, even when another
        registration comes while the caches are removed.
        """
        filters = await self.source.filters(body.filters)
        self._generation += 1
        registered = self.tabs.of(tab).all = AllRows(self._generation, filters)
        await self.source.clear_table_caches(self.tabs.tables)
        return {"generation": registered.generation}

    def selection(self, results: Results) -> Shown:
        """Return the table of the selected rows of a tab's `results`, or raise 409 ``no selection``."""
        layer, chosen = results.layer, results.selection
        if layer is None or chosen is None:
            raise HTTPException(409, "no selection")
        return Shown(
            layer.spec, list(dict.fromkeys(layer.spec.hover)), chosen, layer.rows, layer, results, selection_table(layer.out)
        )

    async def every_row(self, results: Results, generation: str | None) -> Shown:
        """Return the table of every row of number `generation` of a tab's `results`.

        Raises 409 ``no table`` before a registration, and 409 ``stale``
        for another number than the last registration's.
        """
        registered = results.all
        if registered is None:
            raise HTTPException(409, "no table")
        if generation != str(registered.generation):
            raise HTTPException(409, "stale")
        await self.source.schema()
        rows = None if registered.filters else sum(self.source.rows)
        return Shown(
            every_row_spec(registered.filters, {}), [], registered, rows, registered, results, every_row_table(registered.generation)
        )

    async def shown(self, request: Request) -> Shown:
        """Return the table a request reads, of the graph tab it names (`request_tab`): of every row with ``mode=all`` in its URL (and its ``generation``), else of the selected rows."""
        params = request.query_params
        results = self.tabs.of(request_tab(request))
        if params.get("mode") == "all":
            return await self.every_row(results, params.get("generation"))
        return self.selection(results)

    async def shown_or_gone(self, request: Request) -> Shown | dict:
        """Return the table of a read or a summary, or ``{"seq", "cancelled": true}`` when the selection it reads has ended.

        The server forgets the selection when a new plot is made (`Results.set_plot`),
        before the page hides its table, so a request the table sent just before
        arrives to no selection. The page drops the table at once and the large
        table drops a cancelled answer without an error, as for a request that
        a new plot ends while it runs (`run`); a 409 would make it log one.
        """
        try:
            return await self.shown(request)
        except HTTPException as refused:
            if refused.detail != "no selection":
                raise
            return _cancelled(await _seq(request))

    def current(self, shown: Shown) -> bool:
        """Whether the server still shows what `shown` shows."""
        now = shown.owner.all if shown.every_row() else shown.owner.selection
        return now is shown.shown

    async def order(self, shown: Shown) -> list[str]:
        """Return every column of the table in its order."""
        return table_order(shown.first, await self.source.schema())

    async def hidden(self, shown: Shown) -> str:
        """Return the name of the hidden column of the rows shown, empty for the table of every row without a condition."""
        if shown.every_row() and not shown.spec.filters:
            return ""
        return hidden_name([c["name"] for c in await self.source.schema()])

    async def position(self, request: Request, column: str) -> dict:
        """Return where the table shows a column, from its position 0 on without the row numbers, and its count of columns (`table_position`)."""
        return table_position(await self.order(await self.shown(request)), column)

    async def ended_export(self, mark: asyncio.Event) -> bool:
        """Wait for the export running to end; return False when the request is cancelled first."""
        waits = [asyncio.ensure_future(self.exporting.ended()), asyncio.ensure_future(mark.wait())]
        _, pending = await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
        for wait in pending:
            wait.cancel()
        return not mark.is_set()

    async def task(self, op: str, table: Shown, request: dict, shown: list[str], read: list[str], total: int) -> LargeTableTask:
        """Return a task of the table reading the columns `read` (`shown` is its ``columns``).

        The flag columns, the columns transformed and the columns a join
        added among them are read from the column cache: they are converted
        first, with the columns
        the rows' condition reads from the cache, which the conversion's
        eviction keeps then. The columns of the local filter of the table
        of every row are converted every time, since no plot converted
        them.
        """
        source = self.source
        added = source.joined.names if source.joined is not None else {}
        derived = set(source.derived_columns(read))
        cached = [c for c in read if c in added or c in derived]
        spec = table.spec
        condition = filter_columns(spec.filters) if table.every_row() else []
        if cached or condition:
            kept = [c for c in spec.files if c not in PSEUDO_COLUMNS]
            await source.convert(list(dict.fromkeys([*cached, *condition, *kept])), "table")
        if condition:
            spec = replace(spec, files={c: source.parts(c) for c in condition})
        directory = source.table_cache_dir(table.cache)
        return LargeTableTask(
            op=op,
            spec=spec,
            columns=shown,
            dtypes={},
            total_columns=total,
            parts={c: source.parts(c) for c in cached},
            source=source.source_files([c for c in read if c not in cached]),
            selected=await self.hidden(table),
            request=request,
            cache_dir=str(directory),
            version=source.columns_version,
            table=table.name(),
        )

    async def _ended(self, make: Callable[[], Awaitable[LargeTableTask]], pool: Pool, key: Key | None, mark: asyncio.Event) -> TaskEnd | None:
        """Make and run a task once no export runs; None when the request is cancelled.

        The task is made after the export's end, since making it converts
        columns in the export's pool. The conversion and the task are
        counted from a check that no export runs, with no wait between
        (`Exporting.table_work`): an export that starts meanwhile waits
        for them, so that it kills no conversion, and its own conversion
        does not evict from the column cache the parts the task reads. A
        cancel that comes before the pool has the task kills nothing: its
        end is dropped all the same.
        """
        while self.exporting.active:
            if not await self.ended_export(mark):
                return None
        if mark.is_set():
            return None
        with self.exporting.table_work():
            made = await make()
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

    async def run(self, make: Callable[[], Awaitable[LargeTableTask]], pool: Pool, key: Key | None, table: Shown) -> dict | JSONResponse:
        """Make and run a task of the table (`make`) once no export runs, and return its answer.

        A task killed by a newer task of its pool, or by a cancel of its
        `key` (None for a request that cannot be cancelled), answers
        ``{"seq", "cancelled": true}``. So does a read or a summary whose
        table changed meanwhile (a new box, a new plot, the selection
        ended, the table of every row registered again), even when its
        task failed: the page shows another table, or none, at once, and
        the large table drops a cancelled answer without an error. The
        table's columns (`key` None) raise 409 ``stale`` then. A task that
        fails while its table is shown raises 500.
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
        # Before the task's failure: a table no longer shown has its caches
        # removed, which fails its task (Issue #782).
        if not self.current(table):
            end.discard()
            if key is None:
                raise HTTPException(409, "stale")
            return _cancelled(seq)
        ensure_done(end)
        answer = end.take()
        if "error" in answer:
            return _bad_request(answer["error"])
        return answer["response"]

    async def info(self, request: Request) -> dict:
        """Return the table's rows and columns (``TableInfo``): the rows shown, every column in the table's order.

        The answer is kept for the same table and version of the columns.
        The whole request, its count of rows too, is one request of the
        table for its worker's stop (`TableIdle.using`).
        """
        with self.idle.using():
            return await self._info(request)

    async def _info(self, request: Request) -> dict:
        """Return the answer of `info`."""
        table = await self.shown(request)
        schema = await self.source.schema()
        version = self.source.columns_version
        if self._kept is not None and self._kept[0] is table.kept and self._kept[1] == version:
            return self._kept[2]
        order = table_order(table.first, schema)
        dtypes = {c["name"]: c["dtype"] for c in schema}

        async def make() -> LargeTableTask:
            made = await self.task("info", table, {}, order, [], len(order))
            return replace(made, dtypes={c: dtypes[c] for c in order})

        answer = await self.run(make, "tableread", None, table)
        if not isinstance(answer, dict) or answer.get("cancelled"):
            raise HTTPException(409, "cancelled")
        rows = table.rows if table.rows is not None else await self.counted(table, len(order))
        answer = {**answer, "total_rows": rows}
        self._kept = (table.kept, version, answer)
        return answer

    async def counted(self, table: Shown, total: int) -> int:
        """Return the rows of a table whose rows are not known: a read of no cell through the hidden column makes the cache of their row numbers, and counts them."""
        view = with_selected(View(), await self.hidden(table))
        sent = {"seq": 0, "rows": [0, 0], "columns": [0, 0], "view": view.to_json()}
        answer = await self.run(lambda: self.task("read", table, sent, [], [], total), "tableread", None, table)
        if not isinstance(answer, dict) or answer.get("cancelled"):
            raise HTTPException(409, "cancelled")
        return answer["total_rows"]

    async def read(self, request: Request) -> JSONResponse:
        """Return a range of cells of the rows shown (``ReadResponse``), or ``{"seq", "cancelled": true}`` (`_encoded`)."""
        with self.idle.using():
            return _encoded(await self._read(request))

    async def _read(self, request: Request) -> dict | JSONResponse:
        """Return the answer of `read`."""
        table = await self.shown_or_gone(request)
        if isinstance(table, dict):
            return table
        order = await self.order(table)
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
            "view": with_hidden(asked.view, await self.hidden(table)).to_json(),
        }
        read = list(dict.fromkeys([*shown, *view_columns(asked.view)]))
        key = (_table_id(request), asked.seq)
        return await self.run(lambda: self.task("read", table, sent, shown, read, len(order)), "tableread", key, table)

    async def stats(self, request: Request) -> JSONResponse:
        """Return the summary of a column over the rows shown (``ColumnStatsResponse``), or ``{"seq", "cancelled": true}`` (`_encoded`)."""
        with self.idle.using():
            return _encoded(await self._stats(request))

    async def _stats(self, request: Request) -> dict | JSONResponse:
        """Return the answer of `stats`."""
        table = await self.shown_or_gone(request)
        if isinstance(table, dict):
            return table
        order = await self.order(table)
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
            "view": with_hidden(asked.view, await self.hidden(table)).to_json(),
        }
        read = list(dict.fromkeys([name, *view_columns(asked.view)]))
        key = (_table_id(request), asked.seq)
        return await self.run(lambda: self.task("stats", table, sent, [name], read, len(order)), "tablestats", key, table)

    async def cancel(self, request: Request) -> dict | JSONResponse:
        """Cancel the read or summary of a ``seq`` of the table of the URL: ``{"cancelled": <whether it was in progress>}``.

        With ``mode=all``, 409 as the table's other requests without the
        registration of its number (``no table``, ``stale``): a cancel of
        an older table of every row cancels nothing.
        """
        params = request.query_params
        if params.get("mode") == "all":
            await self.every_row(self.tabs.of(request_tab(request)), params.get("generation"))
        try:
            asked = CancelRequest.from_json(await _json(request))
        except ValueError as error:
            return _bad_request(error)
        return {"cancelled": await self.requests.cancel((_table_id(request), asked.seq), self.broker)}

    async def hide(self) -> dict:
        """Stop the table's resident worker, now or once the requests running end, since the page hid the table (`TableIdle.hidden`): ``{}``."""
        await self.idle.hidden()
        return {}


def table_router(
    source: Source,
    tabs: TabResults,
    broker: TaskBroker,
    exporting: Exporting,
    idle_minutes: Callable[[], int],
) -> APIRouter:
    """Return the routes of the table of the selected rows and of every row.

    Parameters
    ----------
    source : Source
        The file plotted.
    tabs : TabResults
        The selection, its layer and the table of every row of each graph tab.
    broker : TaskBroker
        Runs the table's tasks.
    exporting : Exporting
        The export of the plot's data running in the table's pool: the
        requests wait for it to end.
    idle_minutes : callable
        Returns ``table.idle_minutes`` in effect.

    Returns
    -------
    fastapi.APIRouter
        The routes.
    """
    router = APIRouter()
    answers = TableAnswers(source, tabs, broker, exporting, idle_minutes)
    router.add_api_route("/api/table/info", answers.info, methods=["GET"], response_model=None)
    router.add_api_route("/api/table/read", answers.read, methods=["POST"], response_model=None)
    router.add_api_route("/api/table/stats", answers.stats, methods=["POST"], response_model=None)
    router.add_api_route("/api/table/cancel", answers.cancel, methods=["POST"], response_model=None)
    router.add_api_route("/api/table/all", answers.register, methods=["POST"], response_model=None)
    router.add_api_route("/api/table/hide", answers.hide, methods=["POST"], response_model=None)

    @router.get("/api/table/position")
    async def position(request: Request, column: str) -> dict:
        """Return where the table shows a column (its position from 0, without the row numbers), and its count of columns.

        The column list orders the columns otherwise, and the page jumps to
        a column clicked there by its position. The schema answers it,
        without a worker, even during an export. 409 as the table's other
        requests without the table (``no selection``, ``no table``,
        ``stale``), 404 ``unknown column`` for a name it does not show.
        """
        return await answers.position(request, column)

    return router
