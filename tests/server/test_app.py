"""Tests of the UI server's HTTP API, with real worker processes."""

from __future__ import annotations

import asyncio
import io
import re
import shutil
import threading
import time
from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from pathlib import Path
from typing import TYPE_CHECKING

import polars as pl
import pytest
from fastapi.testclient import TestClient

from ddviz.compute import batchwrite
from ddviz.compute.tasks.plotdata import run_plot_data
from ddviz.server.app import COOKIE
from ddviz.server.broker import DIRS, TaskBroker, TaskEnd
from ddviz.server.settings import (
    CacheSettings,
    ColumnsSettings,
    HoverSettings,
    ImageCopySettings,
    LegendSettings,
    PlotSettings,
    Settings,
)
from ddviz.server.source import Source
from ddviz.shared.layout import MARGIN_TOP
from ddviz.shared.missing import MISSING, MISSING_COLOR
from ddviz.shared.scatter import POINT_SIZE, SHAPE_SIZE
from ddviz.shared.shapes import SHAPES, kernel
from ddviz.shared.tasks import NonnullTask, PlotDataTask, PlotTask
from ddviz.workers.runner import WorkerPool
from tests.server.test_source_columns import read_table, shown, table_values

if TYPE_CHECKING:
    from httpx2 import Response

ENCODING = {"x": ["x"], "y": ["y"], "color": "color", "col": "facet"}
SIZE = {"width": 400, "height": 300}


@pytest.fixture
def server(
    serve: Callable[..., AbstractContextManager[TestClient]], scatter_path: Path
) -> Iterator[TestClient]:
    """Serve `scatter_path` with its task outputs and column cache under `tmp_path`; no token yet."""
    with serve([scatter_path], visit=False) as started:
        yield started


@pytest.fixture
def client(server: TestClient, token: str) -> TestClient:
    """Open the first URL on the server, which moves the token into a cookie."""
    assert server.get("/", params={"token": token}).status_code == 200
    return server


@pytest.mark.parametrize(
    "path", ["/", "/static/js/app.js", "/common/caption.js", "/api/schema", "/api/events", "/api/images/1", "/api/memory"]
)
def test_requests_without_the_token_are_refused(server: TestClient, path: str) -> None:
    """Without the cookie, every page, file and API answers 403, SSE included."""
    assert server.get(path).status_code == 403
    server.cookies.set(COOKIE, "wrong")
    assert server.get(path).status_code == 403
    assert server.post("/api/plot", json={}).status_code == 403


@pytest.mark.parametrize("path", ["/common/caption.js", "/common/titlebar.css"])
def test_the_shared_files_of_the_title_bar_are_served(client: TestClient, path: str) -> None:
    """The title bar's row (`src/ddviz/static/common`) is at `/common/`."""
    name = path.removeprefix("/common/")
    response = client.get(path)
    assert response.status_code == 200
    assert response.text == (Path(__file__).parents[2] / "src" / "ddviz" / "static" / "common" / name).read_text(encoding="utf-8")


def test_the_token_only_opens_the_first_page(server: TestClient, token: str) -> None:
    """The token is accepted only on `/`, and only when it is right."""
    assert server.get("/api/schema", params={"token": token}).status_code == 403
    assert server.get("/", params={"token": "wrong"}).status_code == 403
    assert server.get("/", params={"token": "é"}).status_code == 403


def test_the_token_moves_into_a_strict_httponly_cookie(
    server: TestClient, token: str
) -> None:
    """The first URL sets the cookie and redirects to `/` without the token."""
    response = server.get("/", params={"token": token}, follow_redirects=False)
    assert response.status_code == 303
    assert response.headers["location"] == "/"
    cookie = response.headers["set-cookie"].lower()
    assert f"{COOKIE}={token}" in cookie
    assert "httponly" in cookie
    assert "samesite=strict" in cookie
    assert server.get("/").status_code == 200
    assert server.get("/api/schema").status_code == 200


# The fixture's row of a null color stays out of the plots of `_plot`
# unless a test asks for it: Show null rows is off there.
HIDE_NULLS = {"show_null_rows": {"color": False, "symbol": False}}


def _plot(client: TestClient, **extra: object) -> dict:
    """Draw `ENCODING` (Show null rows off unless asked) and return the response body."""
    response = client.post(
        "/api/plot",
        json={"encoding": ENCODING, **SIZE, **HIDE_NULLS, **HIDE_NULLS, **extra},
    )
    assert response.status_code == 200, response.text
    return response.json()


def test_schema_and_columns(client: TestClient) -> None:
    """The schema lists the columns, and the search finds them by name."""
    schema = client.get("/api/schema").json()
    assert [c["name"] for c in schema] == ["x", "y", "label", "color", "facet"]
    found = client.get("/api/columns", params={"q": "co"}).json()
    assert "color" in [c["name"] for c in found["columns"]]
    assert found["shares"] in ("pending", "done")


def test_columns_carry_their_non_null_rows(
    client: TestClient, scatter_frame: pl.DataFrame
) -> None:
    """Once counted after Load, each column carries its rows with a value and their share."""
    deadline = time.monotonic() + 30
    found = client.get("/api/columns").json()
    while found["shares"] == "pending" and time.monotonic() < deadline:
        time.sleep(0.1)
        found = client.get("/api/columns").json()
    assert found["shares"] == "done"
    rows = scatter_frame.height
    assert found["rows"] == rows
    counts = {c: rows - scatter_frame[c].null_count() for c in scatter_frame.columns}
    for column in found["columns"]:
        assert column["nonnull"] == counts[column["name"]]
        assert column["share"] == counts[column["name"]] / rows


