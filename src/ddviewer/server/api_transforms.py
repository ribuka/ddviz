"""Routes of the transforms (`ddviewer.server.transforms.Transforms`).

``GET /api/transforms`` lists them; ``POST /api/transforms/expression/check``
and ``POST /api/transforms/expression`` (``{"expr", "name"}``) check and
make a column by expression; ``POST /api/transforms/cancel`` kills the
transform being made (204); ``DELETE /api/transforms/{id}`` removes one
(204). A refusal is ``{"detail": <what is wrong>}`` with its status, and
for a column by expression also ``"start"`` and ``"end"``.
"""

from __future__ import annotations

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from ddviewer.server.transforms import TransformError, Transforms


class ExpressionRequest(BaseModel):
    """Body of the routes of a column by expression: the expression (`ddcommon.shared.flagexpr`) and the column's name, as written."""

    expr: str
    name: str


def _refusal(error: TransformError, expression: bool = False) -> JSONResponse:
    """Return the answer of a refused request: ``{"detail"}``, with ``"start"`` and ``"end"`` for an expression's 400."""
    body: dict = {"detail": error.detail}
    if expression and error.status == 400:
        body |= {"start": error.start, "end": error.end}
    return JSONResponse(body, status_code=error.status)


def transforms_router(transforms: Transforms) -> APIRouter:
    """Return the routes of the transforms.

    Parameters
    ----------
    transforms : Transforms
        The list and its requests.

    Returns
    -------
    fastapi.APIRouter
        The routes.
    """
    router = APIRouter()

    @router.get("/api/transforms")
    async def listed() -> dict:
        return {"transforms": transforms.listed()}

    @router.post("/api/transforms/expression/check", response_model=None)
    async def check(request: ExpressionRequest) -> dict | JSONResponse:
        try:
            return await transforms.check_expression(request.expr, request.name)
        except TransformError as error:
            return _refusal(error)

    @router.post("/api/transforms/expression", response_model=None)
    async def create(request: ExpressionRequest) -> dict | JSONResponse:
        try:
            return await transforms.create_expression(request.expr, request.name)
        except TransformError as error:
            return _refusal(error, expression=True)

    @router.post("/api/transforms/cancel", status_code=204)
    async def cancel() -> Response:
        await transforms.cancel()
        return Response(status_code=204)

    @router.delete("/api/transforms/{transform_id}", status_code=204, response_model=None)
    async def remove(transform_id: int) -> Response | JSONResponse:
        try:
            transforms.remove(transform_id)
        except TransformError as error:
            return _refusal(error)
        return Response(status_code=204)

    return router
