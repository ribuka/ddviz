"""Routes of the selection: a box drawn on a panel selects rows.

A worker aggregates the selected rows as a layer over the drawn result. The
table of the selected rows has its routes in `ddviz.server.api_table`; a new
box, once it is the selection, and the end of the selection remove the
caches of the tables no graph tab shows
(`ddviz.server.source.Source.clear_table_caches`).
"""

from __future__ import annotations

import time
from dataclasses import asdict
from pathlib import Path

from fastapi import APIRouter, HTTPException

from ddviz.server.broker import TaskBroker
from ddviz.server.derive import box_selection, selection_spec
from ddviz.server.errors import ensure_done
from ddviz.server.figure import selection_hists
from ddviz.server.models import SelectionRequest
from ddviz.server.results import Layer, TabResults
from ddviz.server.source import Source
from ddviz.server.tabheader import Tab
from ddviz.shared.manifest import PlotManifest, SelectionManifest
from ddviz.shared.tasks import SelectionTask


def _answer(manifest: PlotManifest, base: int, out: Path, layer: SelectionManifest, started: float) -> dict:
    """Return the answer of a selection: its layer (in `out`) over the result of task `base`, whose manifest is `manifest`."""
    return {
        "task": int(out.name),
        "base": base,
        "images": layer.images,
        "rows": layer.rows,
        # The bars of the selected rows of a figure of X alone, per panel.
        "hists": selection_hists(manifest, layer.hists) if manifest.spec.hist_only() else None,
        "selection": asdict(layer.selection),
        "task_seconds": time.perf_counter() - started,
    }


def selection_router(source: Source, tabs: TabResults, broker: TaskBroker) -> APIRouter:
    """Return the routes of the selection.

    Parameters
    ----------
    source : Source
        The file plotted.
    tabs : TabResults
        The drawn results of each graph tab and the selection over them.
    broker : TaskBroker
        Runs the selection tasks.

    Returns
    -------
    fastapi.APIRouter
        The routes.
    """
    router = APIRouter()

    @router.post("/api/selection")
    async def select(request: SelectionRequest, tab: Tab = "") -> dict:
        """Aggregate the selected rows as a layer over a drawn result of a tab.

        The layer the tab holds of the same selection over the same result
        answers without a task: a graph tab shown again asks for its
        selection again (docs/spec/ui-state.md, "グラフのタブ").
        """
        results = tabs.of(tab)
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
        started = time.perf_counter()
        kept = results.layer
        if kept is not None and kept.spec == spec and results.selection == selection:
            return _answer(manifest, request.task, kept.out, SelectionManifest.read(kept.out), started)
        plot_id = results.plot_id
        end = await broker.run(SelectionTask(spec))
        if end.type == "cancelled" or results.plot_id != plot_id:
            end.discard()
            raise HTTPException(409, "cancelled")
        ensure_done(end)
        layer = SelectionManifest.read(end.out)
        results.set_layer(Layer(end.out, spec, layer.images, layer.rows), selection)
        if request.panel is not None:
            # Only now the old selection is no longer read (Issue #782).
            await source.clear_table_caches(tabs.tables)
        return _answer(manifest, request.task, end.out, layer, started)

    @router.delete("/api/selection")
    async def deselect(tab: Tab = "") -> dict:
        """Forget the selection of a tab."""
        tabs.of(tab).clear_selection()
        await source.clear_table_caches(tabs.tables)
        return {}

    return router