def test_the_server_stops_the_non_null_counts_before_its_workers(
    serve: Callable[..., AbstractContextManager[TestClient]],
    scatter_path: Path,
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Ending the server cancels the counts of non-null values of the input and of the table to join before it closes the pools, and gives no pool a task after (Issue #593).

    The input's count is held before its task goes to the pool; the table
    to join's waits for the lock of the summary pool meanwhile.
    """
    joined = tmp_path / "joined"
    joined.mkdir()
    pl.DataFrame({"label": ["a"], "score": [1.0]}).write_parquet(joined / "a.parquet")
    order: list[str] = []
    held, release = threading.Event(), threading.Event()
    run = TaskBroker.run

    async def holding(self: TaskBroker, task: object, pool: str = "plot") -> TaskEnd:
        if isinstance(task, NonnullTask):
            held.set()
            try:
                await asyncio.to_thread(release.wait, 30)
            finally:
                release.set()
        return await run(self, task, pool)

    measure = Source._measure_shares

    async def noted(self: Source) -> None:
        try:
            await measure(self)
        except asyncio.CancelledError:
            order.append("count cancelled")
            raise

    close = TaskBroker.close

    def closing(self: TaskBroker) -> None:
        order.append("pools closed")
        close(self)

    submit = WorkerPool.submit

    def given(self: WorkerPool, task: dict) -> int:
        order.append(f"{task['kind']} given")
        return submit(self, task)

    monkeypatch.setattr(TaskBroker, "run", holding)
    monkeypatch.setattr(Source, "_measure_shares", noted)
    monkeypatch.setattr(TaskBroker, "close", closing)
    monkeypatch.setattr(WorkerPool, "submit", given)
    with serve([scatter_path]) as client:
        assert client.get("/api/columns").status_code == 200
        assert held.wait(30)
        loaded = client.post("/api/join/source", json={"paths": [str(joined)], "recursive": False})
        assert loaded.status_code == 200, loaded.text
    closed = order.index("pools closed")
    assert order[:closed].count("count cancelled") == 2
    assert order[closed + 1 :] == []


def test_the_page_reads_the_inactive_opacity(
    serve: Callable[..., AbstractContextManager[TestClient]],
    token: str,
    scatter_path: Path,
) -> None:
    """``GET /api/settings`` gives the page ``plot.legend.inactive_opacity``, ``plot.image_copy.dpi``, ``plot.max_levels`` and ``plot.max_tabs``."""
    settings = Settings(
        plot=PlotSettings(
            legend=LegendSettings(inactive_opacity=0.0),
            image_copy=ImageCopySettings(dpi=96),
            max_levels=12,
            max_tabs=3,
        )
    )
    with serve([scatter_path], settings=settings, visit=False) as client:
        assert client.get("/api/settings").status_code == 403
        client.get("/", params={"token": token})
        assert client.get("/api/settings").json() == {
            "inactive_opacity": 0.0,
            "image_copy_dpi": 96,
            "max_levels": 12,
            "max_tabs": 3,
        }


def test_the_page_reads_the_default_limit_of_levels(client: TestClient) -> None:
    """By default ``GET /api/settings`` gives ``plot.max_levels`` as 100."""
    assert client.get("/api/settings").json()["max_levels"] == 100


# A numeric color column, cut into intervals by ``color_bins``.
BINNED = {"x": ["x"], "y": ["y"], "color": "y"}


# A plot whose ranges, levels, cuts and log axes not positive an open
# result of the same filter carries (`ddviz.server.derive.carried`).
CARRIED = {
    "encoding": {**BINNED, "col": "facet"},
    **SIZE,
    **HIDE_NULLS,
    "color_bins": {"n": 4, "by": "rows"},
    "axis_scales": {"x": {"x": "log"}},
}
# What a plot draws of what it found.
FOUND_META = (
    "x_ranges",
    "y_ranges",
    "x_auto",
    "y_auto",
    "x_shown_auto",
    "y_shown_auto",
    "nonpositive",
    "series",
    "color",
    "cuts",
    "ncol",
)


def _found_meta(client: TestClient, filters: list[dict], shape_size: int) -> dict:
    """Draw `CARRIED` with a filter and a point size, and return what its meta tells of what was found."""
    response = client.post(
        "/api/plot", json={**CARRIED, "filters": filters, "shape_size": shape_size}
    )
    assert response.status_code == 200, response.text
    meta = response.json()["meta"]
    return {key: meta[key] for key in FOUND_META}


def test_a_plot_that_looks_otherwise_carries_what_was_found(
    serve: Callable[..., AbstractContextManager[TestClient]],
    scatter_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Another point size draws over the ranges, intervals and levels of the result open, which the worker is given; another filter draws those of its own rows, as a plot of it alone does."""
    run = TaskBroker.run
    tasks: list[object] = []

    async def kept(self: TaskBroker, task: object, pool: str = "plot") -> object:
        """Keep the tasks run."""
        tasks.append(task)
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", kept)
    first = [{"column": "y", "range": [-2, 2]}]
    second = [{"column": "y", "range": [-1, 3]}]
    with serve([scatter_path]) as client:
        drawn = _found_meta(client, first, 5)
        assert drawn["nonpositive"] == [["x", "x"]]
        assert _found_meta(client, first, 7) == drawn
        other = _found_meta(client, second, 9)
    # The intervals of the color are of the rows of the filter.
    assert other["color"] != drawn["color"]
    plots = [t.spec for t in tasks if isinstance(t, PlotTask)]
    assert [s.carried is not None for s in plots] == [False, True, False]
    with serve([scatter_path]) as alone:
        assert other == _found_meta(alone, second, 9)


@pytest.mark.parametrize(("limit", "good"), [(100, [2, 7, 100]), (12, [2, 4, 12])])
def test_color_bins_take_integers_up_to_the_limit_and_refuse_the_rest(
    serve: Callable[..., AbstractContextManager[TestClient]],
    scatter_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    limit: int,
    good: list[int],
) -> None:
    """``color_bins`` takes 2 to ``plot.max_levels`` intervals, as the page does; past the limit, or as a float, a string or a bool, it is a 400 before any task runs."""
    run = TaskBroker.run
    tasks: list[object] = []

    async def counted(self: TaskBroker, task: object, pool: str = "plot") -> object:
        """Count the tasks run."""
        tasks.append(task)
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", counted)
    settings = Settings(plot=PlotSettings(max_levels=limit))
    with serve([scatter_path], settings=settings) as client:
        for by in ("values", "rows"):
            for n in good:
                response = client.post(
                    "/api/plot",
                    json={
                        "encoding": BINNED,
                        **SIZE,
                        **HIDE_NULLS,
                        "color_bins": {"n": n, "by": by},
                    },
                )
                assert response.status_code == 200, response.text
                meta = response.json()["meta"]
                assert meta["color"]["kind"] == "bins"
                assert len(meta["series"]) == n
        tasks.clear()
        for n in (limit + 1, 1, 7.0, "7", True):
            response = client.post(
                "/api/plot",
                json={
                    "encoding": BINNED,
                    **SIZE,
                    **HIDE_NULLS,
                    "color_bins": {"n": n, "by": "rows"},
                },
            )
            assert response.status_code == 400
            detail = response.json()["detail"]
            assert "color_bins" in detail
            assert f"from 2 to {limit}" in detail
        assert tasks == []


def test_columns_list_as_many_as_the_settings_allow(
    serve: Callable[..., AbstractContextManager[TestClient]], scatter_path: Path
) -> None:
    """The search returns ``columns.max_listed`` columns at most, whatever the page asks."""
    settings = Settings(columns=ColumnsSettings(max_listed=2))
    with serve([scatter_path], settings=settings) as started:
        found = started.get("/api/columns", params={"limit": 200}).json()
    assert found["matched"] == 5
    assert [c["name"] for c in found["columns"]] == ["x", "y"]


def test_search_history_is_kept_per_input_across_runs(
    serve: Callable[..., AbstractContextManager[TestClient]],
    scatter_path: Path,
    folder_path: Path,
) -> None:
    """The keywords outlive the server, and another input has its own."""
    with serve([scatter_path]) as first:
        assert first.get("/api/search-history").json() == {"words": []}
        first.post("/api/search-history", json={"word": "x"})
        added = first.post("/api/search-history", json={"word": " Color  g "})
        assert added.json() == {"words": ["Color g", "x"]}
    with serve([scatter_path]) as again:
        assert again.get("/api/search-history").json() == {"words": ["Color g", "x"]}
        removed = again.delete("/api/search-history", params={"word": "x"})
        assert removed.json() == {"words": ["Color g"]}
    with serve([folder_path]) as other:
        assert other.get("/api/search-history").json() == {"words": []}
        other.post("/api/search-history", json={"word": "y"})
        assert other.delete("/api/search-history").json() == {"words": []}
        assert other.get("/api/search-history").json() == {"words": []}
    with serve([scatter_path]) as last:
        assert last.get("/api/search-history").json() == {"words": ["Color g"]}


def test_plot_draws_and_serves_images(client: TestClient) -> None:
    """A plot returns its figure; its images and hovers are served by task."""
    result = _plot(client)
    meta = result["meta"]
    assert meta["encoding"]["x"] == ["x"]
    assert meta["series"] == ["a", "b", "c"]
    assert len(meta["panels"]) == 2
    images = client.get(f"/api/images/{meta['task']}")
    assert images.status_code == 200
    assert len(images.content) == sum(size for _, size in filter(None, meta["images"]))
    hover = client.get(
        "/api/hover",
        params={"task": meta["task"], "panel": 0, "fx": 0, "fy": 0, "sx": 1, "sy": 1},
    ).json()
    assert "hit" in hover
    assert client.get(
        "/api/hover",
        params={
            "task": meta["task"] + 99,
            "panel": 0,
            "fx": 0,
            "fy": 0,
            "sx": 1,
            "sy": 1,
        },
    ).json() == {"stale": True}
    assert client.get(f"/api/images/{meta['task'] + 99}").status_code == 404


@pytest.mark.parametrize(
    ("encoding", "detail"),
    [
        ({"x": ["nope"], "y": ["y"]}, "unknown columns"),
        ({"x": ["x"], "y": ["y"], "elements": []}, "elements"),
        ({"x": ["x"], "y": ["y"], "elements": "points"}, "elements"),
        ({"y": ["color"]}, "x needs a column"),
        ({"y": ["y", "color"]}, "x needs a column"),
        ({"x": "x", "y": ["y"]}, "list"),
        ({"x": ["x"], "y": ["y"], "wrap": "facet", "col": "color"}, "wrap"),
        ({"x": ["x", "y"], "y": ["y"], "wrap": "facet"}, "n-th axes"),
    ],
)
def test_plot_refuses_bad_encodings(
    client: TestClient, encoding: dict, detail: str
) -> None:
    """A plot with an unknown or missing axis column, no element, or wrap beside a facet or an n-th axis, is refused."""
    response = client.post(
        "/api/plot", json={"encoding": encoding, **SIZE, **HIDE_NULLS}
    )
    assert response.status_code == 400
    assert detail in response.json()["detail"]


def test_plot_wraps_a_column_and_refuses_a_bad_wrap_cols(client: TestClient) -> None:
    """A wrapped column makes a panel per level; wrap_cols must be a positive int."""
    encoding = {"x": ["x"], "y": ["y"], "wrap": "facet"}
    response = client.post(
        "/api/plot", json={"encoding": encoding, **SIZE, **HIDE_NULLS, "wrap_cols": 1}
    )
    assert response.status_code == 200
    meta = response.json()["meta"]
    assert [p["facet"] for p in meta["panels"]] == [[None, "p"], [None, "q"]]
    assert meta["ncol"] == 1
    assert meta["encoding"]["wrap"] == "facet"
    bad = client.post(
        "/api/plot", json={"encoding": encoding, **SIZE, **HIDE_NULLS, "wrap_cols": 0}
    )
    assert bad.status_code == 400


@pytest.mark.parametrize(
    ("field", "raw"), [("shape_size", "9"), ("shape_size", 9.0), ("wrap_cols", "2")]
)
def test_plot_takes_json_integers_only(
    client: TestClient, field: str, raw: object
) -> None:
    """An integer setting sent as a string or a float is refused, not converted."""
    encoding = {"x": ["x"], "y": ["y"], "wrap": "facet"}
    response = client.post(
        "/api/plot", json={"encoding": encoding, **SIZE, **HIDE_NULLS, field: raw}
    )
    assert response.status_code == 400
    assert field in response.json()["detail"]


def test_the_margins_asked_for_go_to_the_plot_view_and_overview(
    client: TestClient,
) -> None:
    """``margin_bottom`` (Issue #127) is the figure's bottom margin within the height, as ``margin_left`` is its left one, for a plot, a view and an overview."""
    encoding = {"x": ["x"], "y": ["y"]}
    asked = {"margin_left": 70, "margin_bottom": 90}
    meta = client.post(
        "/api/plot", json={"encoding": encoding, **SIZE, **HIDE_NULLS, **asked}
    ).json()["meta"]
    assert (meta["margin_left"], meta["margin_bottom"]) == (70, 90)
    body = {**SIZE, "margin_bottom": 120, "x_ranges": [[-1, 1]], "y_ranges": [[-1, 1]]}
    view = client.post("/api/view", json=body).json()["meta"]
    assert (view["margin_left"], view["margin_bottom"]) == (50, 120)
    high = {**SIZE, "margin_bottom": 10_000}
    overview = client.post("/api/overview", json=high).json()["meta"]
    assert overview["margin_bottom"] == 300 - MARGIN_TOP - 17 - 1


def test_view_and_overview_need_a_plot(client: TestClient) -> None:
    """Zooming or resizing before a plot is refused."""
    body = {**SIZE, "x_ranges": [[0, 1]], "y_ranges": [[0, 1]]}
    assert client.post("/api/view", json=body).status_code == 409
    assert client.post("/api/overview", json=SIZE).status_code == 409


def test_view_zooms_and_reuses_an_unchanged_result(client: TestClient) -> None:
    """A zoomed view aggregates again; the same view at the same size does not."""
    _plot(client)
    body = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [[-1, 1]]}
    first = client.post("/api/view", json=body).json()["meta"]
    assert first["x_ranges"] == [[-1, 1]]
    again = client.post("/api/view", json=body).json()["meta"]
    assert again["task"] == first["task"]
    assert again["task_seconds"] == 0.0
    bad = {**SIZE, "x_ranges": [], "y_ranges": [[-1, 1]]}
    assert client.post("/api/view", json=bad).status_code == 400


def test_overview_at_another_size(client: TestClient) -> None:
    """The overview at another size aggregates again; at its own size it does not."""
    plotted = _plot(client)["meta"]
    same = client.post("/api/overview", json=SIZE).json()["meta"]
    assert same["task"] == plotted["task"]
    larger = client.post("/api/overview", json={"width": 800, "height": 600})
    resized = larger.json()["meta"]
    assert resized["task"] != plotted["task"]
    assert resized["x_ranges"] == plotted["x_ranges"]


def test_filter_narrows_the_rows(client: TestClient) -> None:
    """A local filter keeps only the matching rows."""
    every = _plot(client)["meta"]["rows"]
    filters = [{"column": "color", "levels": ["a"]}]
    narrowed = _plot(client, filters=filters)["meta"]
    assert narrowed["rows"] < every
    assert narrowed["filters"][0]["column"] == "color"
    bad = client.post(
        "/api/plot",
        json={"encoding": ENCODING, **SIZE, "filters": [{"column": "nope"}]},
    )
    assert bad.status_code == 400
    blank = client.post(
        "/api/plot",
        json={
            "encoding": ENCODING,
            **SIZE,
            "filters": [{"column": "color", "contains": "  "}],
        },
    )
    assert blank.status_code == 400


def test_selection_and_table(client: TestClient) -> None:
    """A box selects rows as a layer; the table lists them, the plot's columns first; ending the selection forgets them."""
    meta = _plot(client)["meta"]
    assert client.post("/api/selection", json={"task": meta["task"]}).status_code == 409
    box = {"task": meta["task"], "panel": 0, "x_range": [5, -5], "y_range": [-5, 5]}
    selected = client.post("/api/selection", json=box).json()
    assert selected["base"] == meta["task"]
    assert selected["selection"]["x_range"] == [-5, 5]
    assert selected["selection"]["col"] == "p"
    assert 0 < selected["rows"] < meta["rows"]
    layer = client.get(f"/api/images/{selected['task']}")
    assert layer.status_code == 200

    again = client.post("/api/selection", json={"task": meta["task"]}).json()
    assert again["rows"] == selected["rows"]

    info = client.get("/api/table/info").json()
    assert info["total_rows"] == selected["rows"]
    assert [c["name"] for c in info["columns"]] == ["x", "y", "color", "facet", "label"]
    assert info["total_columns"] == 5
    assert len(read_table(client)["index"]) == selected["rows"]

    no_panel = {**box, "panel": 9}
    assert client.post("/api/selection", json=no_panel).status_code == 400
    assert client.delete("/api/selection").json() == {}
    assert client.get("/api/table/info").status_code == 409


def _select(client: TestClient) -> None:
    """Draw `ENCODING` and select a box of its first panel."""
    meta = _plot(client)["meta"]
    box = {"task": meta["task"], "panel": 0, "x_range": [-5, 5], "y_range": [-5, 5]}
    assert client.post("/api/selection", json=box).status_code == 200


def _position(client: TestClient, column: str) -> Response:
    return client.get("/api/table/position", params={"column": column})


def test_the_table_position_counts_as_the_table_reads(client: TestClient) -> None:
    """A column's position is its place in the table's range of columns read, with the table's columns; an unknown name is 404, no selection 409."""
    assert _position(client, "x").status_code == 409
    _select(client)
    assert _position(client, "x").json() == {"position": 0, "total_columns": 5}
    label = _position(client, "label").json()
    assert label == {"position": 4, "total_columns": 5}
    request = {"seq": 1, "rows": [0, 1], "columns": [label["position"], label["position"] + 1]}
    page = client.post("/api/table/read", json=request).json()
    assert [c["name"] for c in page["columns"]] == ["label"]
    unknown = _position(client, "nope")
    assert unknown.status_code == 404
    assert unknown.json() == {"detail": "unknown column"}
    assert client.delete("/api/selection").json() == {}
    gone = _position(client, "x")
    assert gone.status_code == 409
    assert gone.json() == {"detail": "no selection"}


def test_the_table_position_of_a_flag_column_is_last(client: TestClient) -> None:
    """A flag column comes after the source's columns in the table, and its position says so."""
    response = client.post("/api/flags", json={"column": "x", "op": "ge", "value": 0})
    assert response.status_code == 200, response.text
    flag = response.json()["name"]
    _select(client)
    assert _position(client, flag).json() == {"position": 5, "total_columns": 6}


def test_a_graph_without_x_draws_one_band(client: TestClient) -> None:
    """Without an x column, numeric y columns have their boxes in one band; a box selects rows of it."""
    encoding = {"y": ["y"], "color": "color", "elements": ["box"]}
    response = client.post(
        "/api/plot", json={"encoding": encoding, **SIZE, **HIDE_NULLS}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    meta = body["meta"]
    assert meta["one_band"] is True
    assert meta["undrawn"] == []
    assert meta["x_ranges"] == [[-0.5, 0.5]]
    assert {b[1] for p in meta["panels"] for b in p["boxes"]} == {0, 1, 2}
    assert body["figure"]["layout"]["xaxis"]["ticktext"] == ["a", "b", "c"]
    box = {"task": meta["task"], "panel": 0, "x_range": [-0.5, 0.5], "y_range": [-1, 1]}
    selected = client.post("/api/selection", json=box).json()
    assert selected["rows"] > 0
    table = read_table(client)
    assert table["rows"] == selected["rows"]
    assert [c["name"] for c in table["columns"]][:2] == ["y", "color"]


def test_summary(client: TestClient) -> None:
    """The filter pane's summary of a column; an unknown column is refused."""
    summary = client.get("/api/summary", params={"column": "color"}).json()
    assert summary["column"] == "color"
    assert client.get("/api/summary", params={"column": "nope"}).status_code == 400


@pytest.fixture
def folder_client(
    serve: Callable[..., AbstractContextManager[TestClient]], folder_path: Path
) -> Iterator[TestClient]:
    """Serve the folder `folder_path` with the token in a cookie."""
    with serve([folder_path]) as started:
        yield started


@pytest.fixture
def files_client(
    serve: Callable[..., AbstractContextManager[TestClient]], folder_path: Path
) -> Iterator[TestClient]:
    """Serve the Parquet files of `folder_path`, given out of order, as one input."""
    files = ["part-10.parquet", "part-1.parquet", "part-2.parquet", "part-1.parquet"]
    with serve([folder_path / f for f in files]) as started:
        yield started


@pytest.mark.parametrize("served", ["folder_client", "files_client"])
def test_a_folder_plots_selects_and_lists_as_one_table(
    served: str, request: pytest.FixtureRequest, folder_frame: pl.DataFrame
) -> None:
    """A folder's files, or several files, read as one table in natural order.

    Its casts are told, and plot, table and summary work; a file given twice
    is read once.
    """
    client = request.getfixturevalue(served)
    source = client.get("/api/source").json()
    assert source["files"] == 3
    assert source["rows"] == folder_frame.height
    assert source["casts"] == [
        {"name": "n", "dtypes": ["Int32", "Int64"], "dtype": "Int64"}
    ]
    schema = client.get("/api/schema").json()
    assert [c["name"] for c in schema] == [*folder_frame.columns, "source", "filename"]
    meta = _plot(client)["meta"]
    assert (
        meta["rows"]
        == folder_frame.filter(
            pl.col("x").is_finite(), pl.col("color").is_not_null()
        ).height
    )
    box = {"task": meta["task"], "panel": 0, "x_range": [-5, 5], "y_range": [-5, 5]}
    selected = client.post("/api/selection", json=box).json()
    table = read_table(client)
    assert table["rows"] == selected["rows"]
    names = [c["name"] for c in table["columns"]]
    assert names == ["x", "y", "color", "facet", "label", "n", "source", "filename"]
    rows = folder_frame[table["index"]]
    columns = table_values(table)
    assert columns["label"] == shown(rows["label"].to_list())
    assert columns["n"] == shown(rows["n"].to_list())
    summary = client.get("/api/summary", params={"column": "n"}).json()
    assert summary["nulls"] == folder_frame["n"].null_count()


def test_several_paths_with_a_folder_are_refused(
    serve: Callable[..., AbstractContextManager[TestClient]],
    folder_path: Path,
    scatter_path: Path,
) -> None:
    """Several paths must all be files; a folder among them fails Load with 400."""
    with serve([scatter_path, folder_path]) as client:
        response = client.get("/api/schema")
    assert response.status_code == 400
    assert str(folder_path) in response.json()["detail"]


def test_the_hover_limit_is_shared_by_the_overview_and_the_view(
    client: TestClient,
    serve: Callable[..., AbstractContextManager[TestClient]],
    scatter_path: Path,
) -> None:
    """A view gets the room the overview leaves; without room for x and y it has no hover.

    The results a task replaces count too: they go only once the new one
    is open, so they are on disk while it is written.
    """
    unlimited = _plot(client)["meta"]["hover"]
    assert unlimited["files"] and unlimited["dropped"] == []
    settings = Settings(hover=HoverSettings(max_temp_gb=(unlimited["bytes"] + 1000) / 2**30))
    with serve([scatter_path], settings=settings) as limited:
        meta = _plot(limited)["meta"]
        assert meta["hover"]["files"] and meta["hover"]["dropped"] == []
        assert meta["hover"]["kept"] == ["x", "y", "color", "facet"]
        body = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [[-1, 1]]}
        view = limited.post("/api/view", json=body).json()["meta"]
        assert view["hover"]["files"] is False
        assert view["hover"]["dropped"] == ["x", "y", "color", "facet"]
        assert view["hover"]["limit_gb"] == settings.hover.max_temp_bytes / 2**30
        params = {"task": view["task"], "panel": 0, "fx": 0, "fy": 0, "sx": 1, "sy": 1}
        assert limited.get("/api/hover", params=params).json() == {"hit": None}
        # A new plot is written beside the old overview, which leaves no room.
        again = _plot(limited)["meta"]["hover"]
        assert again["files"] is False
        assert meta["hover"]["bytes"] + again["bytes"] <= settings.hover.max_temp_bytes
        # The old results are gone now, so the next plot has the whole limit.
        assert _plot(limited)["meta"]["hover"]["files"]


def test_a_categorical_axis_plots_zooms_filters_and_selects(client: TestClient) -> None:
    """A text column on x is drawn in bands; a view, another filter, a box and the table follow them."""
    encoding = {"x": ["color"], "y": ["y"], "col": "facet"}
    plotted = client.post(
        "/api/plot", json={"encoding": encoding, **SIZE, **HIDE_NULLS}
    ).json()
    meta = plotted["meta"]
    assert meta["x_ranges"] == [[-0.5, 2.5]]
    assert meta["axis_levels"] == {"color": ["a", "b", "c"]}
    assert meta["rows"] == 2002

    view = {**SIZE, "x_ranges": [[0.5, 1.5]], "y_ranges": meta["y_ranges"]}
    zoomed = client.post("/api/view", json=view).json()["meta"]
    assert 0 < zoomed["rows"] < meta["rows"]
    filters = [{"column": "facet", "levels": ["p"]}]
    narrowed = client.post("/api/overview", json={**SIZE, "filters": filters})
    narrowed = narrowed.json()["meta"]
    assert 0 < narrowed["rows"] < meta["rows"]

    box = {
        "task": narrowed["task"],
        "panel": 0,
        "x_range": [0.5, 1.5],
        "y_range": [-5, 5],
    }
    selected = client.post("/api/selection", json=box).json()
    assert selected["rows"] > 0
    table = read_table(client)
    assert table["rows"] == selected["rows"]
    assert set(table_values(table)["color"]) == {"b"}


def test_box_plots_plot_zoom_filter_and_select(client: TestClient) -> None:
    """Box plots of y by a text column: the figure holds them, a zoom keeps them, a filter finds them again, and a box selects by level."""
    encoding = {"x": ["color"], "y": ["y"], "elements": ["box"]}
    plotted = client.post(
        "/api/plot", json={"encoding": encoding, **SIZE, **HIDE_NULLS}
    ).json()
    meta = plotted["meta"]
    assert meta["undrawn"] == []
    (panel,) = meta["panels"]
    assert panel["points"] is False
    assert [b[0] for b in panel["boxes"]] == [0, 1, 2]
    assert sum(b[2] for b in panel["boxes"]) == 2002
    # Only the outliers are drawn as points.
    assert 0 < meta["rows"] < 2002
    # A box over part of the band of b selects its rows, inside the box plot too.
    box = {"task": meta["task"], "panel": 0, "x_range": [0.7, 1.1], "y_range": [-9, 9]}
    selected = client.post("/api/selection", json=box).json()
    assert selected["rows"] == panel["boxes"][1][2]

    view = {**SIZE, "x_ranges": [[0.5, 2.5]], "y_ranges": meta["y_ranges"]}
    zoomed = client.post("/api/view", json=view).json()["meta"]
    assert zoomed["panels"][0]["boxes"] == panel["boxes"]
    filters = [{"column": "facet", "levels": ["p"]}]
    narrowed = client.post("/api/overview", json={**SIZE, "filters": filters})
    boxes = narrowed.json()["meta"]["panels"][0]["boxes"]
    assert 0 < sum(b[2] for b in boxes) < 2002

    numeric_x = {"x": ["x"], "y": ["y"], "elements": ["box"]}
    plotted = client.post(
        "/api/plot", json={"encoding": numeric_x, **SIZE, **HIDE_NULLS}
    ).json()
    assert plotted["meta"]["undrawn"] == ["box"]
    assert plotted["meta"]["panels"][0]["points"] is True


def test_smoothing_lines_plot_zoom_filter_and_select(client: TestClient) -> None:
    """Smoothing lines of y on x: one per facet cell and series, kept by a zoom, fitted again for a filter, and of the method asked for."""
    encoding = {**ENCODING, "elements": ["smooth"]}
    plotted = client.post(
        "/api/plot", json={"encoding": encoding, **SIZE, **HIDE_NULLS}
    ).json()
    meta = plotted["meta"]
    assert meta["undrawn"] == []
    assert [p["points"] for p in meta["panels"]] == [False, False]
    # Without points, no row is drawn as one.
    assert meta["rows"] == 0
    for panel in meta["panels"]:
        assert sorted(line[0] for line in panel["smooths"]) == [0, 1, 2]
        for _, xs, ys in panel["smooths"]:
            assert len(xs) == len(ys) > 2
            assert xs == sorted(xs)
    lines = meta["panels"][0]["smooths"]
    box = {"task": meta["task"], "panel": 0, "x_range": [-9, 9], "y_range": [-9, 9]}
    selected = client.post("/api/selection", json=box).json()
    assert 0 < selected["rows"] < 2002

    view = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": meta["y_ranges"]}
    zoomed = client.post("/api/view", json=view).json()["meta"]
    assert zoomed["panels"][0]["smooths"] == lines
    filters = [{"column": "x", "range": [0, 5]}]
    narrowed = client.post("/api/overview", json={**SIZE, "filters": filters})
    narrowed_lines = narrowed.json()["meta"]["panels"][0]["smooths"]
    assert min(x for _, xs, _ in narrowed_lines for x in xs) >= 0

    lowess = client.post(
        "/api/plot",
        json={
            "encoding": {**encoding, "elements": ["points", "smooth"]},
            **SIZE,
            **HIDE_NULLS,
            "smooth": {"method": "lowess", "frac": 0.3},
        },
    ).json()["meta"]
    assert lowess["rows"] == 2000
    assert lowess["panels"][0]["smooths"] != lines
    bad = client.post(
        "/api/plot",
        json={"encoding": encoding, **SIZE, "smooth": {"method": "spline"}},
    )
    assert bad.status_code == 400
    banded = {"x": ["color"], "y": ["y"], "elements": ["smooth"]}
    plotted = client.post(
        "/api/plot", json={"encoding": banded, **SIZE, **HIDE_NULLS}
    ).json()
    assert plotted["meta"]["undrawn"] == ["smooth"]
    assert plotted["meta"]["panels"][0]["points"] is True


def test_reference_statistics_plot_zoom_and_filter(
    client: TestClient, scatter_frame: pl.DataFrame
) -> None:
    """The statistics asked for lie in each panel's meta, a zoom keeps them, a filter finds those of its rows; a column not of the graph is left out and a wrong shape refused."""
    asked = {"y": {"moments": True, "quantiles": [50]}, "label": {"moments": True}}
    body = {"encoding": ENCODING, **SIZE, **HIDE_NULLS, "ref_stats": asked}
    meta = client.post("/api/plot", json=body).json()["meta"]
    assert meta["ref_stats_asked"] == {"y": {"moments": True, "quantiles": [50.0], "sigma": 0.0}}
    rows = scatter_frame.filter(
        pl.col("x").is_finite(), pl.col("y").is_finite(), pl.col("color").is_not_null()
    )
    stats = []
    for panel in meta["panels"]:
        assert panel["ref_stats"]["x"] is None
        found = panel["ref_stats"]["y"]
        values = rows.filter(pl.col("facet") == panel["facet"][1])["y"]
        assert found["n"] == values.len()
        assert found["mean"] == pytest.approx(values.mean(), rel=1e-9)
        assert found["std"] == pytest.approx(values.std(), rel=1e-9)
        assert found["quantiles"] == [[50.0, pytest.approx(values.median(), rel=1e-12)]]
        stats.append(found)

    view = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": meta["y_ranges"]}
    zoomed = client.post("/api/view", json=view).json()["meta"]
    assert [p["ref_stats"]["y"] for p in zoomed["panels"]] == stats
    filters = [{"column": "x", "range": [0, 5]}]
    narrowed = client.post("/api/overview", json={**SIZE, "filters": filters}).json()
    for panel in narrowed["meta"]["panels"]:
        values = rows.filter(
            pl.col("facet") == panel["facet"][1], pl.col("x").is_between(0, 5)
        )["y"]
        assert panel["ref_stats"]["y"]["n"] == values.len()
        assert panel["ref_stats"]["y"]["mean"] == pytest.approx(values.mean(), rel=1e-9)

    for bad in ([], {"y": {"moments": "yes"}}, {"y": {"quantiles": [101]}}):
        response = client.post("/api/plot", json={**body, "ref_stats": bad})
        assert response.status_code == 400


def test_show_null_rows_is_on_unless_asked_off_and_checked(client: TestClient) -> None:
    """The null color draws by default and when asked, apart when off; a setting that is no boolean is refused."""
    for extra in ({}, {"show_null_rows": {}}, {"show_null_rows": {"color": True}}):
        response = client.post(
            "/api/plot", json={"encoding": ENCODING, **SIZE, **extra}
        )
        meta = response.json()["meta"]
        assert meta["series"] == ["a", "b", "c", MISSING]
        assert meta["colors"][-1] == MISSING_COLOR
        assert meta["rows"] == 2001
    assert _plot(client)["meta"]["series"] == ["a", "b", "c"]
    for bad in ("yes", 1, None, ["color"]):
        response = client.post(
            "/api/plot",
            json={"encoding": ENCODING, **SIZE, "show_null_rows": {"color": bad}},
        )
        assert response.status_code == 422, bad
    for unknown in ({"color": True, "facet": True}, {"overlay": False}):
        response = client.post(
            "/api/plot", json={"encoding": ENCODING, **SIZE, "show_null_rows": unknown}
        )
        assert response.status_code == 422
    # The old name of the symbol role is no role.
    old = {"x": ["x"], "y": ["y"], "overlay": "color"}
    response = client.post("/api/plot", json={"encoding": old, **SIZE})
    assert response.status_code == 400
    # Symbol alone draws its null rows by its own setting, not Color's.
    alone = {"x": ["x"], "y": ["y"], "symbol": "color"}
    for show, levels in (
        ({"color": False, "symbol": True}, ["a", "b", "c", MISSING]),
        ({"color": True, "symbol": False}, ["a", "b", "c"]),
    ):
        response = client.post(
            "/api/plot", json={"encoding": alone, **SIZE, "show_null_rows": show}
        )
        meta = response.json()["meta"]
        assert meta["series"] == ["None"]
        assert meta["symbol"]["levels"] == levels
    assert meta["symbol"]["shapes"][-1] != "x"
    response = client.post("/api/plot", json={"encoding": alone, **SIZE})
    assert response.json()["meta"]["symbol"]["shapes"][-1] == "x"


def test_the_missing_symbol_level_is_an_x_until_given_a_shape(
    client: TestClient,
) -> None:
    """The symbol's missing level takes the x, the other levels never do; its shape and size are picked by its own name."""
    encoding = {"x": ["x"], "y": ["y"], "color": "facet", "symbol": "color"}
    meta = client.post("/api/plot", json={"encoding": encoding, **SIZE}).json()["meta"]
    assert meta["symbol"]["levels"] == ["a", "b", "c", MISSING]
    assert meta["symbol"]["shapes"] == ["circle", "square", "triangle-up", "x"]
    picked = client.post(
        "/api/plot",
        json={
            "encoding": encoding,
            **SIZE,
            "level_shapes": {MISSING: "square", "a": "x"},
            "shape_sizes": {MISSING: 11},
        },
    ).json()["meta"]
    assert picked["symbol"]["shapes"] == ["x", "square", "triangle-up", "square"]
    assert picked["symbol"]["sizes"][-1] == 11
    assert picked["symbol"]["sizes"][0] != 11


def test_symbol_plots_shapes_selects_and_hovers(client: TestClient) -> None:
    """Symbol beside color draws a series per pair of levels in the size asked; alone, its shapes in the one color."""
    encoding = {"x": ["x"], "y": ["y"], "color": "color", "symbol": "facet"}
    plotted = client.post(
        "/api/plot", json={"encoding": encoding, **SIZE, **HIDE_NULLS, "shape_size": 9}
    ).json()
    meta = plotted["meta"]
    assert meta["undrawn"] == []
    assert meta["series"] == ["a", "b", "c"]
    assert meta["color"]["shapes"] == 2
    assert meta["symbol"]["column"] == "facet"
    assert meta["symbol"]["levels"] == ["p", "q"]
    assert meta["marker_size"] == 9
    assert [len(k) for k in meta["symbol"]["kernels"]] == [9, 9]
    assert len(meta["images"]) == 6 and all(meta["images"])
    assert meta["grid"]["n_series"] == 6
    hover = client.get(
        "/api/hover",
        params={
            "task": meta["task"],
            "panel": 0,
            "fx": meta["grid"]["width"] / 2,
            "fy": meta["grid"]["height"] / 2,
            "sx": 1,
            "sy": 1,
            "order": ",".join(str(s) for s in range(5, -1, -1)),
        },
    ).json()["hit"]
    assert hover["values"]["color"] == "abc"[hover["series"] // 2]
    assert hover["values"]["facet"] == "pq"[hover["series"] % 2]
    box = {"task": meta["task"], "panel": 0, "x_range": [-5, 5], "y_range": [-5, 5]}
    selected = client.post("/api/selection", json=box).json()
    assert 0 < selected["rows"] <= meta["rows"]
    assert len(selected["images"]) == 6

    alone = {"x": ["x"], "y": ["y"], "symbol": "facet"}
    meta = client.post(
        "/api/plot",
        json={
            "encoding": alone,
            **SIZE,
            **HIDE_NULLS,
            "shape_sizes": {"q": 3},
            "level_shapes": {"p": "square"},
        },
    ).json()["meta"]
    assert meta["series"] == ["None"]
    assert meta["color"]["column"] is None
    assert meta["color"]["shapes"] == 2
    assert meta["symbol"]["levels"] == ["p", "q"]
    assert meta["symbol"]["shapes"] == ["square", "square"]
    assert meta["symbol"]["sizes"] == [SHAPE_SIZE, 3]
    assert meta["marker_size"] == SHAPE_SIZE
    assert len(meta["images"]) == 2
    # The circles of the points without a symbol take the smaller default.
    bare = {"x": ["x"], "y": ["y"]}
    meta = client.post("/api/plot", json={"encoding": bare, **SIZE}).json()["meta"]
    assert meta["marker_size"] == POINT_SIZE

    bad = {"encoding": encoding, **SIZE, "shape_size": 8}
    assert client.post("/api/plot", json=bad).status_code == 400

    # A level takes a size of its own; the others keep the size of every series.
    meta = client.post(
        "/api/plot",
        json={"encoding": encoding, **SIZE, "shape_size": 9, "shape_sizes": {"q": 3}},
    ).json()["meta"]
    assert meta["marker_size"] == 9
    assert meta["symbol"]["sizes"] == [9, 3]
    assert [len(k) for k in meta["symbol"]["kernels"]] == [9, 3]
    bad = {"encoding": encoding, **SIZE, "shape_sizes": {"q": 4}}
    assert client.post("/api/plot", json=bad).status_code == 400

    # A level takes a shape of its own, drawn in the legend in its size.
    meta = client.post(
        "/api/plot",
        json={
            "encoding": encoding,
            **SIZE,
            "shape_sizes": {"q": 9},
            "level_shapes": {"q": "x"},
        },
    ).json()["meta"]
    assert meta["symbol"]["shapes"] == [SHAPES[0], "x"]
    assert meta["symbol"]["kernels"][1] == kernel("x", 9).astype(int).tolist()
    choices = meta["symbol"]["choices"]
    assert [c["name"] for c in choices] == list(SHAPES)
    assert choices[3]["kernel"] == kernel(SHAPES[3], 9).astype(int).tolist()
    bad = {"encoding": encoding, **SIZE, "level_shapes": {"q": "star"}}
    assert client.post("/api/plot", json=bad).status_code == 400


def _save(client: TestClient, task: int, **body: object) -> Response:
    """Write the rows of a plot (Parquet, drawn rows and columns, no filter unless asked) and fetch the file."""
    request = {
        "format": "parquet",
        "rows": "drawn",
        "columns": "drawn",
        "filters": [],
        "export": "t",
        **body,
    }
    written = client.post(f"/api/plot-data/{task}", json=request)
    assert written.status_code == 200, written.text
    return client.get(f"/api/plot-data/file/{written.json()['file']}")


def test_plot_data_saves_the_drawn_rows(
    tmp_path: Path, client: TestClient, scatter_frame: pl.DataFrame
) -> None:
    """The data of a plot is its rows, as Parquet or CSV, whatever the zoom; a file is fetched once."""
    meta = _plot(client)["meta"]
    response = _save(client, meta["task"])
    assert response.status_code == 200, response.text
    assert re.fullmatch(
        r'attachment; filename="scatter_\d{8}-\d{6}\.parquet"',
        response.headers["content-disposition"],
    )
    table = pl.read_parquet(io.BytesIO(response.content))
    assert table.columns == ["index", "x", "y", "color", "facet"]
    assert table.height == meta["rows"]
    # The task's directory is gone once the file is sent.
    assert list((tmp_path / "run" / "table").iterdir()) == []

    # A zoom does not change it; the CSV holds the same rows.
    view = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [[-1, 1]]}
    assert client.post("/api/view", json=view).status_code == 200
    csv = _save(client, meta["task"], format="csv")
    assert csv.content.startswith("\ufeff".encode())
    assert csv.headers["content-disposition"].endswith('.csv"')
    assert pl.read_csv(io.BytesIO(csv.content)).equals(table)

    # Every column, and every row: the null and infinite x too, last.
    every = _save(client, meta["task"], rows="filtered", columns="all")
    table = pl.read_parquet(io.BytesIO(every.content))
    assert table.drop("index").equals(scatter_frame[_indices(scatter_frame)])

    written = client.post(
        f"/api/plot-data/{meta['task']}",
        json={"format": "csv", "rows": "drawn", "columns": "drawn", "filters": [], "export": "t"},
    ).json()["file"]
    assert client.get(f"/api/plot-data/file/{written}").status_code == 200
    assert client.get(f"/api/plot-data/file/{written}").status_code == 404


def test_plot_data_refuses_bad_requests(client: TestClient) -> None:
    """A missing or unknown format, rows, columns or filters is 422; a filter that does not fit the data is 400; a result no longer drawn is 404."""
    task = _plot(client)["meta"]["task"]
    good = {"format": "csv", "rows": "drawn", "columns": "drawn", "filters": [], "export": "t"}
    for bad in (
        {**good, "format": "xlsx"},
        {**good, "rows": "all"},
        {**good, "columns": "some"},
        {k: v for k, v in good.items() if k != "rows"},
        {k: v for k, v in good.items() if k != "filters"},
    ):
        response = client.post(f"/api/plot-data/{task}", json=bad)
        assert response.status_code == 422, bad
    unknown = {**good, "filters": [{"column": "nope", "levels": ["a"]}]}
    assert client.post(f"/api/plot-data/{task}", json=unknown).status_code == 400
    assert client.post(f"/api/plot-data/{task + 99}", json=good).status_code == 404


def test_plot_data_without_free_space_for_its_batches_is_refused(
    tmp_path: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A file written a batch of its columns after another whose temporary files do not fit in the free space is 400 with why, and leaves no task's directory.

    The task runs in this process, as a worker of the table's pool would,
    so that its thresholds and the free space are this test's.
    """
    meta = _plot(client)["meta"]
    run = TaskBroker.run

    async def inline(self: TaskBroker, task: object, pool: str = "plot") -> TaskEnd:
        if not isinstance(task, PlotDataTask):
            return await run(self, task, pool)
        out = tmp_path / "run" / DIRS[pool] / "inline"
        out.mkdir(parents=True)
        await asyncio.to_thread(run_plot_data, task, out, lambda _: None)
        return TaskEnd(1, out, {"type": "done"})

    monkeypatch.setattr(TaskBroker, "run", inline)
    monkeypatch.setattr(batchwrite, "BATCH_MIN_BYTES", 0)
    usage = shutil.disk_usage(tmp_path)
    monkeypatch.setattr(shutil, "disk_usage", lambda _: usage._replace(free=1_000))
    body = {"format": "parquet", "rows": "filtered", "columns": "all", "filters": [], "export": "t"}
    refused = client.post(f"/api/plot-data/{meta['task']}", json=body)
    assert refused.status_code == 400
    assert re.fullmatch(
        r"Not enough free disk space \(the temporary files need \d+\.\d GB, 0\.0 GB free\)",
        refused.json()["detail"],
    )
    assert list((tmp_path / "run" / "table").iterdir()) == []


# A filter the overview is drawn with, and one the page adds while zoomed
# (Issue #438): the view is aggregated with both, the overview is not.
COLOR_A = {"column": "color", "levels": ["a"]}
UPPER_Y = {"column": "y", "range": [0, 5]}


def _indices(frame: pl.DataFrame, *conditions: pl.Expr) -> list[int]:
    """Return the row numbers of the rows of `frame` that meet `conditions`, in the order a file of a plot of X x holds them: by x, then by row number, rows without an x last."""
    x = pl.col("x")
    missing = x.is_null() | ~x.is_finite()
    return (
        frame.with_row_index()
        .filter(*conditions)
        .sort([missing, pl.when(~missing).then(x), pl.col("index")], nulls_last=True)["index"]
        .to_list()
    )


def test_plot_data_rows_follow_the_filters_asked_not_the_overview(
    client: TestClient, scatter_frame: pl.DataFrame
) -> None:
    """The rows saved are those of the request's filters, though the overview was drawn with others: the drawn rows and the filtered ones."""
    meta = _plot(client, filters=[COLOR_A])["meta"]
    view = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [None], "filters": [COLOR_A, UPPER_Y]}
    assert client.post("/api/view", json=view).status_code == 200
    both = [pl.col("color") == "a", pl.col("y").is_between(0, 5)]

    drawn = _save(client, meta["task"], filters=[COLOR_A, UPPER_Y])
    table = pl.read_parquet(io.BytesIO(drawn.content))
    assert table.columns == ["index", "x", "y", "color", "facet"]
    expected = _indices(scatter_frame, *both, pl.col("x").is_finite())
    assert table["index"].to_list() == expected

    filtered = _save(client, meta["task"], rows="filtered", filters=[COLOR_A, UPPER_Y])
    # The null x passes the filter alone.
    assert pl.read_parquet(io.BytesIO(filtered.content))["index"].to_list() == _indices(
        scatter_frame, *both
    )


def test_plot_data_reads_a_filter_column_the_overview_does_not(
    client: TestClient, scatter_frame: pl.DataFrame
) -> None:
    """A filter on a column the overview neither draws nor filters on narrows the rows, and the drawn columns hold it in the input's order."""
    meta = _plot(client)["meta"]
    label = {"column": "label", "contains": "r1"}
    response = _save(client, meta["task"], filters=[label])
    assert response.status_code == 200, response.text
    table = pl.read_parquet(io.BytesIO(response.content))
    assert table.columns == ["index", "x", "y", "label", "color", "facet"]
    expected = _indices(
        scatter_frame,
        pl.col("label").str.contains("r1", literal=True),
        pl.col("x").is_finite(),
        pl.col("color").is_not_null(),
    )
    assert table["index"].to_list() == expected


BOX_ENCODING = {"x": ["color"], "y": ["y"], "elements": ["box"]}


def _save_statistics(client: TestClient, task: int, **body: object) -> Response:
    """Write the statistics of a plot (Parquet, no filter unless asked) and fetch the file."""
    request = {"format": "parquet", "filters": [], "export": "t", **body}
    written = client.post(f"/api/plot-data/{task}/statistics", json=request)
    assert written.status_code == 200, written.text
    return client.get(f"/api/plot-data/file/{written.json()['file']}")


def _box_counts(frame: pl.DataFrame, *conditions: pl.Expr) -> list[tuple[str, int]]:
    """Return the rows of each color level of a box plot of y by color among the rows of `conditions`."""
    rows = frame.filter(pl.col("color").is_not_null(), pl.col("y").is_finite(), *conditions)
    return rows.group_by("color").len().sort("color").rows()


def test_statistics_data_saves_the_statistics_of_the_box_plots(
    client: TestClient, scatter_frame: pl.DataFrame
) -> None:
    """A plot of box plots saves a row of statistics for each box, as Parquet or CSV, whatever the zoom, under a name of its own (Issue #750)."""
    plotted = client.post("/api/plot", json={"encoding": BOX_ENCODING, **SIZE, **HIDE_NULLS}).json()
    meta = plotted["meta"]
    assert meta["statistics"] is True
    response = _save_statistics(client, meta["task"])
    assert re.fullmatch(
        r'attachment; filename="scatter_statistics_\d{8}-\d{6}\.parquet"',
        response.headers["content-disposition"],
    )
    table = pl.read_parquet(io.BytesIO(response.content))
    assert table.columns[:3] == ["color", "y_column", "n"]
    assert table.select("color", "n").rows() == _box_counts(scatter_frame)
    assert table["median"].to_list() == [b[5] for b in meta["panels"][0]["boxes"]]

    view = {**SIZE, "x_ranges": [[0.5, 2.5]], "y_ranges": meta["y_ranges"]}
    assert client.post("/api/view", json=view).status_code == 200
    csv = _save_statistics(client, meta["task"], format="csv")
    assert csv.headers["content-disposition"].endswith('.csv"')
    assert pl.read_csv(io.BytesIO(csv.content)).equals(table)


def test_statistics_data_follow_the_filters_asked_not_the_overview(
    client: TestClient, scatter_frame: pl.DataFrame
) -> None:
    """The statistics saved are of the request's filters, though the overview was drawn with others: those of a filter added while zoomed, and of one taken away."""
    facet_p = {"column": "facet", "levels": ["p"]}
    body = {"encoding": BOX_ENCODING, **SIZE, **HIDE_NULLS, "filters": [facet_p]}
    meta = client.post("/api/plot", json=body).json()["meta"]
    view = {**SIZE, "x_ranges": [[0.5, 2.5]], "y_ranges": [None], "filters": [facet_p, UPPER_Y]}
    assert client.post("/api/view", json=view).status_code == 200

    def counts(filters: list[dict]) -> list[tuple[str, int]]:
        table = pl.read_parquet(io.BytesIO(_save_statistics(client, meta["task"], filters=filters).content))
        return table.select("color", "n").rows()

    in_p = pl.col("facet") == "p"
    assert counts([facet_p]) == _box_counts(scatter_frame, in_p)
    assert counts([facet_p, UPPER_Y]) == _box_counts(
        scatter_frame, in_p, pl.col("y").is_between(0, 5)
    )
    assert counts([]) == _box_counts(scatter_frame)


def test_statistics_data_refuses_a_plot_without_them_and_bad_requests(client: TestClient) -> None:
    """A plot of points alone has no statistics (409); a result no longer drawn is 404; a missing filter or a field of the rows is 422."""
    task = _plot(client)["meta"]["task"]
    good = {"format": "csv", "filters": [], "export": "t"}
    response = client.post(f"/api/plot-data/{task}/statistics", json=good)
    assert (response.status_code, response.json()["detail"]) == (409, "no statistics")
    task = client.post("/api/plot", json={"encoding": BOX_ENCODING, **SIZE}).json()["meta"]["task"]
    assert client.post(f"/api/plot-data/{task + 99}/statistics", json=good).status_code == 404
    for bad in ({**good, "rows": "drawn"}, {k: v for k, v in good.items() if k != "filters"}):
        assert client.post(f"/api/plot-data/{task}/statistics", json=bad).status_code == 422


def test_selection_data_saves_the_selected_rows(
    tmp_path: Path, client: TestClient, scatter_frame: pl.DataFrame
) -> None:
    """Without a selection, 409 ``no selection``; with one, its rows in the drawn or all columns, named ``_selected_``, fetched once."""
    meta = _plot(client)["meta"]
    request = {"format": "csv", "columns": "drawn", "export": "t"}
    refused = client.post("/api/plot-data/selection", json=request)
    assert refused.status_code == 409
    assert refused.json() == {"detail": "no selection"}
    box = {"task": meta["task"], "panel": 0, "x_range": [-1, 1], "y_range": [-1, 1]}
    selected = client.post("/api/selection", json=box).json()
    assert 0 < selected["rows"] < meta["rows"]

    written = client.post("/api/plot-data/selection", json=request)
    assert written.status_code == 200, written.text
    name = written.json()["name"]
    assert re.fullmatch(r"scatter_selected_\d{8}-\d{6}\.csv", name)
    csv = client.get(f"/api/plot-data/file/{written.json()['file']}")
    assert csv.status_code == 200
    assert csv.headers["content-disposition"] == f'attachment; filename="{name}"'
    drawn = pl.read_csv(io.BytesIO(csv.content))
    assert drawn.columns == ["index", "x", "y", "color", "facet"]
    assert drawn.height == selected["rows"]
    assert drawn["x"].is_sorted() and drawn["index"].n_unique() == drawn.height
    assert client.get(f"/api/plot-data/file/{written.json()['file']}").status_code == 404
    # The task's directory is gone once the file is sent.
    assert list((tmp_path / "run" / "table").iterdir()) == []

    written = client.post(
        "/api/plot-data/selection", json={**request, "format": "parquet", "columns": "all"}
    ).json()
    assert re.fullmatch(r"scatter_selected_\d{8}-\d{6}\.parquet", written["name"])
    every = pl.read_parquet(
        io.BytesIO(client.get(f"/api/plot-data/file/{written['file']}").content)
    )
    assert every.columns == ["index", *scatter_frame.columns]
    assert every["index"].to_list() == drawn["index"].to_list()
    assert every.drop("index").equals(scatter_frame[drawn["index"].to_list()])

    for bad in ({**request, "rows": "drawn"}, {**request, "format": "xlsx"}):
        assert client.post("/api/plot-data/selection", json=bad).status_code == 422


def test_plot_data_keeps_the_parts_it_reads_in_a_full_cache(
    serve: Callable[..., AbstractContextManager[TestClient]],
    scatter_path: Path,
    scatter_frame: pl.DataFrame,
) -> None:
    """With no room in the column cache, a save keeps the parts it reads: the plot's columns, and those of a filter the plot does not read."""
    settings = Settings(cache=CacheSettings(max_gb=0))
    with serve([scatter_path], settings=settings) as limited:
        meta = _plot(limited)["meta"]
        plain = _save(limited, meta["task"], rows="filtered")
        assert plain.status_code == 200, plain.text
        assert pl.read_parquet(io.BytesIO(plain.content)).height == scatter_frame.height
        label = {"column": "label", "contains": "r1"}
        narrowed = _save(limited, meta["task"], filters=[label])
        assert narrowed.status_code == 200, narrowed.text
        expected = _indices(
            scatter_frame,
            pl.col("label").str.contains("r1", literal=True),
            pl.col("x").is_finite(),
            pl.col("color").is_not_null(),
        )
        assert pl.read_parquet(io.BytesIO(narrowed.content))["index"].to_list() == expected


def _parts(cache: Path) -> set[Path]:
    """Return the column parts of every input in the cache."""
    return set(cache.glob("*/f*/c*.parquet"))


def test_only_a_conversion_cleans_the_full_column_cache(
    serve: Callable[..., AbstractContextManager[TestClient]],
    scatter_path: Path,
    tmp_path: Path,
) -> None:
    """With no room in the column cache, a part of another input stays through plots and views that convert nothing, and goes once a plot converts columns; the drawn columns stay."""
    cache = tmp_path / "cache"
    xy = {"x": ["x"], "y": ["y"]}
    with serve([scatter_path], settings=Settings(cache=CacheSettings(max_gb=0))) as limited:
        _plot(limited, encoding=xy)
        drawn = _parts(cache)
        stranger = cache / ("0" * 16) / f"f{'0' * 16}" / f"c{'0' * 16}.parquet"
        stranger.parent.mkdir(parents=True)
        stranger.write_bytes(b"0")
        zoom = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [[-1, 1]]}
        assert limited.post("/api/view", json=zoom).status_code == 200
        _plot(limited, encoding=xy)
        assert _parts(cache) == {*drawn, stranger}
        _plot(limited)
        left = _parts(cache)
    assert stranger not in left
    assert drawn < left


