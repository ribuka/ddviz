"""Routes of the selection: a box drawn on a panel selects rows.

A worker aggregates the selected rows as a layer over the drawn result. The
table of the selected rows has its routes in `ddviz.server.api_table`; a new
box and the end of the selection empty the directory of its caches
(`ddviz.server.source.Source.clear_table_caches`).
"""

from __future__ import annotations

import time
from dataclasses import asdict

from fastapi import APIRouter, HTTPException

from ddviz.server.broker import TaskBroker
from ddviz.server.derive import box_selection, selection_spec
from ddviz.server.errors import ensure_done
from ddviz.server.figure import selection_hists
from ddviz.server.models import SelectionRequest
from ddviz.server.results import Layer, Results
from ddviz.server.source import Source
from ddviz.shared.manifest import SelectionManifest
from ddviz.shared.tasks import SelectionTask


def selection_router(source: Source, results: Results, broker: TaskBroker) -> APIRouter:
    """Return the routes of the selection.

    Parameters
    ----------
    source : Source
        The file plotted.
    results : Results
        The drawn results and the selection over them.
    broker : TaskBroker
        Runs the selection tasks.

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
            await source.clear_table_caches()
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
        await source.clear_table_caches()
        return {}

    return router
