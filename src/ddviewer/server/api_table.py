"""Routes of the large table: `awesome_datatable_large`'s requests, each answered by a child process.

``GET /api/table/info`` answers ``TableInfo``; ``POST /api/table/read``
(``ReadRequest``) answers ``ReadResponse``; ``POST /api/table/stats``
(``ColumnStatsRequest``) answers ``ColumnStatsResponse``; a read or summary
killed by a newer one of its pool or by ``POST /api/table/cancel``
(``CancelRequest``, answered 204 without a body, which the page does not
read) answers ``{"seq": n, "cancelled": true}``. A body that is not the
request (checked with the package's ``from_json``), or a request that does
not fit the table (an expression filter refused among them), is 400
``{"error": <the error>}``, which the page's table reads (it drops an
expression filter refused and tells the page why); a child that fails is
500 ``{"detail": <its message>}``.

``POST /api/table/filter/check`` (``{"expr"}``, Issue #579) answers whether
the rows can be filtered by an expression, as a read would check it:
``{"ok": true}`` or ``{"ok": false, "message", "start", "end"}``. It runs
in the ``stats`` pool: not in ``transform``'s, so that it neither waits for
nor kills a transform being made, nor in ``table``'s, so that it does not
kill a read. A summary and a check kill each other; the one killed answers
409 ``{"detail": "cancelled"}``.
"""

from __future__ import annotations

import json
from collections.abc import Callable

from awesome_datatable_large import CancelRequest, ColumnStatsRequest, ReadRequest
from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import JSONResponse

from ddviewer.server.broker import Pool, TableBroker
from ddviewer.shared.tasks import Op, TableTask

#: Builds the task of a request: its op and the request as JSON.
MakeTask = Callable[[Op, dict], TableTask]


async def _body(request: Request) -> object:
    """Return the request's body as JSON.

    Raises
    ------
    ValueError
        If the body is not JSON.
    """
    try:
        return json.loads(await request.body())
    except ValueError as error:
        raise ValueError(f"the body is not JSON: {error}") from error


def _detail(error: object, status: int) -> JSONResponse:
    """Return an error answer ``{"detail": <error>}``."""
    return JSONResponse({"detail": str(error)}, status_code=status)


def _bad_request(error: object) -> JSONResponse:
    """Return the answer of a request refused, ``{"error": <error>}`` with 400, as the page's table reads it."""
    return JSONResponse({"error": str(error)}, status_code=400)


def _answer(end: dict, seq: int) -> dict | JSONResponse:
    """Return the answer of a read or summary from its task's last message."""
    if end["type"] == "cancelled":
        return {"seq": seq, "cancelled": True}
    if end["type"] == "error":
        return _detail(end["message"], 500)
    answer = end["answer"]
    if "error" in answer:
        return _bad_request(answer["error"])
    return answer["response"]


class TableAnswers:
    """The routes' handlers, with the table's columns kept once read until the transforms change (`forget`).

    Parameters
    ----------
    broker : TableBroker
        Runs the tasks.
    make_task : callable
        Builds a task for the dataset (`MakeTask`).
    """

    def __init__(self, broker: TableBroker, make_task: MakeTask) -> None:
        self._broker = broker
        self._make_task = make_task
        self._info: dict | None = None
        # Counts the changes of the table, so that columns read before one
        # are not kept after it.
        self._version = 0

    def forget(self) -> None:
        """Drop the table's columns kept: a transform was added or removed, and the next request reads them again."""
        self._info = None
        self._version += 1

    async def info(self) -> dict:
        """Return the table's columns and rows (``TableInfo``), read once by a child and kept."""
        if self._info is not None:
            return self._info
        version = self._version
        end = await self._broker.run("table", self._make_task("info", {}).to_dict(), None)
        if end["type"] == "cancelled":
            raise HTTPException(409, "cancelled")
        if end["type"] == "error":
            raise HTTPException(500, end["message"])
        info = end["answer"]["response"]
        if version == self._version:
            self._info = info
        return info

    async def _run(self, request: Request, op: Op, parse: Callable[[object], object], pool: Pool) -> dict | JSONResponse:
        """Check the body of a read or summary and answer it in its pool."""
        try:
            body = await _body(request)
            seq = parse(body).seq
        except ValueError as error:
            return _bad_request(error)
        end = await self._broker.run(pool, self._make_task(op, body).to_dict(), seq)
        return _answer(end, seq)

    async def read(self, request: Request) -> dict | JSONResponse:
        """Return a range of cells (``ReadResponse``), or ``{"seq", "cancelled": true}``."""
        return await self._run(request, "read", ReadRequest.from_json, "table")

    async def stats(self, request: Request) -> dict | JSONResponse:
        """Return the summary of a column over every row (``ColumnStatsResponse``), or ``{"seq", "cancelled": true}``."""
        return await self._run(request, "stats", ColumnStatsRequest.from_json, "stats")

    async def cancel(self, request: Request) -> Response:
        """Kill the read or summary of a ``seq`` if a pool runs it; 204 either way."""
        try:
            asked = CancelRequest.from_json(await _body(request))
        except ValueError as error:
            return _bad_request(error)
        await self._broker.cancel(asked.seq)
        return Response(status_code=204)

    async def check_filter(self, request: Request) -> dict | JSONResponse:
        """Return whether the rows can be filtered by an expression: ``{"ok": true}``, or ``{"ok": false, "message", "start", "end"}``."""
        try:
            body = await _body(request)
        except ValueError as error:
            return _bad_request(error)
        if not isinstance(body, dict) or not isinstance(body.get("expr"), str):
            return _bad_request('the body must be {"expr": <text>}')
        end = await self._broker.run("stats", self._make_task("filter-check", {"expr": body["expr"]}).to_dict(), None)
        if end["type"] == "cancelled":
            return _detail("cancelled", 409)
        if end["type"] == "error":
            return _detail(end["message"], 500)
        return end["answer"]["response"]


def table_router(answers: TableAnswers) -> APIRouter:
    """Return the four routes of the large table, and the check of an expression filter.

    Parameters
    ----------
    answers : TableAnswers
        The routes' handlers.

    Returns
    -------
    fastapi.APIRouter
        The routes.
    """
    router = APIRouter()
    router.add_api_route("/api/table/info", answers.info, methods=["GET"], response_model=None)
    router.add_api_route("/api/table/read", answers.read, methods=["POST"], response_model=None)
    router.add_api_route("/api/table/stats", answers.stats, methods=["POST"], response_model=None)
    router.add_api_route("/api/table/cancel", answers.cancel, methods=["POST"], response_model=None)
    router.add_api_route("/api/table/filter/check", answers.check_filter, methods=["POST"], response_model=None)
    return router