def test_plot_data_writes_the_rows_asked_of_an_overview_replaced_while_it_prepares(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, scatter_frame: pl.DataFrame
) -> None:
    """An overview replaced while the save looks up its columns changes nothing: the task carries the spec of the overview asked for, with the request's filters."""
    meta = _plot(client)["meta"]
    missing = Source.missing
    replaced: list[int] = []

    def replace_first(self: Source, columns: list[str]) -> dict[str, list[int]]:
        # The lookup of the file's columns, not that of the conversion,
        # which holds the lock the new overview takes too.
        if not replaced and not self._convert_lock.locked():
            # A new size draws a new overview, which replaces the one saved;
            # its own lookups pass through.
            replaced.append(None)
            response = client.post("/api/overview", json={"width": 500, "height": 350})
            assert response.status_code == 200, response.text
            replaced[0] = response.json()["meta"]["task"]
        return missing(self, columns)

    monkeypatch.setattr(Source, "missing", replace_first)
    response = _save(client, meta["task"], filters=[COLOR_A])
    assert replaced and replaced[0] != meta["task"]
    assert response.status_code == 200, response.text
    expected = _indices(scatter_frame, pl.col("color") == "a", pl.col("x").is_finite())
    assert pl.read_parquet(io.BytesIO(response.content))["index"].to_list() == expected


