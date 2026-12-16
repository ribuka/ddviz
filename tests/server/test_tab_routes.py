"""Tests of the routes of the graph tabs' results: each request names its tab (`ddviz.server.tabheader`), whose results it reads and replaces (Issue #765)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import AbstractContextManager
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from ddviz.server.settings import HoverSettings, Settings
from ddviz.server.tabheader import TAB_HEADER

ENCODING = {"x": ["x"], "y": ["y"], "color": "color", "col": "facet"}
SIZE = {"width": 400, "height": 300}
HIDE_NULLS = {"show_null_rows": {"color": False, "symbol": False}}
BOX = {"panel": 0, "x_range": [-5, 5], "y_range": [-5, 5]}


@pytest.fixture
def client(serve: Callable[..., AbstractContextManager[TestClient]], scatter_path: Path) -> Iterator[TestClient]:
    """Serve `scatter_path` with the token in a cookie."""
    with serve([scatter_path]) as started:
        yield started


def _plot(client: TestClient, tab: str) -> dict:
    """Draw `ENCODING` in the tab `tab` and return the meta of its figure."""
    response = client.post("/api/plot", headers={TAB_HEADER: tab}, json={"encoding": ENCODING, **SIZE, **HIDE_NULLS})
    assert response.status_code == 200, response.text
    return response.json()["meta"]


def _images(client: TestClient, tab: str, task: int) -> int:
    """Return the status of the images of the result `task` of the tab `tab`."""
    return client.get(f"/api/images/{task}", headers={TAB_HEADER: tab}).status_code


def test_a_plot_of_another_tab_leaves_a_tab_its_results(client: TestClient) -> None:
    """Tab 1's result stays when tab 2 plots: its images still come; another tab does not see it."""
    one = _plot(client, "1")
    two = _plot(client, "2")
    assert _images(client, "1", one["task"]) == 200
    assert _images(client, "2", two["task"]) == 200
    assert _images(client, "2", one["task"]) == 404


def test_a_tab_shown_again_zooms_to_the_view_it_kept_without_a_task(client: TestClient) -> None:
    """The view of tab 1 asked again after tab 2 plotted answers its kept result: the same task, no new one."""
    _plot(client, "1")
    body = {**SIZE, "x_ranges": [[-1, 1]], "y_ranges": [[-1, 1]]}
    view = client.post("/api/view", headers={TAB_HEADER: "1"}, json=body).json()["meta"]
    _plot(client, "2")
    again = client.post("/api/view", headers={TAB_HEADER: "1"}, json=body).json()["meta"]
    assert again["task"] == view["task"]
    assert again["task_seconds"] == 0


def test_the_same_selection_of_a_tab_is_answered_from_its_layer(client: TestClient) -> None:
    """Tab 1's box asked again after tab 2 selected answers its kept layer (its task); another box makes a new layer."""
    one = _plot(client, "1")
    selected = client.post("/api/selection", headers={TAB_HEADER: "1"}, json={"task": one["task"], **BOX}).json()
    two = _plot(client, "2")
    assert client.post("/api/selection", headers={TAB_HEADER: "2"}, json={"task": two["task"], **BOX}).status_code == 200
    again = client.post("/api/selection", headers={TAB_HEADER: "1"}, json={"task": one["task"], **BOX}).json()
    assert again == {**selected, "task_seconds": again["task_seconds"]}
    other = {**BOX, "x_range": [-1, 1]}
    changed = client.post("/api/selection", headers={TAB_HEADER: "1"}, json={"task": one["task"], **other}).json()
    assert changed["task"] != selected["task"]
    assert changed["rows"] < selected["rows"]


def test_each_tab_reads_its_own_selection_in_the_table(client: TestClient) -> None:
    """The table of the selected rows of each tab counts its own selection."""
    one = _plot(client, "1")
    wide = client.post("/api/selection", headers={TAB_HEADER: "1"}, json={"task": one["task"], **BOX}).json()
    two = _plot(client, "2")
    narrow = {**BOX, "x_range": [-1, 1]}
    small = client.post("/api/selection", headers={TAB_HEADER: "2"}, json={"task": two["task"], **narrow}).json()
    assert client.get("/api/table/info", headers={TAB_HEADER: "1"}).json()["total_rows"] == wide["rows"]
    assert client.get("/api/table/info", headers={TAB_HEADER: "2"}).json()["total_rows"] == small["rows"]


