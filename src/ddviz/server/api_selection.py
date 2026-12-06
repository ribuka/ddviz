"""Routes of the selection: a box drawn on a panel selects rows, and the table lists them.

A worker aggregates the selected rows as a layer over the drawn result. The
table's tasks run in a pool of their own, so that reading a page never kills
an aggregation.
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import asdict

from fastapi import APIRouter, HTTPException

from ddviz.server.broker import TaskBroker
from ddviz.server.derive import box_selection, selection_spec
from ddviz.server.errors import ensure_done
from ddviz.server.exporting import Exporting
from ddviz.server.figure import selection_hists
from ddviz.server.models import SelectionRequest
from ddviz.server.results import Layer, Results
from ddviz.server.source import Source
from ddviz.shared.manifest import SelectionManifest
from ddviz.shared.tasks import SelectionTask, TableTask

# Rows of a page of the selection table.
TABLE_PAGE = 100
# Most columns of the selection table read at once.
TABLE_MAX_COLUMNS = 200


def selection_router(  # noqa: C901
    source: Source, results: Results, broker: TaskBroker, exporting: Exporting
) -> APIRouter:
    """Return the routes of the selection and its table.

    Parameters
    ----------
    source : Source
        The file plotted.
    results : Results
        The drawn results and the selection over them.
    broker : TaskBroker
        Runs the selection and table tasks.
    exporting : Exporting
        The export of the plot's data running in the table's pool: the
        table's pages wait for it (409 ``exporting``).

    Returns
    -------
    fastapi.APIRouter
        The routes.
    """
    router = APIRouter()

    @router.post("/api/selection")
    async def select(request: SelectionRequest) -> dict:
        """Aggregate the selected rows as a layer over a drawn result."""
        index = results.opened(request.task)
        if index is None:
            raise HTTPException(409, "stale")
        manifest = index.manifest
        if request.panel is not None:
            try:
                selection = box_selection(
                    manifest, request.panel, request.x_range, request.y_range
                )
            except ValueError as error:
                raise HTTPException(400, str(error)) from error
        elif results.selection is not None:
            selection = results.selection
        else:
            raise HTTPException(409, "no selection")
        spec = selection_spec(manifest, selection)
        plot_id = results.plot_id
        started = time.perf_counter()
        end = await broker.run(SelectionTask(spec))
        if end.type == "cancelled" or results.plot_id != plot_id:
            end.discard()
            raise HTTPException(409, "cancelled")
        ensure_done(end)
        layer = SelectionManifest.read(end.out)
        results.set_layer(Layer(end.out, spec, layer.images, layer.rows), selection)
        return {
            "task": end.task_id,
            "base": request.task,
            "images": layer.images,
            "rows": layer.rows,
            # The bars of the selected rows of a figure of X alone, per panel.
            "hists": selection_hists(manifest, layer.hists)
            if manifest.spec.hist_only()
            else None,
            "selection": asdict(selection),
            "task_seconds": time.perf_counter() - started,
        }

    @router.delete("/api/selection")
    async def deselect() -> dict:
        """Forget the selection."""
        results.clear_selection()
        return {}

    @router.get("/api/table")
    async def table(offset: int = 0, col_offset: int = 0, col_limit: int = 50) -> dict:
        """Return a page of the selected rows, the columns of a window of the table (`_table_order`)."""
        layer = results.layer
        if layer is None:
            raise HTTPException(409, "no selection")
        first, order = _table_order(layer, await source.schema())
        window = order[col_offset : col_offset + min(col_limit, TABLE_MAX_COLUMNS)]
        # The export of the plot's data runs in the same pool: a page now
        # would kill it.
        if exporting.active:
            raise HTTPException(409, "exporting")
        # Columns not converted yet are read from the source files: a page
        # is a few rows, and converting 50 columns of 100M rows would take
        # about 20s. A flag column is converted first, from the column it
        # cuts (`ddviz.server.source.Source.convert_flags`).
        await source.convert_flags(window, "table")

        missing = await asyncio.to_thread(source.missing, window)
        parts = {c: source.parts(c) for c in window if c not in missing}
        task = TableTask(
            layer.spec,
            offset,
            TABLE_PAGE,
            window,
            parts,
            source.source_files([c for c in window if c in missing]),
        )
        end = await broker.run(task, "table")

        ensure_done(end)
        page = end.take()
        if results.layer is not layer:
            raise HTTPException(409, "stale")
        return {
            "rows": layer.rows,
            "offset": offset,
            "page_size": TABLE_PAGE,
            "index": page["index"],
            "total_columns": len(order),
            "col_offset": col_offset,
            "columns": page["columns"],
            "plot_columns": len(first),
        }

    @router.get("/api/table/position")
    async def table_position(column: str) -> dict:
        """Return where the table shows a column, as `col_offset` counts, and its columns.

        The column list orders the columns otherwise, and the page knows the
        names of the chunks it fetched only: it asks here to jump to one.
        The schema answers it, without a worker, even during an export.
        """
        return _table_position(results.layer, await source.schema(), column)

    return router


def _table_order(layer: Layer, schema: list[dict]) -> tuple[list[str], list[str]]:
    """Return the plot's columns, and every column in the table's order.

    The table shows the plot's columns first, then the others in the
    source's order.
    """
    first = list(dict.fromkeys(layer.spec.hover))
    return first, first + [c["name"] for c in schema if c["name"] not in first]


def _table_position(layer: Layer | None, schema: list[dict], column: str) -> dict:
    """Return the table's index of `column` and its count of columns.

    Raises 409 ``no selection`` without a selection, and 404 ``unknown
    column`` for a name the table does not show.
    """
    if layer is None:
        raise HTTPException(409, "no selection")
    _, order = _table_order(layer, schema)
    if column not in order:
        raise HTTPException(404, "unknown column")
    return {"position": order.index(column), "total_columns": len(order)}