def _hold_exports(monkeypatch: pytest.MonkeyPatch) -> tuple[threading.Event, threading.Event]:
    """Hold each export of the plot's data just before its task goes to the pool, until released; return (reached, release)."""
    reached, release = threading.Event(), threading.Event()
    run = TaskBroker.run

    async def held(self: TaskBroker, task: object, pool: str = "plot") -> object:
        if isinstance(task, PlotDataTask):
            reached.set()
            await asyncio.to_thread(release.wait, 30)
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", held)
    return reached, release


@pytest.mark.parametrize("selected", [False, True], ids=["overview", "selection"])
def test_an_export_holds_the_table_and_is_cancelled_by_its_token(
    tmp_path: Path, client: TestClient, monkeypatch: pytest.MonkeyPatch, selected: bool
) -> None:
    """While the plot's data or the selected rows are written, the table's requests wait without a task; the page's token cancels the export, killing the table pool's task, no file stays, and the request waiting answers."""
    meta = _plot(client)["meta"]
    box = {"task": meta["task"], "panel": 0, "x_range": [-5, 5], "y_range": [-5, 5]}
    assert client.post("/api/selection", json=box).status_code == 200
    reached, release = _hold_exports(monkeypatch)
    cancels: list[str] = []
    cancel = TaskBroker.cancel

    async def counted(self: TaskBroker, pool: str = "plot") -> None:
        cancels.append(pool)
        await cancel(self, pool)

    monkeypatch.setattr(TaskBroker, "cancel", counted)
    body = {"format": "csv", "columns": "drawn", "export": "mine"}
    if selected:
        url = "/api/plot-data/selection"
    else:
        url, body = f"/api/plot-data/{meta['task']}", {**body, "rows": "drawn", "filters": []}
    answer: list[Response] = []
    thread = threading.Thread(target=lambda: answer.append(client.post(url, json=body)))
    thread.start()
    tables: list[Response] = []
    request = {"seq": 1, "rows": [0, 5], "columns": [0, 5]}
    waiting = threading.Thread(target=lambda: tables.append(client.post("/api/table/read", json=request)))
    try:
        assert reached.wait(30)
        waiting.start()
        waiting.join(1)
        assert waiting.is_alive()
        # Another token's cancel does nothing.
        assert client.post("/api/plot-data/cancel", json={"export": "other"}).status_code == 204
        assert cancels == []
        assert client.post("/api/plot-data/cancel", json={"export": "mine"}).status_code == 204
        assert cancels == ["table"]
    finally:
        release.set()
        thread.join(30)
        if waiting.ident is not None:
            waiting.join(30)
    assert answer[0].status_code == 409
    assert answer[0].json() == {"cancelled": True}
    assert list((tmp_path / "run" / "table").iterdir()) == []
    assert tables[0].status_code == 200, tables[0].text
    assert len(tables[0].json()["row_numbers"]) == 5
    assert client.post("/api/plot-data/cancel", json={}).status_code == 422


