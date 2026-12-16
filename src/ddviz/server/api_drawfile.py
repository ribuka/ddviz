"""Routes of the file of the drawing settings: build it to save, hand the one opened to the page, tell the kinds of columns (Issue #287).

The page builds no file itself: it sends its drawing settings and the
columns they refer to, and the server adds the input and the kinds of those
columns (`ddviz.shared.drawfile.build`). A browser downloads the answer; the
window adds the paths from where the user saves it
(``ddviz.desktop.window._Api.save_draw_file``). A file opened on the
window's chooser comes back to the page of the input it loaded through
``/api/initial-draw``. ``/api/draw-file/source`` tells the window the input
a file opened from the graph is compared with (Issue #765).
"""

from __future__ import annotations

import importlib.metadata
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, HTTPException
from fastapi.responses import JSONResponse

from ddviz.server.models import ColumnKindsRequest, DrawFileRequest
from ddviz.server.source import Source
from ddviz.server.transforms import Transform
from ddviz.shared.drawfile import build, column_kind, default_name
from ddviz.shared.flagexpr import missing_text


async def _kinds(source: Source, names: list[str]) -> dict[str, str | None]:
    """Return the kind of each of `names` in the input (`column_kind`), None for a column it lacks."""
    schema = {c["name"]: c for c in await source.schema()}
    return {name: column_kind(schema[name]) if name in schema else None for name in names}


def _join(source: Source) -> dict | None:
    """Return the join the input took, as the file of the drawing settings keeps it (`build`), or None without one."""
    join = source.joined
    if join is None:
        return None
    return {
        "paths": [str(Path(p).absolute()) for p in join.right.paths],
        "recursive": join.right.recursive,
        "kind": join.kind,
        "keys": join.keys,
        "columns": join.columns,
        "same_names": join.same_names,
    }


def _paths(source: Source) -> list[str]:
    """Return the input's absolute paths, as the file of the drawing settings keeps them (``source.paths``)."""
    return [str(Path(p).absolute()) for p in source.paths]


def _flags(source: Source) -> list[dict]:
    """Return the input's flag columns and transformations of columns in the order made, as the file of the drawing settings keeps them (``source.flags``)."""
    return [f.definition() if isinstance(f, Transform) else {**f.definition(), "name": f.name} for f in source.made]


def drawfile_router(source: Source, initial_draw: dict | None) -> APIRouter:
    """Return the routes of the file of the drawing settings.

    Parameters
    ----------
    source : Source
        The input loaded.
    initial_draw : dict or None
        The content of the file opened with the input on the window's
        chooser, which the page applies once loaded; None otherwise.

    Returns
    -------
    fastapi.APIRouter
        The routes.
    """
    router = APIRouter()

    @router.get("/api/initial-draw")
    async def initial() -> dict | None:
        """Return the file of the drawing settings opened with the input, or null."""
        return initial_draw

    @router.get("/api/draw-file/source")
    async def draw_source() -> dict:
        """Return the input as a file of the drawing settings keeps it: ``{paths, recursive, join, flags}``.

        The window compares a file of the drawing settings opened from the
        graph with it, to open the file in a new graph tab when it is of
        the same data (``ddviz.desktop.drawtab.same_data``).
        """
        return {"paths": _paths(source), "recursive": source.recursive, "join": _join(source), "flags": _flags(source)}

    @router.post("/api/column-kinds")
    async def column_kinds(request: ColumnKindsRequest) -> dict:
        """Return the kind of each column asked for (`ddviz.shared.drawfile.column_kind`), null for one the input lacks."""
        return await _kinds(source, request.names)

    @router.post("/api/draw-file")
    async def draw_file(request: DrawFileRequest) -> JSONResponse:
        """Return the file of the drawing settings sent, with the input and the kinds of the columns.

        ``source.relative`` is null, and so is ``source.join.relative``: the
        server does not know where it is saved. ``source.join`` is the join
        the input took, null without one; ``source.flags`` its flag columns
        and the transformations of its columns (Issue #632) in the order
        made. ``Content-Disposition`` names its default file.

        """
        kinds = await _kinds(source, request.columns)
        unknown = [name for name, kind in kinds.items() if kind is None]
        if unknown:
            raise HTTPException(400, missing_text(unknown))
        paths = _paths(source)
        content = build(
            request.settings,
            kinds,
            paths,
            source.recursive,
            None,
            importlib.metadata.version("ddviz"),
            join=_join(source),
            flags=_flags(source),
        )
        name = default_name(Path(paths[0]), Path(paths[0]).is_dir())
        return JSONResponse(
            content,
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(name)}"},
        )

    return router
