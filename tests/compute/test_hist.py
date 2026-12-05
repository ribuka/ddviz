"""Histograms behind the points: each panel's rows of each color level, counted in bins of equal width over the automatic range of the axis chosen (Issue #459)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from ddviz.compute.aggregate import Aggregation, aggregate
from ddviz.shared.scatter import (
    ECDF_BINS,
    HIST_AXIS,
    Filter,
    Histogram,
    ScatterSpec,
    View,
)

N = 4000
LEVELS = ["a", "b", "c"]
COLORS = ["r", "s"]
KINDS = ["p", "q", "r", "t"]


@pytest.fixture
def frame() -> pl.DataFrame:
    """Return random rows with three Facet column levels, two colors, a categorical column, a symbol, and rows no panel draws."""
    rng = np.random.default_rng(11)
    frame = pl.DataFrame(
        {
            "x": rng.lognormal(2, 0.5, N),
            "y": rng.normal(-5, 3, N),
            "g": rng.choice(LEVELS, N),
            "color": rng.choice(COLORS, N),
            "kind": rng.choice(KINDS, N),
            "shape": rng.choice(["o", "v"], N),
            "keep": rng.random(N),
        }
    )
    # Rows no panel draws: a missing x or y, a missing Facet column or color.
    nulls = pl.DataFrame(
        {
            "x": [None, 1.0, float("nan"), 2.0, 3.0, 4.0],
            "y": [1.0, None, 2.0, float("inf"), 4.0, 5.0],
            "g": ["a", "b", "c", "a", None, "b"],
            "color": ["r", "r", "s", "s", "r", None],
            "kind": [None, "p", "q", "r", "t", "p"],
            "shape": ["o"] * 6,
            "keep": [0.5] * 6,
        }
    )
    return pl.concat([frame, nulls])


@pytest.fixture
def spec(tmp_path: Path, frame: pl.DataFrame) -> ScatterSpec:
    """Return x against y with Facet column g and Color color, with the histograms of x in 10 bins."""
    path = tmp_path / "rows.parquet"
    frame.write_parquet(path, row_group_size=700)
    return ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["x"],
        y=["y"],
        color="color",
        row=None,
        col="g",
        width=600,
        height=300,
        hover=["x", "y"],
        hist=Histogram("x", 10),
    )


def drawn(frame: pl.DataFrame, x: str = "x", y: str | None = "y") -> pl.DataFrame:
    """Return the rows a panel of x and y draws: both on their axes (x alone without y), with a color and a Facet column level."""
    on_x = pl.col(x).is_not_null() if x == "kind" else pl.col(x).is_finite()
    on_y = pl.lit(True) if y is None else pl.col(y).is_finite()
    return frame.filter(
        on_x,
        on_y,
        pl.col("color").is_not_null(),
        pl.col("g").is_not_null(),
    )


def hist_only(spec: ScatterSpec, **changes: object) -> ScatterSpec:
    """Return `spec` with the histograms of its x alone, along the counts' axis (`HIST_AXIS`), as `ddviz.server.plan.scatter_spec` makes it."""
    return replace(
        spec,
        y=[HIST_AXIS],
        files={**spec.files, HIST_AXIS: []},
        points=False,
        hover=["x"],
        **changes,
    )


def by_cell(agg: Aggregation) -> dict[tuple[str, str], list[int]]:
    """Return the histogram of each Facet column level and color level of the only pair."""
    (pair,) = agg.hists
    assert all(row == 0 for row, *_ in pair.counts)
    return {
        (agg.levels["col"][col], agg.levels["color"][level]): counts
        for _, col, level, counts in pair.counts
    }


def expected(rows: pl.DataFrame, values: str, bounds: list[float], n: int) -> dict:
    """Return numpy's histogram of `values` of each Facet column level and color over `bounds`."""
    found = {}
    for g in LEVELS:
        for c in COLORS:
            part = rows.filter(pl.col("g") == g, pl.col("color") == c)[values].to_numpy()
            found[g, c] = np.histogram(part, bins=n, range=tuple(bounds))[0].tolist()
    return found


@pytest.mark.parametrize("axis", ["x", "y"])
@pytest.mark.parametrize("n", [10, 7])
def test_each_panel_counts_its_rows_as_numpy(
    spec: ScatterSpec, frame: pl.DataFrame, axis: str, n: int
) -> None:
    """The rows of each bin of each panel and color level are numpy's histogram over the automatic range, rows not drawn left out."""
    agg = aggregate(replace(spec, hist=Histogram(axis, n)))
    (pair,) = agg.hists
    bounds = list(agg.x_auto[0] if axis == "x" else agg.y_auto[0])
    assert (pair.axis, pair.levels) == (axis, None)
    assert pair.edges == pytest.approx(np.linspace(*bounds, n + 1).tolist())
    assert by_cell(agg) == expected(drawn(frame), axis, bounds, n)


def test_a_log_axis_is_cut_at_equal_steps_of_log10(
    spec: ScatterSpec, frame: pl.DataFrame
) -> None:
    """On a log axis the bins are of equal width in log10 of the values, over the range's positions."""
    agg = aggregate(replace(spec, log_x=["x"]))
    bounds = list(agg.x_auto[0])
    rows = drawn(frame).filter(pl.col("x") > 0).with_columns(lx=pl.col("x").log10())
    assert agg.hists[0].edges == pytest.approx(np.linspace(*bounds, 11).tolist())
    assert by_cell(agg) == expected(rows, "lx", bounds, 10)


