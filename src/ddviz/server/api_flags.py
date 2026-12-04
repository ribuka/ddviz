"""Routes of the flag columns (Issue #387, #404, #414, #464): make one from a column and a condition, from an expression or from the selected rows, check an expression, list what an expression may be written with, and remove one (`ddviz.server.source.Source`)."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException

from ddviz.server.models import (
    FlagDeleteRequest,
    FlagExpressionRequest,
    FlagRequest,
    SelectionFlagRequest,
    SelectionFlagRestore,
)
from ddviz.server.results import Results
from ddviz.server.source import Source
from ddviz.shared.flagallowed import allow_list


def flags_router(source: Source, results: Results) -> APIRouter:
    """Return the routes of the flag columns.

    Parameters
    ----------
    source : Source
        The input.
    results : Results
        The results drawn now, whose selection layer a flag of the selected
        rows is made from.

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
    async def create_selection(request: SelectionFlagRequest) -> dict:
        """Make a flag of the selected rows, or paint them over on the flag of the selected rows of the name; 409 ``no selection`` without a selection layer.

        The rows are those the selection layer's spec picks when asked, as
        ``POST /api/plot-data/selection`` writes them.
        """
        layer = results.layer
        if layer is None:
            raise HTTPException(409, "no selection")
        return await source.create_selection_flag(layer.spec, request.label, request.base, request.name)

    @router.post("/api/flags/selection/restore")
    async def restore_selection(request: SelectionFlagRestore) -> dict:
        """Make again a flag of the selected rows of a file of the drawing settings and return its name."""
        steps = [(step.label, step.spec) for step in request.steps]
        return {"name": await source.restore_selection_flag(request.name, request.base, steps)}

    @router.get("/api/flags/allowed")
    async def allowed() -> dict:
        """Return the allow list of the flags by expression, with what each item does and what may not be written."""
        return allow_list()

    @router.post("/api/flags/delete")
    async def delete(request: FlagDeleteRequest) -> dict:
        """Remove a flag column."""
        await source.delete_flag(request.name)
        return {}

    return router
