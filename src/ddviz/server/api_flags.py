"""Routes of the flag columns (Issue #387, #404, #414): make one from a column and a condition or from an expression, check an expression, list what an expression may be written with, and remove one (`ddviz.server.source.Source`)."""

from __future__ import annotations

from fastapi import APIRouter

from ddviz.server.models import FlagDeleteRequest, FlagExpressionRequest, FlagRequest
from ddviz.server.source import Source
from ddviz.shared.flagallowed import allow_list


def flags_router(source: Source) -> APIRouter:
    """Return the routes of the flag columns.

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
