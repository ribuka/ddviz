"""Routes of the transforms (`ddviewer.server.transforms.Transforms`).

``GET /api/transforms`` lists them; ``POST /api/transforms/expression/check``
and ``POST /api/transforms/expression`` (``{"expr", "name"}``) check and
make a column by expression; ``POST /api/transforms/replace/check`` and
``POST /api/transforms/replace`` (``{"column", "expr"}``) check and make a
replacement of a column; ``POST /api/transforms/duplicate``
(``{"columns", "labels", "name"}``) makes a flag of duplicates; ``GET
/api/transforms/columns`` lists the columns a transform may read (``{"columns"}``,
in the table's order); ``POST /api/transforms/join/source`` (``{"path"}``)
reads the joined table and ``POST /api/transforms/join`` (``{"kind",
"keys"}``) joins it; ``GET /api/transforms/save`` tells the file a save
offers first (``{"path"}``) and ``POST /api/transforms/save`` (``{"path",
"overwrite"}``) writes the table to a file; ``POST /api/transforms/cancel``
kills the transform being made or the save (204); ``DELETE
/api/transforms/{id}`` removes one (204). A refusal is ``{"detail": <what is wrong>}`` with its status, and
for a column by expression or a replacement also ``"start"`` and ``"end"``.
"""

from __future__ import annotations

from fastapi import APIRouter, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from ddviewer.server import save
from ddviewer.server.transforms import TransformError, Transforms


class ExpressionRequest(BaseModel):
    """Body of the routes of a column by expression: the expression (`ddcommon.shared.flagexpr`) and the column's name, as written."""

    expr: str
    name: str


class ReplaceRequest(BaseModel):
    """Body of the routes of a replacement of a column: the column replaced and the expression of its values (`ddcommon.shared.flagexpr`), as written."""

    column: str
    expr: str


class DuplicateRequest(BaseModel):
    """Body of the route of a flag of duplicates: the columns chosen, the values of the rows duplicated and of the others (null for the defaults), and the column's name (null or blank for the default)."""

    columns: list[str]
    labels: tuple[str, str] | None = None
    name: str | None = None


class JoinSourceRequest(BaseModel):
    """Body of the route that reads the joined table: its Parquet file or folder."""

    path: str


class JoinKey(BaseModel):
    """A pair of keys of a join: a column of the table and one of the joined table."""

    left: str
    right: str


class JoinRequest(BaseModel):
    """Body of the route of a join: ``"key"`` or ``"rows"`` (any text, refused when unknown), and the pairs of keys of a join by keys."""

    kind: str
    keys: list[JoinKey] = []


class SaveRequest(BaseModel):
    """Body of the route of a save: the file to write, an absolute path, and whether a file there may be replaced."""

    path: str
    overwrite: bool = False


def _refusal(error: TransformError, expression: bool = False) -> JSONResponse:
    """Return the answer of a refused request: ``{"detail"}``, with ``"start"`` and ``"end"`` for an expression's 400."""
    body: dict = {"detail": error.detail}
    if expression and error.status == 400:
        body |= {"start": error.start, "end": error.end}
    return JSONResponse(body, status_code=error.status)


def _add_expression_routes(router: APIRouter, transforms: Transforms) -> None:
    """Add the routes that check and make a column by expression to `router`."""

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


def _add_replace_routes(router: APIRouter, transforms: Transforms) -> None:
    """Add the routes that check and make a replacement of a column to `router`."""

    @router.post("/api/transforms/replace/check", response_model=None)
    async def check(request: ReplaceRequest) -> dict | JSONResponse:
        try:
            return await transforms.check_replace(request.column, request.expr)
        except TransformError as error:
            return _refusal(error)

    @router.post("/api/transforms/replace", response_model=None)
    async def replace(request: ReplaceRequest) -> dict | JSONResponse:
        try:
            return await transforms.create_replace(request.column, request.expr)
        except TransformError as error:
            return _refusal(error, expression=True)


def _add_duplicate_routes(router: APIRouter, transforms: Transforms) -> None:
    """Add the routes of a flag of duplicates to `router`: the columns it may read, and its making."""

    @router.get("/api/transforms/columns")
    async def columns() -> dict:
        return {"columns": await transforms.readable_columns()}

    @router.post("/api/transforms/duplicate", response_model=None)
    async def duplicate(request: DuplicateRequest) -> dict | JSONResponse:
        labels = None if request.labels is None else list(request.labels)
        try:
            return await transforms.create_duplicate(request.columns, labels, request.name)
        except TransformError as error:
            return _refusal(error)


def _add_join_routes(router: APIRouter, transforms: Transforms) -> None:
    """Add the routes of a join to `router`: reading the joined table, and the join."""

    @router.post("/api/transforms/join/source", response_model=None)
    async def source(request: JoinSourceRequest) -> dict | JSONResponse:
        try:
            return await transforms.load_join_source(request.path)
        except TransformError as error:
            return _refusal(error)

    @router.post("/api/transforms/join", response_model=None)
    async def join(request: JoinRequest) -> dict | JSONResponse:
        keys = [k.model_dump() for k in request.keys]
        try:
            return await transforms.create_join(request.kind, keys)
        except TransformError as error:
            return _refusal(error)


def _add_save_routes(router: APIRouter, transforms: Transforms, opened: str) -> None:
    """Add the routes of a save to `router`: the file it offers first, and the save."""

    @router.get("/api/transforms/save")
    async def offered() -> dict:
        return {"path": save.default_path(opened)}

    @router.post("/api/transforms/save", response_model=None)
    async def write(request: SaveRequest) -> dict | JSONResponse:
        try:
            return await transforms.save(request.path, request.overwrite)
        except TransformError as error:
            return _refusal(error)


def transforms_router(transforms: Transforms, opened: str) -> APIRouter:
    """Return the routes of the transforms.

    Parameters
    ----------
    transforms : Transforms
        The list and its requests.
    opened : str
        The opened Parquet file or folder, which names the file a save
        offers first.

    Returns
    -------
    fastapi.APIRouter
        The routes.
    """
    router = APIRouter()

    @router.get("/api/transforms")
    async def listed() -> dict:
        return {"transforms": transforms.listed()}

    _add_expression_routes(router, transforms)
    _add_replace_routes(router, transforms)
    _add_duplicate_routes(router, transforms)
    _add_join_routes(router, transforms)
    _add_save_routes(router, transforms, opened)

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
