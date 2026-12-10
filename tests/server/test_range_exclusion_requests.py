"""Rows flagged out of the automatic ranges: the spec and the meta of a plot, and the ranges a view or an overview reuses (Issue #493)."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import AbstractContextManager
from pathlib import Path

import polars as pl
import pytest
from fastapi.testclient import TestClient

from ddviz.compute.foundranges import padded
from tests.server.test_source_columns import SIZE, plot_body, write_parquet_file

XY = {"x": ["x"], "y": ["y"]}
EXCLUDE = {"label": "excluded", "base": "included", "name": "range_excluded"}
INCLUDE = {"label": "included", "base": None, "name": "range_excluded"}
# y is x for x 0 to 10, and 1000 at x 11.
OUTLIER = 1000.0


@pytest.fixture
def data(tmp_path: Path) -> Path:
    """Return a file of 12 rows: x 0 to 11, y equal to x but 1000 at x 11."""
    frame = pl.DataFrame({"x": [float(i) for i in range(12)], "y": [*[float(i) for i in range(11)], OUTLIER]})
    return write_parquet_file(tmp_path / "data" / "outlier.parquet", frame)


def _paint(client: TestClient, task: int, x_range: list[float], y_range: list[float], body: dict) -> None:
    """Select a box on the first panel of the drawn result `task`, then paint its rows on the flag of `body`."""
    selected = client.post("/api/selection", json={"task": task, "panel": 0, "x_range": x_range, "y_range": y_range})
    assert selected.status_code == 200, selected.text
    painted = client.post("/api/flags/selection", json=body)
    assert painted.status_code == 200, painted.text


def _again(client: TestClient, path: str, **body: object) -> dict:
    """Return the meta of an overview or a view aggregated again."""
    response = client.post(path, json={**SIZE, **body})
    assert response.status_code == 200, response.text
    return response.json()["meta"]


def test_a_plot_leaves_out_the_flagged_rows_while_asked_and_flagged(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """Without the flag nothing is left out, asked or not; with it, only when asked; the meta tells which."""
    with serve([data]) as client:
        meta = plot_body(client, XY)["meta"]
        assert meta["range_exclude"] is False
        assert meta["y_auto"] == [pytest.approx(padded(0.0, OUTLIER))]
        _paint(client, meta["task"], [10.5, 11.5], [500.0, 1500.0], EXCLUDE)
        assert client.get("/api/columns").json()["flags"]["range_excluded"]["kind"] == "selection"
        excluded = plot_body(client, XY)["meta"]
        assert excluded["range_exclude"] is True
        assert excluded["y_auto"] == [pytest.approx(padded(0.0, 10.0))]
        assert excluded["x_auto"] == [pytest.approx(padded(0.0, 10.0))]
        kept = plot_body(client, XY, range_exclude=False)["meta"]
        assert kept["range_exclude"] is False
        assert kept["y_auto"] == [pytest.approx(padded(0.0, OUTLIER))]
        refused = client.post("/api/plot", json={"encoding": XY, **SIZE, "range_exclude": 1})
        assert refused.status_code == 422


def test_a_flag_of_that_name_of_another_kind_leaves_nothing_out(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """A flag of a condition named range_excluded is no flag of the selected rows: no row is left out."""
    with serve([data]) as client:
        made = client.post(
            "/api/flags",
            json={"column": "y", "op": "ge", "value": 100, "labels": ["excluded", "included"], "name": "range_excluded"},
        )
        assert made.status_code == 200, made.text
        meta = plot_body(client, XY)["meta"]
        assert meta["range_exclude"] is False
        assert meta["y_auto"] == [pytest.approx(padded(0.0, OUTLIER))]


def _exclude_the_outlier(client: TestClient) -> dict:
    """Paint x 11 (y 1000) out of the ranges and return the meta of the plot drawn then."""
    first = plot_body(client, XY)["meta"]
    _paint(client, first["task"], [10.5, 11.5], [500.0, 1500.0], EXCLUDE)
    return plot_body(client, XY)["meta"]


def test_views_and_overviews_reuse_the_ranges_of_the_same_rows_left_out_only(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """An overview or a view of the same filter finds the ranges again when it leaves out other rows (asked otherwise); the same rows reuse the result."""
    with serve([data]) as client:
        excluded = _exclude_the_outlier(client)
        assert excluded["y_auto"] == [pytest.approx(padded(0.0, 10.0))]
        # The same size, filter and rows left out: the result drawn stands.
        assert _again(client, "/api/overview")["task"] == excluded["task"]
        whole = _again(client, "/api/overview", range_exclude=False)
        assert whole["range_exclude"] is False
        assert whole["y_auto"] == whole["y_ranges"] == [pytest.approx(padded(0.0, OUTLIER))]
        view = _again(client, "/api/view", x_ranges=[[0.0, 5.0]], y_ranges=[None])
        assert view["range_exclude"] is True
        assert view["y_auto"] == view["y_ranges"] == [pytest.approx(padded(0.0, 10.0))]
        narrowed = _again(client, "/api/overview")
        assert narrowed["y_auto"] == [pytest.approx(padded(0.0, 10.0))]


def test_the_ranges_of_a_flag_painted_over_are_found_again(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """Painted over (x 10 left out too), the flag's parts change, and an overview or a view does not reuse the ranges of the parts before."""
    with serve([data]) as client:
        _exclude_the_outlier(client)
        # A view and an overview found the ranges of the parts before.
        _again(client, "/api/view", x_ranges=[[0.0, 5.0]], y_ranges=[None])
        narrowed = _again(client, "/api/overview")
        _paint(client, narrowed["task"], [9.5, 10.5], [9.5, 10.5], EXCLUDE)
        repainted = _again(client, "/api/overview")
        assert repainted["task"] != narrowed["task"]
        assert repainted["y_auto"] == [pytest.approx(padded(0.0, 9.0))]
        zoomed = _again(client, "/api/view", x_ranges=[[0.0, 5.0]], y_ranges=[None])
        assert zoomed["y_ranges"] == [pytest.approx(padded(0.0, 9.0))]


def test_rows_painted_back_count_in_the_ranges_again(
    serve: Callable[..., AbstractContextManager[TestClient]], data: Path
) -> None:
    """Rows left out painted back to the base value count again: the overview finds the ranges of every row."""
    with serve([data]) as client:
        excluded = _exclude_the_outlier(client)
        _paint(client, excluded["task"], [9.5, 10.5], [9.5, 10.5], EXCLUDE)
        # An overview found the ranges with x 10 and 11 left out.
        _again(client, "/api/overview")
        back = _again(client, "/api/overview", range_exclude=False)
        _paint(client, back["task"], [8.5, 11.5], [-100.0, 1500.0], INCLUDE)
        included = _again(client, "/api/overview")
        assert included["range_exclude"] is True
        assert included["y_auto"] == [pytest.approx(padded(0.0, OUTLIER))]