def test_selection_data_keeps_the_selection_it_was_asked_for(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A selection cleared while its rows are written leaves the file with the rows selected when asked."""
    meta = _plot(client)["meta"]
    box = {"task": meta["task"], "panel": 0, "x_range": [-1, 1], "y_range": [-1, 1]}
    selected = client.post("/api/selection", json=box).json()
    reached, release = _hold_exports(monkeypatch)
    body = {"format": "parquet", "columns": "drawn", "export": "t"}
    answer: list[Response] = []
    thread = threading.Thread(
        target=lambda: answer.append(client.post("/api/plot-data/selection", json=body))
    )
    thread.start()
    try:
        assert reached.wait(30)
        assert client.delete("/api/selection").status_code == 200
    finally:
        release.set()
        thread.join(30)
    assert answer[0].status_code == 200, answer[0].text
    file = client.get(f"/api/plot-data/file/{answer[0].json()['file']}")
    assert pl.read_parquet(io.BytesIO(file.content)).height == selected["rows"]


def test_an_export_cancelled_before_its_task_never_runs(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A cancel while the export looks up its columns stops it before the pool, which runs nothing; the next export writes its file and names it."""
    meta = _plot(client)["meta"]
    missing = Source.missing
    runs: list[object] = []
    run = TaskBroker.run

    async def counted(self: TaskBroker, task: object, pool: str = "plot") -> object:
        runs.append(task)
        return await run(self, task, pool)

    def cancel_first(self: Source, columns: list[str]) -> dict[str, list[int]]:
        if not runs:
            runs.append(None)
            response = client.post("/api/plot-data/cancel", json={"export": "t"})
            assert response.status_code == 204
        return missing(self, columns)

    monkeypatch.setattr(Source, "missing", cancel_first)
    monkeypatch.setattr(TaskBroker, "run", counted)
    body = {"format": "csv", "rows": "drawn", "columns": "drawn", "filters": [], "export": "t"}
    response = client.post(f"/api/plot-data/{meta['task']}", json=body)
    assert response.status_code == 409
    assert response.json() == {"cancelled": True}
    assert runs == [None]

    written = client.post(f"/api/plot-data/{meta['task']}", json=body)
    assert written.status_code == 200
    name = written.json()["name"]
    assert re.fullmatch(r"scatter_\d{8}-\d{6}\.csv", name)
    file = client.get(f"/api/plot-data/file/{written.json()['file']}")
    assert file.headers["content-disposition"] == f'attachment; filename="{name}"'


class _Saves:
    """The window's saves (`SaveActions`): `a` is saved, `gone` was moved, `locked` cannot be opened."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    def _act(self, action: str, file: str) -> None:
        self.calls.append((action, file))
        if file == "gone":
            raise FileNotFoundError(2, "No such file", file)
        if file == "locked":
            raise PermissionError(13, "Access is denied")
        if file != "a":
            raise KeyError(file)

    def open(self, file: str) -> None:
        self._act("open", file)

    def reveal(self, file: str) -> None:
        self._act("reveal", file)

    def cancel(self, file: str) -> None:
        self._act("cancel", file)


def test_the_windows_saves_open_show_and_cancel(
    serve: Callable[..., AbstractContextManager[TestClient]], scatter_path: Path
) -> None:
    """With the window's saves, the page opens, shows or cancels them by id: a file gone is 404 ``missing``, an id not saved 404 ``unknown``, an OS failure 500; a browser has no such routes."""
    saves = _Saves()
    for given in (saves, None):
        with serve(
            [scatter_path], desktop=given is not None, saves=given
        ) as window:
            if given is None:
                assert window.post("/api/saves/a/open").status_code == 404
                assert window.post("/api/saves/a/reveal").status_code == 404
                continue
            for action in ("open", "reveal", "cancel"):
                assert window.post(f"/api/saves/a/{action}").status_code == 204
            gone = window.post("/api/saves/gone/open")
            assert (gone.status_code, gone.json()) == (404, {"detail": "missing"})
            unknown = window.post("/api/saves/b/reveal")
            assert (unknown.status_code, unknown.json()) == (404, {"detail": "unknown"})
            locked = window.post("/api/saves/locked/open")
            assert (locked.status_code, locked.json()) == (500, {"detail": "Access is denied"})
    assert saves.calls[:3] == [("open", "a"), ("reveal", "a"), ("cancel", "a")]


def test_plot_data_needs_no_hover_files(
    serve: Callable[..., AbstractContextManager[TestClient]], scatter_path: Path
) -> None:
    """A result without hover files still saves its rows: they are read from the columns."""
    settings = Settings(hover=HoverSettings(max_temp_gb=1 / 2**30))
    with serve([scatter_path], settings=settings) as limited:
        meta = _plot(limited)["meta"]
        assert meta["hover"]["files"] is False
        response = _save(limited, meta["task"])
        assert response.status_code == 200
        assert pl.read_parquet(io.BytesIO(response.content)).height == meta["rows"]


def test_log_axes_plot_zoom_select_and_refuse(client: TestClient) -> None:
    """A log x draws its positive rows over exponents, warns of the others, and takes values at its boundary; a filter that leaves it no positive value draws no row over those of every row."""
    meta = _plot(client, axis_scales={"x": {"x": "log"}, "y": {"y": "linear"}})["meta"]
    assert meta["x_log"] == [True]
    assert meta["y_log"] == [False]
    assert meta["x_loggable"] == [True]
    # The dialog of the axis settings is of linear axes.
    assert meta["x_numeric"] == [False]
    assert meta["nonpositive"] == [["x", "x"]]
    (lo, hi), = meta["x_ranges"]
    assert -5 < lo < hi < 1
    # The view and the box are of values: 0.1 to 1 is -1 to 0.
    body = {**SIZE, "x_ranges": [[0.1, 1]], "y_ranges": [[-3, 3]]}
    zoomed = client.post("/api/view", json=body).json()["meta"]
    assert zoomed["x_ranges"] == [[pytest.approx(-1), pytest.approx(0)]]
    bad = {**SIZE, "x_ranges": [[0, 1]], "y_ranges": [[-3, 3]]}
    assert client.post("/api/view", json=bad).status_code == 400
    box = {"task": meta["task"], "panel": 0, "x_range": [1, 0.1], "y_range": [-5, 5]}
    selected = client.post("/api/selection", json=box).json()
    assert selected["selection"]["x_range"] == [pytest.approx(-1), pytest.approx(0)]
    assert selected["rows"] > 0
    # No positive value under the filter, but some among every row: no
    # row, over the positive values of every row.
    filters = [{"column": "x", "range": [-10, -1]}]
    response = client.post(
        "/api/plot",
        json={
            "encoding": ENCODING,
            **SIZE,
            **HIDE_NULLS,
            "filters": filters,
            "axis_scales": {"x": {"x": "log"}},
        },
    )
    assert response.status_code == 200
    empty = response.json()["meta"]
    assert empty["rows"] == 0
    assert empty["x_log"] == [True]
    assert empty["x_ranges"] == empty["x_auto"] == meta["x_ranges"]


def test_a_zoom_keeps_the_warning_of_its_filter_on_a_log_axis(client: TestClient) -> None:
    """A view of the overview's filter warns of the values not positive of the log y as the overview does; a view of a filter without such rows warns of none, and so does the next one."""
    meta = _plot(client, axis_scales={"y": {"y": "log"}})["meta"]
    assert meta["nonpositive"] == [["y", "y"]]
    body = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [[0.1, 1]]}
    zoomed = client.post("/api/view", json=body).json()["meta"]
    assert zoomed["nonpositive"] == [["y", "y"]]
    filters = [{"column": "y", "range": [0.5, 10]}]
    narrowed = client.post("/api/view", json={**body, "filters": filters}).json()["meta"]
    assert narrowed["nonpositive"] == []
    # The next view of that filter takes it from the view before.
    body = {**body, "y_ranges": [[0.5, 2]], "filters": filters}
    assert client.post("/api/view", json=body).json()["meta"]["nonpositive"] == []


