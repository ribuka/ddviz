"""Routes that write the plot's data to a file and hand it to the page.

``POST /api/plot-data/{task}`` writes the rows of the overview (the whole
plot whatever the zoom), ``POST /api/plot-data/{task}/statistics`` the
statistics of its box plots and bar charts (`ddviz.compute.statstable`),
``POST /api/plot-data/selection`` the selected
rows, ``POST /api/plot-data/table`` every column of every row or of the rows
the local filter keeps, with no plot, and ``POST /api/plot-data/join-rows``
the rows of both tables of the last dry run of a join
(`ddviz.compute.joinrows`), as a CSV or Parquet file
in a worker of the table's pool (`ddviz.compute.tasks.plotdata`), whose progress goes to ``/api/events``
with the page's ``export``; the page then fetches the file once from
``/api/plot-data/file/{id}``. A file not fetched is removed when the next
one is written. While it is written, the table's pages are refused
(`ddviz.server.exporting.Exporting`); ``POST /api/plot-data/cancel`` cancels
it and leaves no file. A file the task refuses to write is 400 with its
reason.
"""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import replace
from datetime import datetime

from fastapi import APIRouter, HTTPException
from fastapi.responses import FileResponse, JSONResponse
from starlette.background import BackgroundTask

from ddviz.server.broker import TaskBroker, TaskEnd
from ddviz.server.derive import carried, filtered_spec
from ddviz.server.errors import ensure_done
from ddviz.server.exporting import Exporting
from ddviz.server.hover import HoverIndex
from ddviz.server.models import (
    ExportCancel,
    JoinRowsRequest,
    PlotDataRequest,
    SelectionDataRequest,
    StatisticsDataRequest,
    TableDataRequest,
)
from ddviz.server.plotdata import (
    FORMATS,
    JOIN_ROWS,
    SELECTED,
    STATISTICS,
    TABLE,
    file_name,
)
from ddviz.server.results import TabResults
from ddviz.server.source import Source
from ddviz.server.tabheader import Tab
from ddviz.shared.manifest import read_manifest
from ddviz.shared.scatter import PSEUDO_COLUMNS, ScatterSpec, filter_columns
from ddviz.shared.tasks import (
    JoinRowsTask,
    PlotDataTask,
    StatisticsTask,
    Task,
    every_row_spec,
)


