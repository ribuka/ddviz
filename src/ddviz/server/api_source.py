"""Routes of the file's columns: the schema, the column search, the filter pane's summaries, the search of a column's levels and the check of an expression filter."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, HTTPException

from ddviz.server.columns import search_columns
from ddviz.server.flags import FilterFlag, SelectionFlag
from ddviz.server.models import FilterCheckRequest, SummariesRequest
from ddviz.server.source import Source


def source_router(source: Source, max_listed: Callable[[], int]) -> APIRouter:
    """Return the routes of the file's columns.

    Parameters
    ----------
    source : Source
        The file plotted.
    max_listed : callable
        Returns the most matching columns the search returns
        (``columns.max_listed`` of the settings in effect), read by each search.

    Returns
    -------
    fastapi.APIRouter
        The routes.
    """
    router = APIRouter()

    @router.get("/api/schema")
    async def schema() -> list:
        """Return the columns of the file, reading them on the first request (Load)."""
        return await source.schema()

    @router.get("/api/source")
    async def input_files() -> dict:
        """Return the input after Load: its files, rows and the columns cast to a common type.

        ``"casts"`` lists the columns whose type differs between the files,
        with their types and the type they are read as; the page tells them
        once after Load. ``"join"`` is the join the input took
        (`ddviz.server.source.Source.join_info`), or null. ``"transforms"``
        lists the transformations of columns in the order made, ``{"column",
        "expr"}`` each (Issue #632): a favorite keeps them, and a page loaded
        again does not make those of the file of the drawing settings again.
        """
        await source.schema()
        return {
            "paths": source.paths,
            "files": len(source.files),
            "rows": sum(source.rows),
            "casts": source.casts,
            "join": source.join_info(),
            "transforms": [{"column": t.column, "expr": t.expr} for t in source.transforms],
        }

    @router.get("/api/columns")
    async def columns(
        q: str = "",
        kind: str | None = None,
        min_share: float | None = None,
        order: str = "file",
        exact: str | None = None,
    ) -> dict:
        """Return the first `max_listed` columns whose names hold every word of `q` (`ddviz.server.columns`).

        A column named `exact` comes first (the join dialog's key fields).

        ``"shares"`` tells whether the non-null values are counted
        yet: ``"pending"``, ``"done"`` or ``"failed"``. ``"flags"`` holds
        the definition of each flag column, ``{"column", "op", "value", "labels"}``
        by name, which the column list's mark tells (Issue #387, #403); a
        flag of the selected rows, ``{"kind": "selection", "base", "labels"}``
        with the value of each step and no spec (Issue #464).
        ``"transforms"`` holds the expression of the last transformation of
        each column transformed by name, which its mark tells (Issue #632).
        """
        try:
            found = search_columns(
                await source.schema(),
                q,
                kind,
                max_listed(),
                source.nonnull_counts(),
                min_share,
                order,
                exact,
                {t.column for t in source.transforms},
            )
        except ValueError as error:
            raise HTTPException(400, str(error)) from error
        flags = {f.name: f.listed() if isinstance(f, SelectionFlag | FilterFlag) else f.definition() for f in source.flags}
        return {**found, "shares": source.shares_state, "flags": flags, "transforms": source.transforms_listed()}


    @router.get("/api/summary")
    async def summary(column: str) -> dict:
        """Return what the filter pane shows of a column (`ddviz.compute.summary`), over every row."""
        return _one(await source.summaries([column]), column)

    @router.post("/api/summaries")
    async def summaries(request: SummariesRequest) -> dict:
        """Return the summaries of columns at once, for the cards of drawing settings (`ddviz.server.source.Source.summaries`).

        ``"summaries"`` holds each column's summary, as `/api/summary`
        gives it; ``"errors"`` holds ``{"status", "detail"}`` of each other
        column, as `/api/summary` would fail. An empty list is 400.
        """
        if not request.columns:
            raise HTTPException(400, "no columns")
        return await source.summaries(request.columns)

    @router.get("/api/filter-levels")
    async def filter_levels(column: str, q: str = "", order: str = "name") -> dict:
        """Return the first 100 levels of a categorical column that hold every word of `q`, by name or count (`ddviz.compute.levelindex`).

        ``"levels"`` is None for a column with too many levels to search;
        ``"n_levels"`` is then exact or an estimate.
        """
        return await source.filter_levels(column, q, order)

    @router.post("/api/filters/check")
    async def check_filter(request: FilterCheckRequest) -> dict:
        """Return whether rows can be filtered by an expression, with the columns it reads, or what is wrong and where (Issue #633)."""
        return await source.check_filter(request.expr)

    return router


def _one(found: dict, column: str) -> dict:
    """Return a column's summary of an answer of `Source.summaries`, or raise its error."""
    error = found["errors"].get(column)
    if error is not None:
        raise HTTPException(error["status"], error["detail"])
    return found["summaries"][column]
