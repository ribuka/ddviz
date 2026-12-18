"""Tests of the selection table's routes (`ddviz.server.api_table`), with real worker processes."""

from __future__ import annotations

import asyncio
import threading
from collections.abc import Callable, Collection, Iterator
from contextlib import AbstractContextManager
from datetime import date
from pathlib import Path
from typing import TYPE_CHECKING

import fastapi.routing
import polars as pl
import pytest
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from ddviz.server.broker import TaskBroker, TaskEnd
from ddviz.server.exporting import Exporting
from ddviz.server.settings import CacheSettings, Settings
from ddviz.server.source import Source
from ddviz.shared.tasks import LargeTableTask, PlotDataTask, SelectionTask
from tests.server.test_app import _hold_exports

if TYPE_CHECKING:
    from httpx2 import Response

ENCODING = {"x": ["x"], "y": ["y"], "color": "color", "col": "facet"}
PLOT = {"encoding": ENCODING, "width": 400, "height": 300, "show_null_rows": {"color": False, "symbol": False}}
# The table's order: the plot's columns, then the others.
ORDER = ["x", "y", "color", "facet", "label"]


@pytest.fixture
def client(serve: Callable[..., AbstractContextManager[TestClient]], scatter_path: Path) -> Iterator[TestClient]:
    """Serve `scatter_path`."""
    with serve([scatter_path]) as started:
        yield started


def _select(client: TestClient) -> dict:
    """Draw `ENCODING`, select a box of its first panel and return the answer."""
    plot = client.post("/api/plot", json=PLOT).json()
    box = {"task": plot["meta"]["task"], "panel": 0, "x_range": [-1, 1], "y_range": [-1, 1]}
    response = client.post("/api/selection", json=box)
    assert response.status_code == 200, response.text
    return response.json()


def _read(client: TestClient, table: str = "", **request: object) -> Response:
    """Send a read of the large table `table`: the first 5 rows of every column unless asked otherwise."""
    return client.post(
        "/api/table/read",
        params={"table": table},
        json={"seq": 1, "rows": [0, 5], "columns": [0, len(ORDER)], **request},
    )


def _cancel(client: TestClient, table: str, seq: int) -> dict:
    """Cancel the request `seq` of the large table `table` and return the answer."""
    return client.post("/api/table/cancel", params={"table": table}, json={"seq": seq}).json()


def test_the_table_keeps_the_selection_out_of_sight(client: TestClient, scatter_frame: pl.DataFrame) -> None:
    """The columns are in the table's order without the hidden column, the rows are the box's, a read names its columns and counts them all."""
    selected = _select(client)
    info = client.get("/api/table/info")
    assert info.status_code == 200, info.text
    info = info.json()
    assert [c["name"] for c in info["columns"]] == ORDER
    assert (info["total_rows"], info["total_columns"]) == (selected["rows"], len(ORDER))

    read = _read(client, rows=[0, selected["rows"]], columns=[2, 4])
    assert read.status_code == 200, read.text
    body = read.json()
    assert [c["name"] for c in body["columns"]] == ["color", "facet"]
    assert body["total_columns"] == len(ORDER)
    rows = scatter_frame.with_row_index("index").filter(
        pl.col("x").is_between(-1, 1),
        pl.col("y").is_between(-1, 1),
        pl.col("facet") == "p",
        pl.col("color").is_not_null(),
    )
    assert sorted(body["row_numbers"]) == rows["index"].to_list()

    stats = client.post("/api/table/stats", json={"seq": 2, "column": 0})
    assert stats.status_code == 200, stats.text
    assert stats.json()["rows"] == selected["rows"]


def test_a_read_or_summary_without_a_selection_is_cancelled_not_refused(client: TestClient) -> None:
    """A read or a summary of a selection that has ended (a new plot forgets it before the page hides the table) is answered ``cancelled`` with its ``seq``, which the large table drops without a console error; a 409 would log one."""
    assert _read(client, seq=7).json() == {"seq": 7, "cancelled": True}
    assert client.post("/api/table/stats", json={"seq": 8, "column": 0}).json() == {"seq": 8, "cancelled": True}
    assert client.post("/api/table/read", content=b"not json").json() == {"seq": 0, "cancelled": True}
    assert client.get("/api/table/info").status_code == 409