def test_a_categorical_axis_counts_its_levels(
    spec: ScatterSpec, frame: pl.DataFrame
) -> None:
    """A categorical column counts the rows of each of its levels, in their order, whatever the number of bins."""
    agg = aggregate(replace(spec, x=["kind"], categorical=["kind"], hist=Histogram("x", 7)))
    (pair,) = agg.hists
    levels = agg.axis_levels["kind"]
    assert (pair.edges, pair.levels) == (None, len(levels))
    rows = drawn(frame, "kind")
    for (g, c), counts in by_cell(agg).items():
        part = rows.filter(pl.col("g") == g, pl.col("color") == c)
        assert counts == [part.filter(pl.col("kind") == k).height for k in levels]


def test_the_local_filter_leaves_rows_out_and_the_symbol_splits_none(
    spec: ScatterSpec, frame: pl.DataFrame
) -> None:
    """Only the rows of the local filter are counted, and a symbol column does not split a color level's histogram."""
    asked = replace(spec, filters=[Filter("keep", range=[0.0, 0.5])], symbol="shape")
    agg = aggregate(asked)
    assert len(agg.levels["symbol"]) == 2
    rows = drawn(frame).filter(pl.col("keep") <= 0.5)
    assert by_cell(agg) == expected(rows, "x", list(agg.x_auto[0]), 10)


def test_the_bars_alone_keep_no_bins_of_points(spec: ScatterSpec) -> None:
    """Without the points element, the panels count the histograms and draw no point."""
    agg = aggregate(replace(spec, points=False))
    assert agg.bins.height == 0
    assert by_cell(agg) == by_cell(aggregate(spec))


def test_a_zoom_keeps_the_histograms_and_another_filter_counts_them_again(
    spec: ScatterSpec, frame: pl.DataFrame
) -> None:
    """A view that knows the histograms does not count them; one of another filter counts its rows."""
    stages: list[str] = []
    agg = aggregate(spec, stages.append)
    assert "hist" in stages
    view = View(
        x_ranges=[[5.0, 8.0]],
        y_ranges=[[-6.0, -4.0]],
        levels=agg.all_levels,
        facets={"row": agg.levels["row"], "col": agg.levels["col"]},
        x_auto=[list(r) for r in agg.x_auto],
        y_auto=[list(r) for r in agg.y_auto],
        hists=agg.hists,
    )
    stages.clear()
    zoomed = aggregate(replace(spec, view=view), stages.append)
    assert zoomed.hists == agg.hists
    assert "hist" not in stages
    narrowed = aggregate(
        replace(
            spec,
            view=replace(view, facets=None, x_auto=None, y_auto=None, hists=[]),
            filters=[Filter("keep", range=[0.0, 0.3])],
        )
    )
    rows = drawn(frame).filter(pl.col("keep") <= 0.3)
    assert by_cell(narrowed) == expected(rows, "x", list(narrowed.x_auto[0]), 10)


def test_no_histograms_without_them(spec: ScatterSpec) -> None:
    """A spec without histograms counts none."""
    stages: list[str] = []
    assert aggregate(replace(spec, hist=None), stages.append).hists == []
    assert "hist" not in stages


def test_the_histograms_of_x_alone_count_its_rows_as_numpy(
    spec: ScatterSpec, frame: pl.DataFrame
) -> None:
    """X alone counts the rows of each Facet column level and color level on x, whatever their y, and draws no point."""
    agg = aggregate(hist_only(spec))
    (pair,) = agg.hists
    assert (pair.x, pair.y, pair.axis) == ("x", HIST_AXIS, "x")
    bounds = list(agg.x_auto[0])
    assert by_cell(agg) == expected(drawn(frame, y=None), "x", bounds, 10)
    assert agg.bins.height == 0


def test_the_ecdf_of_x_alone_counts_1000_bins_as_numpy(
    spec: ScatterSpec, frame: pl.DataFrame
) -> None:
    """The ECDF of x alone counts each Facet column level and color level in `ECDF_BINS` bins over the automatic range, as numpy's histogram (Issue #476)."""
    agg = aggregate(hist_only(spec, hist=Histogram("x", ECDF_BINS, "ecdf")))
    (pair,) = agg.hists
    bounds = list(agg.x_auto[0])
    assert pair.edges == pytest.approx(np.linspace(*bounds, ECDF_BINS + 1).tolist())
    found = expected(drawn(frame, y=None), "x", bounds, ECDF_BINS)
    assert by_cell(agg) == found
    assert sum(map(sum, found.values())) == drawn(frame, y=None).height


def test_the_histograms_of_a_categorical_x_alone_count_its_levels(
    spec: ScatterSpec, frame: pl.DataFrame
) -> None:
    """A categorical x alone counts the rows of each of its levels."""
    agg = aggregate(hist_only(spec, x=["kind"], categorical=["kind"]))
    levels = agg.axis_levels["kind"]
    rows = drawn(frame, "kind", y=None)
    for (g, c), counts in by_cell(agg).items():
        part = rows.filter(pl.col("g") == g, pl.col("color") == c)
        assert counts == [part.filter(pl.col("kind") == k).height for k in levels]
