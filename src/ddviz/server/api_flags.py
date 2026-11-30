"""Routes of the flag columns (Issue #387): make one from a column and a condition, and remove one (`ddviz.server.source.Source.create_flag`, `delete_flag`)."""

from __future__ import annotations

from fastapi import APIRouter

from ddviz.server.models import FlagDeleteRequest, FlagRequest
from ddviz.server.source import Source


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

    @router.post("/api/flags/delete")
    async def delete(request: FlagDeleteRequest) -> dict:
        """Remove a flag column."""
        await source.delete_flag(request.name)
        return {}

    return router