@pytest.mark.parametrize(
    "scales",
    [
        "log",
        {"z": {}},
        {"x": ["x"]},
        {"x": {"x": "ln"}},
        {"x": {"y": "log"}},
        {"y": {"color": "log"}},
    ],
)
def test_plot_refuses_bad_axis_scales(client: TestClient, scales: object) -> None:
    """A wrong shape, scale or column of ``axis_scales`` is a 400."""
    response = client.post(
        "/api/plot",
        json={"encoding": ENCODING, **SIZE, **HIDE_NULLS, "axis_scales": scales},
    )
    assert response.status_code == 400, response.text


def test_a_failed_plot_keeps_the_drawn_results_and_selection(client: TestClient) -> None:
    """A refused plot, or one whose task fails, leaves the overview, the view and the selection drawn."""
    meta = _plot(client)["meta"]
    body = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [[-1, 1]]}
    view = client.post("/api/view", json=body).json()["meta"]
    box = {"task": view["task"], "panel": 0, "x_range": [-1, 1], "y_range": [-1, 1]}
    selected = client.post("/api/selection", json=box).json()

    # Too many levels: the worker refuses the label column (one per row) on color.
    many = {**ENCODING, "color": "label"}
    refused = client.post(
        "/api/plot",
        json={
            "encoding": many,
            **SIZE,
            **HIDE_NULLS,
            "keep_unfiltered_color_levels": True,
        },
    )
    assert refused.status_code >= 400
    assert "label has 2,003 levels; the limit of Color, Symbol, Group, and Wrap is 100" in (
        refused.json()["detail"]
    )
    # Refused before any task: a bad number of wrapped panels.
    bad = client.post(
        "/api/plot", json={"encoding": ENCODING, **SIZE, **HIDE_NULLS, "wrap_cols": 0}
    )
    assert bad.status_code == 400

    again = client.post("/api/view", json=body).json()["meta"]
    assert again["task"] == view["task"]
    assert again["task_seconds"] == 0.0
    overview = client.post("/api/overview", json=SIZE).json()["meta"]
    assert overview["task"] == meta["task"]
    assert client.get(f"/api/images/{meta['task']}").status_code == 200
    # The server still holds the selection: asked again by the task alone.
    held = client.post("/api/selection", json={"task": view["task"]}).json()
    assert held["rows"] == selected["rows"]
    assert client.get("/api/table/info").json()["total_rows"] == selected["rows"]


def test_a_superseded_plot_does_not_replace_the_results(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A plot that a newer plot request superseded answers 409 and leaves the results, though the newer one failed."""
    meta = _plot(client)["meta"]
    entered = threading.Event()
    release = threading.Event()
    run = TaskBroker.run

    async def held_run(self: TaskBroker, task: object, pool: str = "plot") -> object:
        """Hold the first plot task until the newer request has been answered."""
        if isinstance(task, PlotTask) and not entered.is_set():
            entered.set()
            await asyncio.to_thread(release.wait, 30)
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", held_run)
    answers: list[int] = []
    other = {**ENCODING, "col": None}

    def first() -> None:
        response = client.post("/api/plot", json={"encoding": other, **SIZE, **HIDE_NULLS})
        answers.append(response.status_code)

    thread = threading.Thread(target=first)
    thread.start()
    assert entered.wait(30)
    bad = client.post(
        "/api/plot", json={"encoding": ENCODING, **SIZE, **HIDE_NULLS, "wrap_cols": 0}
    )
    assert bad.status_code == 400
    release.set()
    thread.join(60)
    assert answers == [409]
    overview = client.post("/api/overview", json=SIZE).json()["meta"]
    assert overview["task"] == meta["task"]


def _labels(*names: str) -> list[dict]:
    """Return the filter keeping the rows of the labels `names`."""
    return [{"column": "label", "levels": list(names)}]


LABELED = {**ENCODING, "color": "label"}


def test_keep_unfiltered_color_levels_is_off_unless_asked_and_checked(
    client: TestClient,
) -> None:
    """By default the color levels are those of the filter; kept over every row, the label column's 2,003 are refused; a setting that is no boolean is refused."""
    body = {"encoding": LABELED, **SIZE, **HIDE_NULLS, "filters": _labels("r10", "r2")}
    plotted = client.post("/api/plot", json=body)
    assert plotted.status_code == 200, plotted.text
    assert plotted.json()["meta"]["series"] == ["r2", "r10"]
    kept = client.post("/api/plot", json={**body, "keep_unfiltered_color_levels": True})
    assert kept.status_code >= 400
    assert "label has 2,003 levels;" in kept.json()["detail"]
    for bad in ("yes", 1, None, [True]):
        response = client.post(
            "/api/plot", json={**body, "keep_unfiltered_color_levels": bad}
        )
        assert response.status_code == 422, bad


def test_a_kept_setting_goes_with_the_derived_results(client: TestClient) -> None:
    """Kept over every row, the overview and a view of another filter keep the three color levels."""
    body = {"encoding": ENCODING, **SIZE, **HIDE_NULLS, "keep_unfiltered_color_levels": True}
    plotted = client.post("/api/plot", json=body).json()["meta"]
    assert plotted["series"] == ["a", "b", "c"]
    only_a = [{"column": "color", "levels": ["a"]}]
    overview = client.post("/api/overview", json={**SIZE, "filters": only_a}).json()
    assert overview["meta"]["series"] == ["a", "b", "c"]
    zoom = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [[-1, 1]]}
    view = client.post("/api/view", json={**zoom, "filters": only_a}).json()
    assert view["meta"]["series"] == ["a", "b", "c"]
    # Off, the same filter keeps a alone.
    client.post("/api/plot", json={**body, "keep_unfiltered_color_levels": False})
    overview = client.post("/api/overview", json={**SIZE, "filters": only_a}).json()
    assert overview["meta"]["series"] == ["a"]


def test_keep_unfiltered_symbol_levels_goes_with_the_derived_results(
    client: TestClient,
) -> None:
    """``keep_unfiltered_symbol_levels`` gives the symbol the levels of every row, its views too; off or left out, those of the filter; a setting that is no boolean is refused."""
    symbol = {"x": ["x"], "y": ["y"], "symbol": "color"}
    only_a = [{"column": "color", "levels": ["a"]}]
    body = {"encoding": symbol, **SIZE, **HIDE_NULLS, "filters": only_a}
    plotted = client.post("/api/plot", json=body)
    assert plotted.status_code == 200, plotted.text
    assert plotted.json()["meta"]["symbol"]["levels"] == ["a"]
    kept = client.post("/api/plot", json={**body, "keep_unfiltered_symbol_levels": True})
    assert kept.json()["meta"]["symbol"]["levels"] == ["a", "b", "c"]
    zoom = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [[-1, 1]]}
    only_b = [{"column": "color", "levels": ["b"]}]
    view = client.post("/api/view", json={**zoom, "filters": only_b}).json()
    assert view["meta"]["symbol"]["levels"] == ["a", "b", "c"]
    overview = client.post("/api/overview", json={**SIZE, "filters": only_b}).json()
    assert overview["meta"]["symbol"]["levels"] == ["a", "b", "c"]
    client.post("/api/plot", json={**body, "keep_unfiltered_symbol_levels": False})
    view = client.post("/api/view", json={**zoom, "filters": only_b}).json()
    assert view["meta"]["symbol"]["levels"] == ["b"]
    for bad in ("yes", 1, None, [True]):
        response = client.post(
            "/api/plot", json={**body, "keep_unfiltered_symbol_levels": bad}
        )
        assert response.status_code == 422, bad


def test_another_filter_finds_the_color_levels_again(client: TestClient) -> None:
    """The overview and a view of another filter find its color levels; a zoom or pan of the same filter keeps them, and so does the overview of the filter a view was drawn with."""
    body = {"encoding": LABELED, **SIZE, **HIDE_NULLS, "filters": _labels("r1", "r2")}
    assert client.post("/api/plot", json=body).json()["meta"]["series"] == ["r1", "r2"]
    zoom = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [[-1, 1]]}
    view = client.post("/api/view", json={**zoom, "filters": _labels("r1", "r2")})
    assert view.json()["meta"]["series"] == ["r1", "r2"]
    overview = client.post("/api/overview", json={**SIZE, "filters": _labels("r5", "r3")})
    assert overview.json()["meta"]["series"] == ["r3", "r5"]
    # Zoomed, another filter: its view finds them.
    view = client.post("/api/view", json={**zoom, "filters": _labels("r7", "r40")})
    assert view.json()["meta"]["series"] == ["r7", "r40"]
    # The next view of that filter, and its overview, take them from it.
    panned = {**SIZE, "x_ranges": [[-2, 0]], "y_ranges": [[-2, 0]]}
    view = client.post("/api/view", json={**panned, "filters": _labels("r7", "r40")})
    assert view.json()["meta"]["series"] == ["r7", "r40"]
    overview = client.post("/api/overview", json={**SIZE, "filters": _labels("r7", "r40")})
    assert overview.json()["meta"]["series"] == ["r7", "r40"]


