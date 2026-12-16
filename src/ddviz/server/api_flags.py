"""Routes of the flag columns (Issue #387, #404, #414, #464, #538, #680): make one from a column and a condition, from an expression, from the selected rows, of the duplicates of columns (and cancel that) or from a card of the local filter, check an expression, list what an expression may be written with, and remove one (`ddviz.server.source.Source`)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ddviz.server.models import (
    DuplicateFlagRequest,
    FilterFlagRequest,
    FlagDeleteRequest,
    FlagExpressionRequest,
    FlagRequest,
    SelectionFlagRequest,
    SelectionFlagRestore,
)
from ddviz.server.results import TabResults
from ddviz.server.source import Source
from ddviz.server.tabheader import Tab
from ddviz.shared.flagallowed import allow_list


def flags_router(source: Source, tabs: TabResults) -> APIRouter:
    """Return the routes of the flag columns.

    Parameters
    ----------
    source : Source
        The input.
    tabs : TabResults
        The results of each graph tab, whose selection layer a flag of the
        selected rows is made from: that of the tab the request names
        (`ddviz.server.tabheader`).

    Returns
    -------
    fastapi.APIRouter
        The routes.
    """
    router = APIRouter()

    @router.post("/api/flags")
    async def create(request: FlagRequest) -> dict:
        """Add a flag column after the others and return its name."""
        return {
            "name": await source.create_flag(
                request.column, request.op, request.value, request.labels, request.name
            )
        }

    @router.post("/api/flags/check")
    async def check(request: FlagExpressionRequest) -> dict:
        """Return whether a flag by expression can be made, or what is wrong and where."""
        return await source.check_expression_flag(request.expr, request.name)

    @router.post("/api/flags/expression")
    async def create_expression(request: FlagExpressionRequest) -> dict:
        """Add a flag by expression after the others, its parts written, and return its name."""
        return {"name": await source.create_expression_flag(request.expr, request.name)}

    @router.post("/api/flags/selection")
    async def create_selection(request: SelectionFlagRequest, tab: Tab = "") -> dict:
        """Make a flag of the selected rows, or paint them over on the flag of the selected rows of the name; 409 ``no selection`` without a selection layer.

        The rows are those the selection layer's spec picks when asked, as
        ``POST /api/plot-data/selection`` writes them.
        """
        layer = tabs.of(tab).layer
        if layer is None:
            raise HTTPException(409, "no selection")
        return await source.create_selection_flag(layer.spec, request.label, request.base, request.name)

    @router.post("/api/flags/selection/restore")
    async def restore_selection(request: SelectionFlagRestore) -> dict:
        """Make again a flag of the selected rows of a file of the drawing settings and return its name."""
        steps = [step.model_dump() for step in request.steps]
        return {"name": await source.restore_selection_flag(request.name, request.base, steps)}

    @router.post("/api/flags/filter")
    async def create_filter(request: FilterFlagRequest) -> dict:
        """Add a flag of a card of the local filter after the others and return its name."""
        return {"name": await source.create_filter_flag(request.filter, request.labels, request.name)}

    @router.get("/api/flags/allowed")
    async def allowed() -> dict:
        """Return the allow list of the flags by expression, with what each item does and what may not be written."""
        return allow_list()

    router.include_router(_duplicate_router(source))

    @router.post("/api/flags/delete")
    async def delete(request: FlagDeleteRequest) -> dict:
        """Remove a flag column."""
        await source.delete_flag(request.name)
        return {}

    return router


def _duplicate_router(source: Source) -> APIRouter:
    """Return the routes of the flags of duplicates (Issue #538): make one, and cancel the one being made.

    Parameters
    ----------
    source : Source
        The input.

    Returns
    -------
    fastapi.APIRouter
        The routes.
    """
    router = APIRouter()

    @router.post("/api/flags/duplicate")
    async def create_duplicate(request: DuplicateFlagRequest) -> dict:
        """Add a flag of duplicates after the others, its parts written, and return its name; 409 ``cancelled`` when cancelled."""
        return {"name": await source.create_duplicate_flag(request.columns, request.labels, request.name)}

    @router.post("/api/flags/duplicate/cancel", status_code=204)
    async def cancel_duplicate() -> None:
        """Cancel the flag of duplicates being made, which answers 409 ``cancelled``; nothing when none runs (`ddviz.server.source.Source.cancel_running`)."""
        await source.cancel_running()

    return router
