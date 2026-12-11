"""Routes of the columns transformed (Issue #632): check a transformation, transform a column, and restore it (`ddviz.server.source.Source`)."""

from __future__ import annotations

from fastapi import APIRouter

from ddviz.server.models import TransformRequest, TransformRestoreRequest
from ddviz.server.source import Source


def transforms_router(source: Source) -> APIRouter:
    """Return the routes of the columns transformed.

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

    @router.post("/api/transforms/check")
    async def check(request: TransformRequest) -> dict:
        """Return whether a column can be transformed by an expression, or what is wrong and where."""
        return await source.check_transform(request.column, request.expr)

    @router.post("/api/transforms")
    async def transform(request: TransformRequest) -> dict:
        """Transform a column by an expression, its parts written."""
        await source.transform(request.column, request.expr)
        return {}

    @router.post("/api/transforms/restore")
    async def restore(request: TransformRestoreRequest) -> dict:
        """Remove the last transformation of a column: it holds the values before it again."""
        await source.restore(request.column)
        return {}

    return router