def export_router(  # noqa: C901, PLR0915
    source: Source, tabs: TabResults, broker: TaskBroker, exporting: Exporting
) -> APIRouter:
    """Return the routes that write the plot's data to a file and hand it to the page.

    Parameters
    ----------
    source : Source
        The file plotted.
    tabs : TabResults
        The drawn results of each graph tab, whose overview or selection the
        file holds: those of the tab the request names (`ddviz.server.tabheader`).
    broker : TaskBroker
        Runs the export tasks in the table's pool.
    exporting : Exporting
        The export of the plot's data running, which the page may cancel.

    Returns
    -------
    fastapi.APIRouter
        The routes.
    """
    router = APIRouter()

    # Files of the plot's data written and not fetched yet, by their id.
    exports: dict[str, tuple[TaskEnd, str]] = {}

    async def plot_task(
        request: PlotDataRequest | SelectionDataRequest | TableDataRequest,
        rows: str,
        spec: ScatterSpec,
        columns: str,
    ) -> PlotDataTask:
        """Return the task writing the `rows` of `spec` to a file: `columns` ``"all"`` the columns of the input, else those `spec` reads."""
        names = [c["name"] for c in await source.schema()]
        chosen = names if columns == "all" else [c for c in names if c in spec.files]
        # The parts the task reads from the column cache are written if
        # missing and kept by the cache's eviction (`Source.convert`): those
        # of the spec's columns, which pick the rows (a filter's column too),
        # and of the flag columns and the columns transformed, which are not
        # read from the source files.
        read = [c for c in spec.files if c not in PSEUDO_COLUMNS]
        await source.convert(list(dict.fromkeys([*read, *source.derived_columns(chosen)])), "table")
        missing = await asyncio.to_thread(source.missing, chosen)
        parts = {c: source.parts(c) for c in chosen if c not in missing}
        files = source.source_files([c for c in chosen if c not in parts])
        return PlotDataTask(
            request.format, rows, chosen, parts, files, request.export, spec
        )

    async def export(
        request: PlotDataRequest
        | StatisticsDataRequest
        | SelectionDataRequest
        | TableDataRequest
        | JoinRowsRequest,
        make: Callable[[], Awaitable[Task]],
        kind: str,
    ) -> dict | JSONResponse:
        """Write a file of rows in the table's pool and return its id and name (`ddviz.server.plotdata.file_name`, with `kind`).

        `make` returns the task, after the first await. A file not fetched
        is removed when the next one is written. While it is written, the
        table's pages are refused (`Exporting`); an export cancelled by
        ``POST /api/plot-data/cancel`` answers 409 ``{"cancelled": true}``
        and leaves no file. A file the task refused to write (too little
        free space for its temporary files, `ddviz.compute.batchwrite`) is
        400 with the task's reason, and leaves nothing.
        """
        exporting.begin(request.export)
        try:
            # The table's requests that began before it end first: making
            # the task converts columns in the table's pool too.
            await exporting.tables_ended()
            data = await make()
            for end, _ in exports.values():
                end.discard()
            exports.clear()
            end = await exporting.run(broker, data, "table")
        finally:
            exporting.end()
        if end is None:
            return JSONResponse({"cancelled": True}, status_code=409)
        ensure_done(end)
        refused = read_manifest(end.out).get("refused")
        if refused is not None:
            end.discard()
            raise HTTPException(400, refused)
        now = datetime.now().astimezone()
        name = file_name(source.paths, request.format, now, kind)
        key = uuid.uuid4().hex
        exports[key] = (end, name)
        return {"file": key, "name": name}

    # Before ``/api/plot-data/{task}``, which would take its path.
    @router.post("/api/plot-data/cancel", status_code=204)
    async def plot_data_cancel(request: ExportCancel) -> None:
        """Cancel the export of the page's token: kill its task, or stop it before it reaches the pool; nothing for another token."""
        if exporting.cancel(request.export):
            await broker.cancel("table")

    # Before ``/api/plot-data/{task}`` too.
    @router.post("/api/plot-data/selection", response_model=None)
    async def selection_data(request: SelectionDataRequest, tab: Tab = "") -> dict | JSONResponse:
        """Write the selected rows as a CSV or Parquet file and return its id and name; 409 ``no selection`` without a selection.

        The rows are those the selection layer's spec picks when asked, as
        the table's pages read them. The task carries the spec and reads
        nothing of the layer's directory: a selection cleared or changed, or
        a layer made again, while the file is written leaves the file as
        asked. Otherwise as ``POST /api/plot-data/{task}``.
        """
        layer = tabs.of(tab).layer
        if layer is None:
            raise HTTPException(409, "no selection")
        spec = layer.spec
        return await export(
            request, lambda: plot_task(request, "selected", spec, request.columns), SELECTED
        )

    # Before ``/api/plot-data/{task}`` too.
    @router.post("/api/plot-data/table", response_model=None)
    async def table_data(request: TableDataRequest) -> dict | JSONResponse:
        """Write every column of the table, of the rows the request's local filter keeps or of every row, as a Parquet file and return its id and name.

        No plot is needed: the table may show while no figure is drawn. The
        columns are those of the input, those a join added, the flag columns
        and the columns transformed, in the order of the column list; the
        rows are in row order. With ``rows`` ``"all"`` the filter is not
        read. A filter that does not fit the data is 400. Otherwise as
        ``POST /api/plot-data/{task}``.
        """
        filters = await source.filters(request.filters) if request.rows == "filtered" else []
        # The filter's parts, which `plot_task` writes if missing.
        spec = every_row_spec(filters, {c: source.parts(c) for c in filter_columns(filters)})
        return await export(request, lambda: plot_task(request, "filtered", spec, "all"), TABLE)

    # Before ``/api/plot-data/{task}`` too.
    @router.post("/api/plot-data/join-rows", response_model=None)
    async def join_rows(request: JoinRowsRequest) -> dict | JSONResponse:
        """Write the rows of both tables of the last dry run of a join (`ddviz.compute.joinrows`) as a CSV or Parquet file and return its id and name.

        409 ``no join check`` without a dry run, ``already joined`` after
        the join (`ddviz.server.source.Source.join_rows_task`). Otherwise
        as ``POST /api/plot-data/{task}``.
        """

        async def make() -> JoinRowsTask:
            """Return the task writing the rows."""
            return await source.join_rows_task(request.format, request.columns, request.export)

        return await export(request, make, JOIN_ROWS)

    def overview_of(task: int, tab: str) -> HoverIndex:
        """Return the overview drawn of the tab `tab`, which must be of `task`: 404 ``stale`` otherwise."""
        index = tabs.of(tab).overview
        if index is None or index.out.name != str(task):
            raise HTTPException(404, "stale")
        return index

    @router.post("/api/plot-data/{task}/statistics", response_model=None)
    async def statistics_data(task: int, request: StatisticsDataRequest, tab: Tab = "") -> dict | JSONResponse:
        """Write the statistics of the box plots and bar charts of the overview as a CSV or Parquet file (`ddviz.compute.statstable`) and return its id and name.

        Of the whole plot, whatever the zoom, and of the request's local
        filter, as ``POST /api/plot-data/{task}`` picks its rows: under the
        overview's filter, the overview's boxes and bars as they are
        (`ddviz.server.derive.carried`); under another, found again as a
        new overview of that filter would find them. 409 ``no statistics``
        for a plot that draws no box plot nor bar chart. Otherwise as
        ``POST /api/plot-data/{task}``.
        """
        index = overview_of(task, tab)
        drawn = index.manifest.spec
        if not drawn.box_pairs() and not drawn.bar_pairs():
            raise HTTPException(409, "no statistics")
        filters = await source.filters(request.filters)
        filter_files = {c: source.parts(c) for c in filter_columns(filters)}
        spec = replace(filtered_spec(drawn, filters, filter_files), view=None, selection=None)
        spec = replace(spec, carried=carried(spec, [index.manifest]))

        async def make() -> StatisticsTask:
            """Return the task writing the statistics, once the columns it reads are in the column cache."""
            await source.convert([c for c in spec.files if c not in PSEUDO_COLUMNS], "table")
            return StatisticsTask(request.format, request.export, spec)

        return await export(request, make, STATISTICS)

    @router.post("/api/plot-data/{task}", response_model=None)
    async def plot_data(task: int, request: PlotDataRequest, tab: Tab = "") -> dict | JSONResponse:
        """Write the rows of the overview as a CSV or Parquet file (`ddviz.compute.tasks.plotdata`) and return its id and name.

        The overview, not the view: the file holds the whole plot whatever
        the zoom. Its rows are those of the request's local filter, the
        page's when the save was asked, not the overview's: the page keeps
        an overview of an older filter while zoomed or under the lock of the
        axes, and until the overview of a new filter comes (Issue #438). A
        filter that does not fit the data is 400. A worker of the table's
        pool writes it, sending its progress to ``/api/events`` with the
        page's ``export``; the page then fetches it from
        ``/api/plot-data/file/{id}``.
        """
        # Taken now: a newer overview may replace it meanwhile.
        drawn = overview_of(task, tab).manifest.spec
        filters = await source.filters(request.filters)
        # The filter's parts, which `plot_task` writes if missing.
        filter_files = {c: source.parts(c) for c in filter_columns(filters)}
        spec = filtered_spec(drawn, filters, filter_files)
        return await export(
            request, lambda: plot_task(request, request.rows, spec, request.columns), ""
        )

    @router.get("/api/plot-data/file/{key}")
    async def plot_data_file(key: str) -> FileResponse:
        """Return a file of the plot's data written by ``POST /api/plot-data/{task}``, ``/{task}/statistics``, ``/selection`` or ``/table``, once; its name comes in ``Content-Disposition``."""
        found = exports.pop(key, None)
        if found is None:
            raise HTTPException(404, "unknown file")
        end, name = found
        file = end.out / read_manifest(end.out)["file"]
        return FileResponse(
            file,
            media_type=FORMATS[file.suffix.removeprefix(".")],
            filename=name,
            background=BackgroundTask(end.discard),
        )

    return router