def test_a_view_of_the_same_filter_does_not_find_the_color_levels(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The spec of a zoom of the drawn filter carries its color levels; that of another filter asks the worker to find them."""
    body = {"encoding": LABELED, **SIZE, **HIDE_NULLS, "filters": _labels("r1", "r2")}
    client.post("/api/plot", json=body)
    specs = []
    run = TaskBroker.run

    async def kept_run(self: TaskBroker, task: object, pool: str = "plot") -> object:
        if isinstance(task, PlotTask):
            specs.append(task.spec)
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", kept_run)
    zoom = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [[-1, 1]]}
    client.post("/api/view", json={**zoom, "filters": _labels("r1", "r2")})
    client.post("/api/overview", json={**SIZE, "filters": _labels("r3")})
    assert ["color" in s.view.find_levels for s in specs] == [False, True]
    assert specs[0].view.levels["color"] == ["r1", "r2"]
    assert not specs[0].keep_unfiltered_color_levels


def test_too_many_levels_of_a_filter_keep_the_drawn_results(
    client: TestClient,
) -> None:
    """A filter whose color levels pass the limit answers 400 with its error; the overview, the view and the selection stay."""
    body = {"encoding": LABELED, **SIZE, **HIDE_NULLS, "filters": _labels("r1", "r2")}
    meta = client.post("/api/plot", json=body).json()["meta"]
    zoom = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [[-1, 1]], "filters": _labels("r1", "r2")}
    view = client.post("/api/view", json=zoom).json()["meta"]
    box = {"task": view["task"], "panel": 0, "x_range": [-1, 1], "y_range": [-1, 1]}
    selected = client.post("/api/selection", json=box).json()

    every = [{"column": "label", "contains": "r"}]
    message = (
        "Too many levels to draw, even after the filter (label on Color (limit 100))."
        " Narrow the levels with a filter, or use another column"
    )
    for path, request in (
        ("/api/overview", {**SIZE, "filters": every}),
        ("/api/view", {**zoom, "filters": every}),
    ):
        refused = client.post(path, json=request)
        assert refused.status_code == 400
        assert refused.json() == {"detail": message, "error": "filtered_levels"}

    again = client.post("/api/view", json=zoom).json()["meta"]
    assert again["task"] == view["task"]
    assert again["task_seconds"] == 0.0
    overview = client.post("/api/overview", json={**SIZE, "filters": _labels("r1", "r2")})
    assert overview.json()["meta"]["task"] == meta["task"]
    assert client.get(f"/api/images/{meta['task']}").status_code == 200
    held = client.post("/api/selection", json={"task": view["task"]}).json()
    assert held["rows"] == selected["rows"]
    assert client.get("/api/table/info").json()["total_rows"] == selected["rows"]


STATIC_JS = Path(__file__).parents[2] / "src" / "ddviz" / "static" / "js"


def _meta_keys_the_page_reads() -> set[str]:
    """Return the meta keys the scripts of the page read straight from ``meta``."""
    keys: set[str] = set()
    for script in STATIC_JS.glob("*.js"):
        text = script.read_text(encoding="utf-8")
        keys |= set(re.findall(r"\bmeta\.([a-z_]+)", text))
        for key in re.findall(r"meta\[`\$\{\w+\}_([a-z_]+)`\]", text):
            keys |= {f"x_{key}", f"y_{key}"}
    return keys


def test_the_page_reads_only_meta_keys_the_plot_returns(client: TestClient) -> None:
    """Every meta key the page reads is in the meta ``/api/plot`` returns.

    Only ``meta.key`` and ``meta[`${axis}_key`]`` (as both ``x_key`` and
    ``y_key``) are collected: a key read from the meta under another name,
    such as ``current.key``, is not.
    """
    allowed = set(_plot(client)["meta"])
    read = _meta_keys_the_page_reads()
    assert read
    assert read <= allowed, sorted(read - allowed)


def test_the_automatic_ranges_follow_the_filter(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A plot spans the rows of its filter; a view of another filter keeps its ranges and finds that filter's automatic ones once, which later views, sizes and the overview reuse."""
    every = _plot(client)["meta"]
    filters = [{"column": "x", "range": [-1, 0.5]}]
    first = _plot(client, filters=filters)["meta"]
    assert first["x_ranges"] == first["x_auto"]
    assert first["y_ranges"] == first["y_auto"]
    ((lo, hi),) = first["x_auto"]
    assert -1.03 <= lo < -0.9
    assert 0.4 < hi <= 0.53
    assert first["x_ranges"] != every["x_ranges"]
    specs = []
    run = TaskBroker.run

    async def kept_run(self: TaskBroker, task: object, pool: str = "plot") -> object:
        if isinstance(task, PlotTask):
            specs.append(task.spec)
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", kept_run)
    other = [{"column": "x", "range": [0, 2]}]
    body = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [None], "filters": other}
    view = client.post("/api/view", json=body).json()["meta"]
    assert view["x_ranges"] == [[-1, 1]]
    ((lo, hi),) = view["x_auto"]
    assert -0.04 <= lo < 0.1
    assert 1.5 < hi <= 2.04
    assert view["y_ranges"] == view["y_auto"]
    assert view["y_auto"] != first["y_auto"]
    # A zoom and a size of that filter know its automatic ranges.
    zoom = {**body, "x_ranges": [[-0.5, 0.5]]}
    assert client.post("/api/view", json=zoom).status_code == 200
    larger = {**zoom, "width": 500}
    assert client.post("/api/view", json=larger).status_code == 200
    # Reset axes: the overview of the filter spans its automatic ranges.
    reset = client.post("/api/overview", json={**SIZE, "filters": other}).json()
    assert reset["meta"]["x_ranges"] == view["x_auto"]
    assert reset["meta"]["y_ranges"] == view["y_auto"]
    assert [s.view.x_auto is None for s in specs] == [True, False, False, False]
    # The overview of the filter at its own size is the one drawn.
    again = client.post("/api/overview", json={**SIZE, "filters": other}).json()
    assert again["meta"]["task"] == reset["meta"]["task"]
    assert len(specs) == 4
    # Back to every row.
    whole = client.post("/api/overview", json={**SIZE, "filters": []}).json()
    assert whole["meta"]["x_ranges"] == every["x_ranges"]
    assert specs[-1].view.x_auto is None


def test_a_log_axis_without_positive_values_at_all_is_refused(
    tmp_path: Path, serve: Callable[..., AbstractContextManager[TestClient]]
) -> None:
    """A log axis whose column has no positive value is refused, filtered or not; one whose filter leaves none draws no row."""
    path = tmp_path / "signs.parquet"
    pl.DataFrame(
        {"x": [-2.0, -1.0, 1.0, 10.0], "y": [1.0, 2.0, 3.0, 4.0], "n": [-1.0] * 4}
    ).write_parquet(path)
    with serve([path]) as signs:

        def plot(scales: dict, filters: list) -> Response:
            return signs.post(
                "/api/plot",
                json={
                    "encoding": {"x": list(scales), "y": ["y"]},
                    **SIZE,
                    "filters": filters,
                    "axis_scales": {"x": scales},
                },
            )

        refused = plot({"n": "log"}, [])
        assert refused.status_code == 400
        assert "no positive values in X n" in refused.json()["detail"]
        filtered = plot({"n": "log"}, [{"column": "y", "range": [3, 4]}])
        assert filtered.status_code == 400
        left = plot({"x": "log"}, [{"column": "y", "range": [1, 2]}])
        assert left.status_code == 200
        meta = left.json()["meta"]
        assert meta["rows"] == 0
        assert meta["x_auto"][0] == plot({"x": "log"}, []).json()["meta"]["x_auto"][0]


def test_the_line_aggregation_reaches_the_worker_and_a_wrong_one_is_refused(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Raw, mean and median reach the spec of the plot and of its zooms, null is raw, and anything else answers 400 with its reason."""
    specs = []
    run = TaskBroker.run

    async def kept_run(self: TaskBroker, task: object, pool: str = "plot") -> object:
        if isinstance(task, PlotTask):
            specs.append(task.spec)
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", kept_run)
    encoding = {"x": ["label"], "y": ["y"], "elements": ["line"]}
    for asked, expected in ((None, "raw"), ("raw", "raw"), ("mean", "mean"), ("median", "median")):
        body = {"encoding": encoding, **SIZE, **HIDE_NULLS, "line_aggregation": asked}
        response = client.post("/api/plot", json=body)
        assert response.status_code == 200, response.text
        assert specs[-1].line_aggregation == expected
        assert specs[-1].line_pairs() == {("label", "y")}
        assert response.json()["meta"]["line_aggregation"] == expected
    zoom = {**SIZE, "x_ranges": [[-0.5, 1.5]], "y_ranges": [None]}
    assert client.post("/api/view", json=zoom).status_code == 200
    assert specs[-1].line_aggregation == "median"
    for bad in ("sum", 1, ["mean"]):
        body = {"encoding": encoding, **SIZE, **HIDE_NULLS, "line_aggregation": bad}
        response = client.post("/api/plot", json=body)
        assert response.status_code == 400
        assert "line_aggregation is one of" in response.json()["detail"]
    points = {"encoding": {"x": ["x"], "y": ["y"]}, **SIZE, **HIDE_NULLS}
    assert client.post("/api/plot", json=points).json()["meta"]["line_aggregation"] is None


GRADIENT = {"x": ["x"], "y": ["y"], "color": "y"}


def test_the_color_scale_follows_the_filter_unless_kept(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A numeric color spans the rows of the filter; a view or an overview given the scale drawn (``color_scale``) draws it, finding none, and tells it is kept."""
    every = _plot(client, encoding=GRADIENT)["meta"]["color"]
    assert every["scale"] == {"range": every["range"]}
    assert not every["kept"]
    filters = [{"column": "y", "range": [-1, 0.5]}]
    first = _plot(client, encoding=GRADIENT, filters=filters)["meta"]["color"]
    lo, hi = first["range"]
    assert -1 <= lo < -0.9
    assert 0.4 < hi <= 0.5
    specs = []
    run = TaskBroker.run

    async def kept_run(self: TaskBroker, task: object, pool: str = "plot") -> object:
        if isinstance(task, PlotTask):
            specs.append(task.spec)
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", kept_run)
    other = [{"column": "y", "range": [0, 2]}]
    body = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [None], "filters": other}
    kept = {**body, "color_scale": first["scale"]}
    view = client.post("/api/view", json=kept).json()["meta"]["color"]
    assert view["range"] == first["range"]
    assert view["kept"]
    assert not specs[-1].view.find_color_scale
    # The overview of that filter, its own scale: found once, then reused.
    whole = client.post("/api/overview", json={**SIZE, "filters": other}).json()
    color = whole["meta"]["color"]
    assert not color["kept"]
    lo, hi = color["range"]
    assert 0 <= lo < 0.1
    assert 1.5 < hi <= 2
    assert specs[-1].view.find_color_scale
    zoom = client.post("/api/view", json=body).json()["meta"]["color"]
    assert zoom["range"] == color["range"]
    assert not specs[-1].view.find_color_scale
    # A view of a new filter while zoomed finds its scale, which the
    # overview of that filter takes.
    third = [{"column": "y", "range": [-2, 0]}]
    zoomed = {**body, "filters": third}
    found = client.post("/api/view", json=zoomed).json()["meta"]["color"]
    assert specs[-1].view.find_color_scale
    back = client.post("/api/overview", json={**SIZE, "filters": third}).json()
    assert not specs[-1].view.find_color_scale
    assert back["meta"]["color"]["range"] == found["range"]


def test_the_scale_of_intervals_is_their_cuts(client: TestClient) -> None:
    """Intervals tell their cuts, which a categorical color has none of."""
    binned = _plot(client, encoding=BINNED, color_bins={"n": 3, "by": "values"})
    color = binned["meta"]["color"]
    assert set(color["scale"]) == {"breaks", "values"}
    assert len(color["scale"]["breaks"]) == 4
    assert _plot(client)["meta"]["color"]["scale"] is None


def test_a_wrong_color_scale_is_refused_before_any_task(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A ``color_scale`` of another form or kind than the plot's color is a 400 naming it, for a plot, a view and an overview; no task runs, a plot's columns not yet converted included."""
    tasks: list[object] = []
    run = TaskBroker.run

    async def counted(self: TaskBroker, task: object, pool: str = "plot") -> object:
        tasks.append(task)
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", counted)
    # The schema only: no column of the plot is converted yet.
    assert client.get("/api/schema").status_code == 200
    tasks.clear()
    wrong = {"breaks": [0, 1], "values": False}
    first = {"encoding": GRADIENT, **SIZE, **HIDE_NULLS, "color_scale": wrong}
    response = client.post("/api/plot", json=first)
    assert response.status_code == 400
    assert "color_scale" in response.json()["detail"]
    assert tasks == []
    _plot(client, encoding=GRADIENT)
    tasks.clear()
    view = {**SIZE, "x_ranges": [None], "y_ranges": [None]}
    for path, body in (
        ("/api/view", {**view, "color_scale": wrong}),
        ("/api/overview", {**SIZE, "color_scale": {"range": [1, 0]}}),
        ("/api/overview", {**SIZE, "color_scale": [0, 1]}),
        ("/api/plot", first),
    ):
        response = client.post(path, json=body)
        assert response.status_code == 400, path
        assert "color_scale" in response.json()["detail"]
    assert tasks == []


FACETED = {"x": ["x"], "y": ["y"], "col": "y", "symbol": "x"}


def test_the_cuts_follow_the_filter_unless_kept(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A numeric col and symbol are cut from the rows of the filter; a view or an overview given the cuts drawn (``cuts``) draws them, finding none, and tells they are kept."""
    every = _plot(client, encoding=FACETED)["meta"]
    assert set(every["cuts"]) == {"col", "symbol"}
    assert every["cut_columns"] == {"col": "y", "symbol": "x"}
    assert not every["cuts_kept"]
    filters = [{"column": "y", "range": [-1, 0.5]}]
    first = _plot(client, encoding=FACETED, filters=filters)["meta"]
    breaks = first["cuts"]["col"]["breaks"]
    assert len(breaks) == 6
    assert -1 <= breaks[0] < -0.9
    assert 0.4 < breaks[-1] <= 0.5
    assert first["cuts"]["symbol"] != every["cuts"]["symbol"]
    assert len({tuple(p["facet"]) for p in first["panels"]}) == 5
    specs = []
    run = TaskBroker.run

    async def kept_run(self: TaskBroker, task: object, pool: str = "plot") -> object:
        if isinstance(task, PlotTask):
            specs.append(task.spec)
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", kept_run)
    other = [{"column": "y", "range": [0, 2]}]
    body = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [None], "filters": other}
    view = client.post("/api/view", json={**body, "cuts": first["cuts"]}).json()["meta"]
    assert view["cuts"] == first["cuts"]
    assert view["cuts_kept"]
    assert specs[-1].view.find_cuts == []
    # Kept, the intervals the filter leaves without rows have no panel.
    labels = {tuple(p["facet"]) for p in view["panels"]}
    assert labels < {tuple(p["facet"]) for p in first["panels"]}
    # The overview of that filter, its own cuts: found once, then reused.
    whole = client.post("/api/overview", json={**SIZE, "filters": other}).json()["meta"]
    assert not whole["cuts_kept"]
    assert 0 <= whole["cuts"]["col"]["breaks"][0] < 0.1
    assert sorted(specs[-1].view.find_cuts) == ["col", "symbol"]
    zoom = client.post("/api/view", json=body).json()["meta"]
    assert zoom["cuts"] == whole["cuts"]
    assert specs[-1].view.find_cuts == []
    # A plot keeping the cuts of a role whose column stays draws them.
    kept = _plot(
        client, encoding=FACETED, filters=other, cuts={"col": first["cuts"]["col"]}
    )["meta"]
    assert kept["cuts"]["col"] == first["cuts"]["col"]
    assert kept["cuts"]["symbol"] == whole["cuts"]["symbol"]
    assert kept["cuts_kept"]