def test_the_table_refuses_what_it_cannot_answer(client: TestClient) -> None:
    """No selection is 409 for the columns; a body of another shape, and a filter or column the table does not show, are 400 with the reason."""
    assert client.get("/api/table/info").status_code == 409
    _select(client)
    for refused in (
        client.post("/api/table/read", json={"seq": "one"}),
        client.post("/api/table/read", content=b"not json"),
        _read(client, view={"filters": {"text": {"nowhere": "a"}}}),
        _read(client, view={"filters": {"equals": {"__selected__": ["false"]}}}),
        client.post("/api/table/stats", json={"seq": 1, "column": len(ORDER)}),
        client.post("/api/table/cancel", json={}),
    ):
        assert refused.status_code == 400, refused.text
        assert refused.json()["error"]
        assert refused.content.startswith(b'{"error":"')
    assert _read(client).status_code == 200


def test_a_cancel_kills_the_read_and_answers_it_cancelled(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cancel of a read's ``seq`` by its table kills the tableread pool's task, and the read answers ``{"seq", "cancelled": true}``; another seq, or the same seq of another table (one destroyed before), cancels nothing."""
    _select(client)
    reached, release = threading.Event(), threading.Event()
    run = TaskBroker.run

    async def held(self: TaskBroker, task: object, pool: str = "plot") -> TaskEnd:
        if isinstance(task, LargeTableTask) and task.op == "read":
            reached.set()
            await asyncio.to_thread(release.wait, 30)
        return await run(self, task, pool)

    cancels: list[str] = []
    cancel = TaskBroker.cancel

    async def counted(self: TaskBroker, pool: str = "plot") -> None:
        cancels.append(pool)
        await cancel(self, pool)

    monkeypatch.setattr(TaskBroker, "run", held)
    monkeypatch.setattr(TaskBroker, "cancel", counted)
    answer: list[Response] = []
    thread = threading.Thread(target=lambda: answer.append(_read(client, "p-2", seq=7)))
    thread.start()
    try:
        assert reached.wait(30)
        assert _cancel(client, "p-2", 8) == {"cancelled": False}
        assert _cancel(client, "p-1", 7) == {"cancelled": False}
        assert cancels == []
        assert _cancel(client, "p-2", 7) == {"cancelled": True}
        assert cancels == ["tableread"]
    finally:
        release.set()
        thread.join(30)
    assert answer[0].status_code == 200, answer[0].text
    assert answer[0].content == b'{"seq":7,"cancelled":true}'
    assert _cancel(client, "p-2", 7) == {"cancelled": False}


def test_a_read_during_an_export_converts_its_flag_after_the_export(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read of a flag column while the plot's data is written converts the flag in the table's pool only once the export has ended, so that the export is written whole, and then answers."""
    made = client.post("/api/flags/expression", json={"expr": 'pl.col("x") * 2', "name": "x2"})
    assert made.status_code == 200, made.text
    plot = client.post("/api/plot", json=PLOT).json()
    box = {"task": plot["meta"]["task"], "panel": 0, "x_range": [-1, 1], "y_range": [-1, 1]}
    assert client.post("/api/selection", json=box).status_code == 200
    reached, release = _hold_exports(monkeypatch)
    convert = Source.convert
    converted: list[tuple[list[str], bool]] = []

    async def recorded(self: Source, columns: list[str], pool: str = "plot") -> None:
        converted.append((list(columns), release.is_set()))
        await convert(self, columns, pool)

    monkeypatch.setattr(Source, "convert", recorded)
    body = {"format": "csv", "columns": "drawn", "export": "mine", "rows": "drawn", "filters": []}
    exported: list[Response] = []
    export = threading.Thread(
        target=lambda: exported.append(client.post(f"/api/plot-data/{plot['meta']['task']}", json=body))
    )
    export.start()
    tables: list[Response] = []
    reading = threading.Thread(target=lambda: tables.append(_read(client, columns=[0, len(ORDER) + 1])))
    try:
        assert reached.wait(30)
        reading.start()
        reading.join(1)
        assert reading.is_alive()
    finally:
        release.set()
        export.join(30)
        if reading.ident is not None:
            reading.join(30)
    assert exported[0].status_code == 200, exported[0].text
    assert tables[0].status_code == 200, tables[0].text
    assert tables[0].json()["columns"][-1]["name"] == "x2"
    # The flag, with the columns the selection reads, which the cache keeps.
    assert (["x2", "x", "y", "color", "facet"], True) in converted
    assert [c for c in converted if "x2" in c[0] and not c[1]] == []


def test_a_read_whose_selection_ends_meanwhile_answers_cancelled(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read whose selection ends while its task runs answers ``{"seq", "cancelled": true}``, which the large table drops without an error: the page hides the table at once."""
    _select(client)
    reached, release = threading.Event(), threading.Event()
    run = TaskBroker.run

    async def held(self: TaskBroker, task: object, pool: str = "plot") -> TaskEnd:
        end = await run(self, task, pool)
        if isinstance(task, LargeTableTask) and task.op == "read":
            reached.set()
            await asyncio.to_thread(release.wait, 30)
        return end

    monkeypatch.setattr(TaskBroker, "run", held)
    answer: list[Response] = []
    thread = threading.Thread(target=lambda: answer.append(_read(client, seq=4)))
    thread.start()
    try:
        assert reached.wait(30)
        assert client.delete("/api/selection").json() == {}
    finally:
        release.set()
        thread.join(30)
    assert answer[0].status_code == 200, answer[0].text
    assert answer[0].json() == {"seq": 4, "cancelled": True}
    assert client.get("/api/table/info").status_code == 409


def _hold_read(monkeypatch: pytest.MonkeyPatch, at: str) -> tuple[threading.Event, threading.Event, list[str]]:
    """Hold the first read of the flag ``x2`` until released, while it converts the flag (`at` ``"convert"``) or just before its task goes to the pool (``"submit"``).

    Returns (reached, release, order): `order` gets ``"read converted"`` as
    the read's flag is converted, and ``"<read|export> given"`` and
    ``"<read|export> ended <type>"`` as the tasks of reads and exports go to
    their pools and end.
    """
    reached, release = threading.Event(), threading.Event()
    order: list[str] = []

    async def hold() -> None:
        if not reached.is_set():
            reached.set()
            await asyncio.to_thread(release.wait, 30)

    convert = Source.convert

    async def held_convert(self: Source, columns: list[str], pool: str = "plot") -> None:
        if at == "convert" and "x2" in columns:
            await hold()
        await convert(self, columns, pool)
        if "x2" in columns and pool == "table":
            order.append("read converted")

    run = TaskBroker.run

    async def noted(self: TaskBroker, task: object, pool: str = "plot") -> TaskEnd:
        name = {LargeTableTask: "read", PlotDataTask: "export"}.get(type(task))
        if name == "read" and at == "submit":
            await hold()
        if name is not None:
            order.append(f"{name} given")
        end = await run(self, task, pool)
        if name is not None:
            order.append(f"{name} ended {end.type}")
        return end

    monkeypatch.setattr(Source, "convert", held_convert)
    monkeypatch.setattr(TaskBroker, "run", noted)
    return reached, release, order


def _read_during_export(client: TestClient, monkeypatch: pytest.MonkeyPatch, at: str) -> tuple[list[str], Response, Response]:
    """Start an export of the plot's data while the first read of the flag ``x2`` is held (`_hold_read` at `at`), let the read go once the export checks for the table's conversions, and return the order of `_hold_read`, the read's answer and the export's."""
    made = client.post("/api/flags/expression", json={"expr": 'pl.col("x") * 2', "name": "x2"})
    assert made.status_code == 200, made.text
    plot = client.post("/api/plot", json=PLOT).json()
    box = {"task": plot["meta"]["task"], "panel": 0, "x_range": [-1, 1], "y_range": [-1, 1]}
    assert client.post("/api/selection", json=box).status_code == 200
    reached, release, order = _hold_read(monkeypatch, at)
    waiting = threading.Event()
    tables_ended = Exporting.tables_ended

    async def noted_wait(self: Exporting) -> None:
        waiting.set()
        await tables_ended(self)

    monkeypatch.setattr(Exporting, "tables_ended", noted_wait)
    tables: list[Response] = []
    reading = threading.Thread(target=lambda: tables.append(_read(client, columns=[0, len(ORDER) + 1])))
    body = {"format": "csv", "columns": "drawn", "export": "mine", "rows": "drawn", "filters": []}
    exported: list[Response] = []
    export = threading.Thread(
        target=lambda: exported.append(client.post(f"/api/plot-data/{plot['meta']['task']}", json=body))
    )
    reading.start()
    try:
        assert reached.wait(30)
        export.start()
        assert waiting.wait(30)
    finally:
        release.set()
        reading.join(30)
        if export.ident is not None:
            export.join(30)
    return order, tables[0], exported[0]


@pytest.mark.parametrize("at", ["convert", "submit"])
def test_an_export_that_starts_while_a_read_works_waits_for_it(
    serve: Callable[..., AbstractContextManager[TestClient]],
    scatter_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    at: str,
) -> None:
    """An export that starts while a read converts its flag, or once the read has seen no export and is about to give its task to the tableread pool, waits for the read to end before it converts or gives its own task: it kills no conversion, and, with no room in the column cache, its conversion does not evict the flag's parts the read reads."""
    with serve([scatter_path], settings=Settings(cache=CacheSettings(max_gb=0))) as client:
        order, table, exported = _read_during_export(client, monkeypatch, at)
    assert table.status_code == 200, table.text
    assert table.json()["columns"][-1]["name"] == "x2"
    assert exported.status_code == 200, exported.text
    assert [o for o in order if o != "read converted"] == ["read given", "read ended done", "export given", "export ended done"]


def test_a_flag_converted_for_the_table_keeps_the_selections_columns(
    serve: Callable[..., AbstractContextManager[TestClient]], scatter_path: Path, scatter_frame: pl.DataFrame
) -> None:
    """With no room in the column cache, converting a flag for a read keeps the parts of the columns the selection reads, so that the read finds its rows."""
    with serve([scatter_path], settings=Settings(cache=CacheSettings(max_gb=0))) as client:
        made = client.post("/api/flags/expression", json={"expr": 'pl.col("x") * 2', "name": "x2"})
        assert made.status_code == 200, made.text
        selected = _select(client)
        read = _read(client, rows=[0, selected["rows"]], columns=[0, len(ORDER) + 1])
        assert read.status_code == 200, read.text
        body = read.json()
        assert body["columns"][-1]["name"] == "x2"
        assert len(body["row_numbers"]) == selected["rows"]


# The input's order of columns, the table of every row's.
SOURCE_ORDER = ["x", "y", "label", "color", "facet"]
# A local filter on a range of x and levels of color, as the filter pane sends it.
FILTERS = [{"column": "x", "range": [-1, 0.5]}, {"column": "color", "levels": ["a", "c"]}]


def _register(client: TestClient, filters: list[dict]) -> dict:
    """Register the table of every row passing `filters` and return the URL's parameters of its requests."""
    response = client.post("/api/table/all", json={"filters": filters})
    assert response.status_code == 200, response.text
    return {"mode": "all", "generation": response.json()["generation"]}


def _passing(frame: pl.DataFrame) -> pl.DataFrame:
    """Return the rows of `frame` passing `FILTERS`, with their row number ``index``, found apart from the server."""
    return frame.with_row_index("index").filter(
        pl.col("x").is_between(-1, 0.5) & pl.col("x").is_finite(),
        pl.col("color").is_in(["a", "c"]),
    )


def test_the_table_of_every_row_is_told_apart_from_the_selection(client: TestClient, scatter_frame: pl.DataFrame) -> None:
    """With ``mode=all``, the table reads the rows passing the registered local filter, its columns in the input's order, while a selection is shown too; without it, the selected rows; positions follow each order."""
    selected = _select(client)
    every = _register(client, FILTERS)
    rows = _passing(scatter_frame)
    info = client.get("/api/table/info", params=every)
    assert info.status_code == 200, info.text
    assert [c["name"] for c in info.json()["columns"]] == SOURCE_ORDER
    assert info.json()["total_rows"] == rows.height
    read = client.post("/api/table/read", params={"table": "t", **every}, json={"seq": 1, "rows": [0, 10**6], "columns": [0, 5]})
    assert read.status_code == 200, read.text
    assert read.json()["row_numbers"] == rows["index"].to_list()
    assert read.json()["cells"][2] == rows["label"].to_list()
    stats = client.post("/api/table/stats", params=every, json={"seq": 2, "column": 0})
    assert stats.json()["rows"] == rows.height
    position = client.get("/api/table/position", params={"column": "label", **every})
    assert position.json() == {"position": 2, "total_columns": 5}

    assert client.get("/api/table/info").json()["total_rows"] == selected["rows"]
    assert _read(client).json()["total_rows"] == selected["rows"]
    assert client.get("/api/table/position", params={"column": "label"}).json()["position"] == ORDER.index("label")

    whole = _register(client, [])
    info = client.get("/api/table/info", params=whole).json()
    assert (info["total_rows"], info["total_columns"]) == (scatter_frame.height, 5)
    read = client.post("/api/table/read", params=whole, json={"seq": 1, "rows": [0, 10**6], "columns": [0, 1]}).json()
    assert read["row_numbers"] == list(range(scatter_frame.height))


def test_the_table_of_every_row_refuses_an_old_or_missing_registration(client: TestClient) -> None:
    """Before a registration, ``mode=all`` is 409 ``no table``; a number of an earlier registration is 409 ``stale``; a filter `parse_filters` refuses is 400 and keeps the registration."""
    request = {"seq": 1, "rows": [0, 5], "columns": [0, 5]}
    before = {"mode": "all", "generation": 1}
    for refused in (
        client.get("/api/table/info", params=before),
        client.post("/api/table/read", params=before, json=request),
        client.post("/api/table/cancel", params={"table": "t", **before}, json={"seq": 1}),
        client.get("/api/table/position", params={"column": "x", **before}),
    ):
        assert refused.status_code == 409
        assert refused.json() == {"detail": "no table"}
    first = _register(client, [])
    second = _register(client, FILTERS)
    assert second["generation"] > first["generation"]
    for refused in (
        client.get("/api/table/info", params=first),
        client.post("/api/table/read", params=first, json=request),
        client.post("/api/table/stats", params=first, json={"seq": 2, "column": 0}),
        client.post("/api/table/cancel", params={"table": "t", **first}, json={"seq": 1}),
        client.get("/api/table/position", params={"column": "x", **first}),
    ):
        assert refused.status_code == 409
        assert refused.content == b'{"detail":"stale"}'
    for filters in ([{"column": "nowhere", "levels": ["a"]}], [{"column": "x", "levels": ["a"]}]):
        assert client.post("/api/table/all", json={"filters": filters}).status_code == 400
    assert client.post("/api/table/read", params=second, json=request).status_code == 200
    cancel = client.post("/api/table/cancel", params={"table": "t", **second}, json={"seq": 1})
    assert cancel.json() == {"cancelled": False}


def test_registrations_that_overlap_answer_their_own_numbers(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """A registration that comes while an earlier one removes the caches gets its own number, and so does the earlier one: the earlier page's requests are refused as stale."""
    # The first registration reads the schema, which removes the caches too.
    _register(client, [])
    reached, release = threading.Event(), threading.Event()
    clear = Source.clear_table_caches
    calls = iter(range(1_000))

    async def held(self: Source, *shown: Callable[[], Collection[str]]) -> None:
        if next(calls) == 0:
            reached.set()
            await asyncio.to_thread(release.wait, 30)
        await clear(self, *shown)

    monkeypatch.setattr(Source, "clear_table_caches", held)
    answer: list[Response] = []
    thread = threading.Thread(target=lambda: answer.append(client.post("/api/table/all", json={"filters": []})))
    thread.start()
    try:
        assert reached.wait(30)
        second = client.post("/api/table/all", json={"filters": FILTERS}).json()["generation"]
    finally:
        release.set()
        thread.join(30)
    first = answer[0].json()["generation"]
    assert first < second
    stale = client.get("/api/table/info", params={"mode": "all", "generation": first})
    assert stale.json() == {"detail": "stale"}


def _table_files(tmp_path: Path) -> set[Path]:
    """Return the files of the table's caches (``table`` in the input's folder of the column cache ``cache`` the `serve` fixture gives)."""
    return {p for p in tmp_path.glob("cache/*/table/**/*") if p.is_file()}


def _another_box(first: dict) -> dict:
    """Return a box over the same result as the selection `first` (its answer), which selects other rows."""
    return {"task": first["base"], "panel": 0, "x_range": [-1, 0], "y_range": [-1, 1]}


def test_a_new_box_keeps_the_cache_of_the_table_of_every_row_still_shown(
    client: TestClient, scatter_frame: pl.DataFrame, tmp_path: Path
) -> None:
    """A new box leaves the row numbers the table of every row cached, which the page still shows: its reads go on answering its rows (Issue #782)."""
    every = _register(client, FILTERS)
    request = {"seq": 1, "rows": [0, 10**6], "columns": [0, 1]}
    first = client.post("/api/table/read", params={"table": "t", **every}, json=request)
    assert first.status_code == 200, first.text
    cached = _table_files(tmp_path)
    assert cached
    _select(client)
    assert [p for p in cached if not p.exists()] == []
    again = client.post("/api/table/read", params={"table": "t", **every}, json={**request, "seq": 2})
    assert again.status_code == 200, again.text
    assert again.json()["row_numbers"] == _passing(scatter_frame)["index"].to_list()


def test_a_new_box_removes_the_old_selections_cache_once_it_is_the_selection(
    client: TestClient, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The caches of the old selection's table stay while the new box's task runs, since the old selection is still shown and read then; they are removed once the new box is the selection (Issue #782)."""
    first = _select(client)
    assert _read(client).status_code == 200
    old = _table_files(tmp_path)
    assert old
    reached, release = threading.Event(), threading.Event()
    run = TaskBroker.run

    async def held(self: TaskBroker, task: object, pool: str = "plot") -> TaskEnd:
        if isinstance(task, SelectionTask):
            reached.set()
            await asyncio.to_thread(release.wait, 30)
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", held)
    answer: list[Response] = []
    thread = threading.Thread(target=lambda: answer.append(client.post("/api/selection", json=_another_box(first))))
    thread.start()
    try:
        assert reached.wait(30)
        while_running = [p for p in old if not p.exists()]
    finally:
        release.set()
        thread.join(30)
    assert while_running == []
    assert answer[0].status_code == 200, answer[0].text
    assert [p for p in old if p.exists()] == []


def test_a_layer_made_again_for_the_same_selection_keeps_the_older_layers_cache(
    client: TestClient, tmp_path: Path
) -> None:
    """The table shows the same selection after a zoom makes its layer again, so a read of the older layer may still run: a removal of the caches (here, a registration of the table of every row) keeps the older layer's until the selection changes (Issue #782)."""
    first = _select(client)
    assert _read(client).status_code == 200
    older = _table_files(tmp_path)
    assert older
    view = client.post("/api/view", json={"width": 400, "height": 300, "x_ranges": [[-1, 0.5]], "y_ranges": [[-1, 0.5]]})
    assert view.status_code == 200, view.text
    again = client.post("/api/selection", json={"task": view.json()["meta"]["task"]})
    assert again.status_code == 200, again.text
    assert again.json()["task"] != first["task"]
    _register(client, [])
    assert [p for p in older if not p.exists()] == []
    _select(client)
    assert [p for p in older if p.exists()] == []


def _fail_table_task(monkeypatch: pytest.MonkeyPatch, op: str) -> tuple[threading.Event, threading.Event]:
    """Make the first task of the table of op `op` fail (an end of type ``error``) and hold its end until released; return (reached, release)."""
    reached, release = threading.Event(), threading.Event()
    run = TaskBroker.run

    async def failing(self: TaskBroker, task: object, pool: str = "plot") -> TaskEnd:
        end = await run(self, task, pool)
        if isinstance(task, LargeTableTask) and task.op == op and not reached.is_set():
            end.discard()
            end = TaskEnd(end.task_id, end.out, {"type": "error", "message": "FileNotFoundError: gone"})
            reached.set()
            await asyncio.to_thread(release.wait, 30)
        return end

    monkeypatch.setattr(TaskBroker, "run", failing)
    return reached, release


@pytest.mark.parametrize(
    ("op", "send", "status", "body"),
    [
        ("read", lambda client: _read(client, seq=4), 200, {"seq": 4, "cancelled": True}),
        ("info", lambda client: client.get("/api/table/info"), 409, {"detail": "stale"}),
    ],
)
def test_a_task_failing_after_its_table_changed_answers_as_cancelled(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    op: str,
    send: Callable[[TestClient], Response],
    status: int,
    body: dict,
) -> None:
    """A read whose task fails after a new box changed its table answers ``{"seq", "cancelled": true}``, and the table's columns 409 ``stale``, as when it succeeds: the page shows the new table and wants no answer (Issue #782)."""
    first = _select(client)
    reached, release = _fail_table_task(monkeypatch, op)
    answer: list[Response] = []
    thread = threading.Thread(target=lambda: answer.append(send(client)))
    thread.start()
    try:
        assert reached.wait(30)
        assert client.post("/api/selection", json=_another_box(first)).status_code == 200
    finally:
        release.set()
        thread.join(30)
    assert answer[0].status_code == status, answer[0].text
    assert answer[0].json() == body


def test_a_read_failing_while_its_table_is_shown_answers_500(client: TestClient, monkeypatch: pytest.MonkeyPatch) -> None:
    """A read whose task fails while its table is still shown answers 500 with the error: a real failure is not hidden as a cancel."""
    _select(client)
    reached, release = _fail_table_task(monkeypatch, "read")
    release.set()
    answer = _read(client, seq=4)
    assert reached.is_set()
    assert answer.status_code == 500
    assert "FileNotFoundError: gone" in answer.text


def test_reads_and_summaries_answer_the_bytes_of_fastapis_encoding_without_walking_the_cells(
    serve: Callable[..., AbstractContextManager[TestClient]], tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A read and a summary answer the worker's answer in the same bytes as when FastAPI passed it through `jsonable_encoder` (nulls, NaN, inf, non-ASCII text, dates), but without passing it there: it walks every cell (Issue #668)."""
    path = tmp_path / "cells.parquet"
    pl.DataFrame(
        {
            "text": ["é", "日本語", "😀", "עברית", None, ""],
            "number": [0.5, float("nan"), float("inf"), float("-inf"), None, -0.0],
            "count": [1, None, -3, 0, 2**40, 7],
            "when": [date(2026, 1, 2), None, date(1970, 1, 1), date(2000, 2, 29), None, date(2026, 12, 13)],
            "flag": [True, False, None, True, False, None],
        }
    ).write_parquet(path, row_group_size=4)
    with serve([path]) as client:
        every = _register(client, [])
        taken: list[dict] = []
        take = TaskEnd.take

        def recorded(self: TaskEnd) -> dict:
            taken.append(take(self))
            return taken[-1]

        walked: list[object] = []

        def encoder(obj: object, *args: object, **kwargs: object) -> object:
            walked.append(obj)
            return jsonable_encoder(obj, *args, **kwargs)

        monkeypatch.setattr(TaskEnd, "take", recorded)
        monkeypatch.setattr(fastapi.routing, "jsonable_encoder", encoder)
        read = client.post("/api/table/read", params={"table": "t", **every}, json={"seq": 1, "rows": [0, 6], "columns": [0, 5]})
        stats = client.post("/api/table/stats", params=every, json={"seq": 2, "column": 1})
    assert (read.status_code, stats.status_code) == (200, 200), (read.text, stats.text)
    assert read.json()["cells"][0] == ["é", "日本語", "😀", "עברית", None, ""]
    assert [response.content for response in (read, stats)] == [
        JSONResponse(jsonable_encoder(answer["response"])).body for answer in taken if "response" in answer
    ]
    assert walked == []