def test_each_tab_keeps_its_table_of_every_row(client: TestClient) -> None:
    """A registration of tab 2 leaves tab 1's: tab 1's number still reads, tab 2's is stale in tab 1."""
    one = client.post("/api/table/all", headers={TAB_HEADER: "1"}, json={"filters": []}).json()["generation"]
    two = client.post("/api/table/all", headers={TAB_HEADER: "2"}, json={"filters": []}).json()["generation"]
    # The large table names its tab in the URL.
    info = client.get("/api/table/info", params={"tab": "1", "mode": "all", "generation": one})
    assert info.status_code == 200
    stale = client.get("/api/table/info", params={"tab": "1", "mode": "all", "generation": two})
    assert stale.json() == {"detail": "stale"}


def test_a_closed_tab_drops_its_results(client: TestClient, tmp_path: Path) -> None:
    """Closing tab 1 removes its result's directory; tab 2's stays."""
    one = _plot(client, "1")
    two = _plot(client, "2")
    assert client.delete("/api/tabs/1").json() == {}
    tasks = tmp_path / "run" / "tasks"
    assert not (tasks / str(one["task"])).exists()
    assert (tasks / str(two["task"])).exists()
    assert _images(client, "1", one["task"]) == 404


def test_over_the_hover_limit_the_tab_seen_longest_ago_is_dropped(
    client: TestClient, serve: Callable[..., AbstractContextManager[TestClient]], scatter_path: Path, tmp_path: Path
) -> None:
    """Under a limit of 2.5 results' hover files, the third tab's plot drops the results of the tab seen longest ago, not those of the tab shown nor of the tab seen since."""
    size = _plot(client, "0")["hover"]["bytes"]
    settings = Settings(hover=HoverSettings(max_temp_gb=size * 2.5 / 2**30))
    with serve([scatter_path], settings=settings) as limited:
        one = _plot(limited, "1")
        two = _plot(limited, "2")
        # Tab 1 is shown again: tab 2 is now the one seen longest ago.
        assert _images(limited, "1", one["task"]) == 200
        three = _plot(limited, "3")
        tasks = tmp_path / "run2" / "tasks"
        assert not (tasks / str(two["task"])).exists()
        assert (tasks / str(one["task"])).exists()
        assert (tasks / str(three["task"])).exists()
        assert _images(limited, "2", two["task"]) == 404
        assert _images(limited, "3", three["task"]) == 200


def test_a_tab_shown_again_after_its_data_changed_has_no_result(client: TestClient) -> None:
    """A column tab 1 drew, transformed while tab 2 is shown, drops tab 1's result once tab 1 asks again."""
    one = _plot(client, "1")
    _plot(client, "2")
    response = client.post("/api/transforms", headers={TAB_HEADER: "2"}, json={"column": "x", "expr": 'pl.col("x") * 2'})
    assert response.status_code == 200, response.text
    assert _images(client, "1", one["task"]) == 404


def test_a_new_flag_leaves_a_tab_its_result(client: TestClient) -> None:
    """A flag made while tab 2 is shown changes no column tab 1 drew: tab 1's result stays."""
    one = _plot(client, "1")
    _plot(client, "2")
    response = client.post("/api/flags", json={"column": "x", "op": "ge", "value": 0})
    assert response.status_code == 200, response.text
    assert _images(client, "1", one["task"]) == 200


def test_a_tab_shown_without_a_figure_lets_another_tab_drop_its_changed_result(client: TestClient) -> None:
    """Tab 2, shown without plotting (`POST /api/tabs/2/show`), transforms a column tab 1 drew: tab 1's result goes once tab 1 asks again."""
    one = _plot(client, "1")
    assert client.post("/api/tabs/2/show").json() == {}
    response = client.post("/api/transforms", headers={TAB_HEADER: "2"}, json={"column": "x", "expr": 'pl.col("x") * 2'})
    assert response.status_code == 200, response.text
    assert _images(client, "1", one["task"]) == 404