def test_wrong_cuts_are_refused_before_any_task(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``cuts`` of a role not cut into intervals, or of another form, are a 400 naming them, for a plot, a view and an overview; no task runs."""
    tasks: list[object] = []
    run = TaskBroker.run

    async def counted(self: TaskBroker, task: object, pool: str = "plot") -> object:
        tasks.append(task)
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", counted)
    assert client.get("/api/schema").status_code == 200
    tasks.clear()
    cut = {"breaks": [0, 1], "values": False}
    first = {"encoding": FACETED, **SIZE, **HIDE_NULLS, "cuts": {"row": cut}}
    response = client.post("/api/plot", json=first)
    assert response.status_code == 400
    assert "cuts" in response.json()["detail"]
    assert tasks == []
    _plot(client, encoding=FACETED)
    tasks.clear()
    view = {**SIZE, "x_ranges": [None], "y_ranges": [None]}
    for path, body in (
        ("/api/view", {**view, "cuts": {"row": cut}}),
        ("/api/view", {**view, "cuts": {"col": {"breaks": [1, 0], "values": False}}}),
        ("/api/overview", {**SIZE, "cuts": {"col": {"breaks": [0, 1]}}}),
        ("/api/overview", {**SIZE, "cuts": [cut]}),
        ("/api/plot", first),
    ):
        response = client.post(path, json=body)
        assert response.status_code == 400, path
        assert "cuts" in response.json()["detail"]
    assert tasks == []


@pytest.mark.parametrize(
    ("role", "setting"), [("row", "row"), ("col", "col"), ("wrap", "wrap")]
)
def test_show_null_rows_of_a_facet_adds_a_null_panel_unless_off(
    client: TestClient, role: str, setting: str
) -> None:
    """A facet column with a null draws a last "(null)" panel by default and when asked, none when off; a non-boolean or unknown key is refused."""
    encoding = {"x": ["x"], "y": ["y"], role: "color"}
    side = 0 if role == "row" else 1

    def facets(show: dict | None) -> tuple[list, list]:
        extra = {} if show is None else {"show_null_rows": show}
        response = client.post(
            "/api/plot", json={"encoding": encoding, **SIZE, **extra}
        )
        assert response.status_code == 200, response.text
        meta = response.json()["meta"]
        panels = [p["facet"][side] for p in meta["panels"]]
        # A wrapped grid has its labels in the figure, over each panel.
        figure = response.json()["figure"]["layout"].get("annotations", [])
        return panels, [a["text"] for a in [*meta["facet_labels"], *figure]]

    for show in (None, {}, {setting: True}):
        panels, labels = facets(show)
        assert panels == ["a", "b", "c", MISSING]
        assert labels[-1].endswith("(null)")
    panels, labels = facets({setting: False})
    assert panels == ["a", "b", "c"]
    assert not any("(null)" in t for t in labels)
    for bad in ("yes", 1, None):
        response = client.post(
            "/api/plot",
            json={"encoding": encoding, **SIZE, "show_null_rows": {setting: bad}},
        )
        assert response.status_code == 422, bad
    response = client.post(
        "/api/plot",
        json={"encoding": encoding, **SIZE, "show_null_rows": {"group": True}},
    )
    assert response.status_code == 422
    if role == "wrap":
        # The col setting does not reach the wrap.
        assert facets({"col": False})[0] == ["a", "b", "c", MISSING]


CATEGORICAL_X = {"x": ["color"], "y": ["y"], "symbol": "facet"}


def _colors(*names: str) -> list[dict]:
    """Return the filter keeping the rows of the colors `names`."""
    return [{"column": "color", "levels": list(names)}]


def test_the_axis_levels_follow_the_filter(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A categorical x has the levels of the rows of the filter; a view of another filter finds them, and one of the same filter reuses them."""
    every = _plot(client, encoding=CATEGORICAL_X)["meta"]
    assert every["axis_levels"] == {"color": ["a", "b", "c"]}
    first = _plot(client, encoding=CATEGORICAL_X, filters=_colors("b", "c"))["meta"]
    assert first["axis_levels"] == {"color": ["b", "c"]}
    assert first["x_auto"] == [[-0.5, 1.5]]
    specs = []
    run = TaskBroker.run

    async def kept_run(self: TaskBroker, task: object, pool: str = "plot") -> object:
        if isinstance(task, PlotTask):
            specs.append(task.spec)
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", kept_run)
    body = {**SIZE, "x_ranges": [None], "y_ranges": [[-1, 1]], "filters": _colors("a")}
    view = client.post("/api/view", json=body).json()["meta"]
    assert view["axis_levels"] == {"color": ["a"]}
    assert view["x_ranges"] == [[-0.5, 0.5]]
    assert specs[-1].view.find_axis_levels == ["color"]
    # The overview of that filter takes the levels the view found.
    whole = client.post("/api/overview", json={**SIZE, "filters": _colors("a")}).json()
    assert whole["meta"]["axis_levels"] == {"color": ["a"]}
    assert specs[-1].view.find_axis_levels == []
    zoom = client.post("/api/view", json=body).json()["meta"]
    assert zoom["axis_levels"] == {"color": ["a"]}
    assert specs[-1].view.find_axis_levels == []


def test_a_range_of_other_levels_takes_the_automatic_range(
    client: TestClient,
) -> None:
    """A view's categorical range given among levels (``range_levels``) other than those its filter draws spans the bands drawn; the same levels, or none given, keep the range."""
    _plot(client, encoding=CATEGORICAL_X)
    every = {"color": ["a", "b", "c"]}
    zoom = {**SIZE, "x_ranges": [[0.5, 2.5]], "y_ranges": [[-1, 1]]}
    view = client.post(
        "/api/view",
        json={**zoom, "filters": _colors("a", "c"), "range_levels": every},
    ).json()["meta"]
    assert view["axis_levels"] == {"color": ["a", "c"]}
    assert view["x_ranges"] == [[-0.5, 1.5]]
    assert view["y_ranges"] == [[-1, 1]]
    # A filter that keeps every color keeps the range.
    wide = [{"column": "x", "range": [-100, 100]}]
    view = client.post(
        "/api/view", json={**zoom, "filters": wide, "range_levels": every}
    ).json()["meta"]
    assert view["axis_levels"] == every
    assert view["x_ranges"] == [[0.5, 2.5]]
    # Without range levels the range is that given.
    view = client.post(
        "/api/view", json={**zoom, "filters": _colors("a", "c"), "range_levels": None}
    ).json()["meta"]
    assert view["x_ranges"] == [[0.5, 2.5]]


def test_wrong_range_levels_are_refused_before_any_task(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``range_levels`` of a column that is no categorical axis, or levels not a list of strings, are a 400 naming them; no task runs, the conversion of a filter's column included."""
    _plot(client, encoding=CATEGORICAL_X)
    tasks: list[object] = []
    run = TaskBroker.run

    async def counted(self: TaskBroker, task: object, pool: str = "plot") -> object:
        tasks.append(task)
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", counted)
    zoom = {**SIZE, "x_ranges": [[0.5, 2.5]], "y_ranges": [[-1, 1]]}
    unconverted = [{"column": "label", "levels": ["r1"]}]
    for wrong in ({"y": ["a"]}, {"color": "a"}, {"color": [1]}, ["a"]):
        response = client.post(
            "/api/view",
            json={**zoom, "filters": unconverted, "range_levels": wrong},
        )
        assert response.status_code == 400, wrong
        assert "range_levels" in response.json()["detail"]
    assert tasks == []


def test_a_kept_axis_has_the_levels_of_every_row(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``keep_unfiltered_axis_levels`` keeps the levels of every row of a categorical x, in the meta too; the views and the overview of another filter take them over without finding them again."""
    keep = {"keep_unfiltered_axis_levels": ["color"]}
    off = _plot(client, encoding=CATEGORICAL_X, filters=_colors("b", "c"))["meta"]
    assert off["axis_levels"] == {"color": ["b", "c"]}
    assert off["keep_unfiltered_axis_levels"] == []
    on = _plot(client, encoding=CATEGORICAL_X, filters=_colors("b", "c"), **keep)
    assert on["meta"]["axis_levels"] == {"color": ["a", "b", "c"]}
    assert on["meta"]["keep_unfiltered_axis_levels"] == ["color"]
    assert on["meta"]["x_auto"] == [[-0.5, 2.5]]
    specs = []
    run = TaskBroker.run

    async def kept_run(self: TaskBroker, task: object, pool: str = "plot") -> object:
        if isinstance(task, PlotTask):
            specs.append(task.spec)
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", kept_run)
    every = {"color": ["a", "b", "c"]}
    zoom = {**SIZE, "x_ranges": [[0.5, 2.5]], "y_ranges": [[-1, 1]]}
    view = client.post(
        "/api/view",
        json={**zoom, "filters": _colors("a"), "range_levels": every},
    ).json()["meta"]
    assert view["axis_levels"] == every
    assert view["keep_unfiltered_axis_levels"] == ["color"]
    # The levels are the same: the range stays.
    assert view["x_ranges"] == [[0.5, 2.5]]
    assert specs[-1].view.find_axis_levels == []
    whole = client.post("/api/overview", json={**SIZE, "filters": _colors("b")})
    assert whole.json()["meta"]["axis_levels"] == every
    assert whole.json()["meta"]["keep_unfiltered_axis_levels"] == ["color"]
    assert specs[-1].view.find_axis_levels == []


def test_wrong_kept_axes_are_refused_before_any_task(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``keep_unfiltered_axis_levels`` naming a column that is not a categorical axis column, or not a list of strings, is a 400 naming it; no task runs, the conversion of the graph's columns included."""
    # The schema is read once, before the check.
    client.get("/api/schema")
    tasks: list[object] = []
    run = TaskBroker.run

    async def counted(self: TaskBroker, task: object, pool: str = "plot") -> object:
        tasks.append(task)
        return await run(self, task, pool)

    monkeypatch.setattr(TaskBroker, "run", counted)
    for wrong in (["y"], ["facet"], ["unknown"], "color", {"color": True}, [1], None):
        response = client.post(
            "/api/plot",
            json={
                "encoding": CATEGORICAL_X,
                **SIZE,
                "keep_unfiltered_axis_levels": wrong,
            },
        )
        assert response.status_code == 400, wrong
        assert "keep_unfiltered_axis_levels" in response.json()["detail"]
    assert tasks == []


def test_the_symbol_levels_follow_the_filter(client: TestClient) -> None:
    """A categorical symbol has the levels of the rows of the filter."""
    filters = [{"column": "facet", "levels": ["q"]}]
    meta = _plot(client, encoding=CATEGORICAL_X, filters=filters)["meta"]
    assert meta["symbol"]["levels"] == ["q"]
    assert _plot(client, encoding=CATEGORICAL_X)["meta"]["symbol"]["levels"] == [
        "p",
        "q",
    ]


def test_a_graph_of_x_alone_draws_its_histograms(client: TestClient) -> None:
    """X alone draws only the histograms of its column, whatever the elements, along the counts' axis the figure sets; a view keeps the bars."""
    encoding = {"x": ["x"], "color": "color", "elements": ["points"]}
    response = client.post(
        "/api/plot", json={"encoding": encoding, **SIZE, **HIDE_NULLS}
    )
    assert response.status_code == 200, response.text
    body = response.json()
    meta = body["meta"]
    assert meta["hist_only"] is True
    assert meta["one_band"] is False
    assert meta["undrawn"] == []
    assert (meta["y_numeric"], meta["y_loggable"]) == ([False], [False])
    hist = meta["panels"][0]["hist"]
    assert hist["axis"] == "x"
    counts = [c for _, c in hist["counts"]]
    assert meta["rows"] == sum(map(sum, counts))
    top = max(map(max, counts))
    ratio = max(max(c) / sum(c) * 100 for c in counts)
    # One panel: every color level's rows are the panel's (Issue #476).
    ratio_panel = top / sum(map(sum, counts)) * 100
    assert meta["hist_max"] == pytest.approx(
        {"count": top, "ratio": ratio, "ratio_panel": ratio_panel}
    )
    assert meta["hist_kind"] == "hist"
    yaxis = body["figure"]["layout"]["yaxis"]
    assert yaxis["range"] == pytest.approx([0, top * 1.05])
    assert yaxis["fixedrange"] is True

    view = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [meta["y_ranges"][0]]}
    zoomed = client.post("/api/view", json=view)
    assert zoomed.status_code == 200, zoomed.text
    assert zoomed.json()["meta"]["panels"][0]["hist"] == hist

    data = _save(client, meta["task"])
    table = pl.read_parquet(io.BytesIO(data.content))
    assert table.columns == ["index", "x", "color"]
    assert table.height == meta["rows"]

    plain = client.post("/api/plot", json={"encoding": ENCODING, **SIZE}).json()["meta"]
    assert (plain["hist_only"], plain["hist_max"]) == (False, None)


def test_a_box_on_the_histograms_of_x_alone_selects_by_x(client: TestClient) -> None:
    """A box on a figure of X alone selects the rows of its panel whose x is in its x range, whatever its y range; the layer holds their bars per panel with the result's totals, and the table pages them."""
    encoding = {"x": ["x"], "color": "color", "col": "facet", "elements": ["hist"]}
    body = client.post("/api/plot", json={"encoding": encoding, **SIZE, **HIDE_NULLS})
    assert body.status_code == 200, body.text
    meta = body.json()["meta"]
    box = {"task": meta["task"], "panel": 1, "x_range": [5, -5], "y_range": [7, 8]}
    selected = client.post("/api/selection", json=box)
    assert selected.status_code == 200, selected.text
    layer = selected.json()
    assert 0 < layer["rows"] < meta["rows"]
    first, second = layer["hists"]
    assert first is None
    drawn = meta["panels"][1]["hist"]
    assert (second["axis"], second["edges"]) == ("x", drawn["edges"])
    assert second["totals"] == [[level, sum(c)] for level, c in drawn["counts"]]
    assert sum(sum(c) for _, c in second["counts"]) == layer["rows"]
    for level, counts in second["counts"]:
        whole = dict(drawn["counts"])[level]
        assert all(n <= m for n, m in zip(counts, whole, strict=True))
    assert client.get(f"/api/images/{layer['task']}").status_code == 200
    assert client.get("/api/table/info").json()["total_rows"] == layer["rows"]

    plain = client.post("/api/plot", json={"encoding": ENCODING, **SIZE}).json()["meta"]
    box = {"task": plain["task"], "panel": 0, "x_range": [5, -5], "y_range": [-5, 5]}
    assert client.post("/api/selection", json=box).json()["hists"] is None
