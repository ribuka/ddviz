"""The automatic ranges shown: the automatic ranges of the data widened to hold the lines of the mean plus or minus n standard deviations."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from ddviz.compute.aggregate import aggregate
from ddviz.compute.foundranges import padded, shown_auto, widened
from ddviz.compute.hist import edges
from ddviz.shared.axisscale import RANGE_PADDING
from ddviz.shared.scatter import (
    Filter,
    Histogram,
    RefStat,
    RefStats,
    ScatterSpec,
    Smoothing,
    View,
)

N = 4000
LEVELS = ["a", "b"]
K = 3.0


def stats(*cells: tuple[float | None, float | None]) -> list[list]:
    """Return the statistics of a pair's panels of the given means and deviations, one facet col each."""
    return [[0, col, 10, mean, std, []] for col, (mean, std) in enumerate(cells)]


AUTO = (-0.2, 10.2)


def test_the_example_of_the_issue() -> None:
    """Lines from -0.77 to 10.77 over (-0.2, 10.2) span the padded width of both together."""
    assert widened(AUTO, -0.77, 10.77) == pytest.approx((-1.0008, 11.0008))


@pytest.mark.parametrize(
    ("cells", "expected"),
    [
        # Within: the automatic range itself.
        ([(5.0, 1.0), (4.0, 1.0)], AUTO),
        # Below only: lo = -1, W = 11.2; the top stays.
        ([(6.0, 1.0), (2.0, 1.0)], (-1.0 - 11.2 * RANGE_PADDING, 10.2)),
        # Above only: hi = 12, W = 12.2; the bottom stays.
        ([(9.0, 1.0)], (-0.2, 12.0 + 12.2 * RANGE_PADDING)),
        # Both sides, over two panels: lo = -2, hi = 13, W = 15.
        ([(1.0, 1.0), (10.0, 1.0)], (-2.0 - 15 * RANGE_PADDING, 13.0 + 15 * RANGE_PADDING)),
    ],
)
def test_lines_leaving_the_range_widen_only_their_side(
    cells: list[tuple[float, float]], expected: tuple[float, float]
) -> None:
    """A side the lines pass takes the farthest end with a margin of the width of both; within, nothing changes."""
    ref_stats = [RefStats("x", "y", "x", stats(*cells))]
    (shown,) = shown_auto(["x"], "x", [AUTO], ref_stats, {"x": K})
    assert shown == pytest.approx(expected)


def test_without_a_deviation_or_n_the_range_stays() -> None:
    """A panel without a deviation (a single row) or without the moments holds nothing, and n 0 none at all."""
    far = [RefStats("x", "y", "x", stats((5.0, 100.0)))]
    assert shown_auto(["x"], "x", [AUTO], far, {"x": 0.0}) == [AUTO]
    assert shown_auto(["x"], "x", [AUTO], far, {}) == [AUTO]
    lone = [RefStats("x", "y", "x", stats((5.0, None), (None, None)))]
    assert shown_auto(["x"], "x", [AUTO], lone, {"x": K}) == [AUTO]
    # The statistics of y, or of another x column, are not those of x.
    other = [RefStats("x", "y", "y", stats((5.0, 100.0))), RefStats("w", "y", "x", stats((5.0, 100.0)))]
    assert shown_auto(["x"], "x", [AUTO], other, {"x": K}) == [AUTO]


@pytest.fixture
def frame() -> pl.DataFrame:
    """Return x uniform over 0 to 10 and y normal, with two Facet column levels whose x differ."""
    rng = np.random.default_rng(3)
    g = rng.choice(LEVELS, N)
    x = rng.uniform(0, 10, N)
    return pl.DataFrame(
        {
            # The panels of b lie a little higher: their lines differ.
            "x": np.where(g == "b", x * 0.8 + 2, x),
            "y": rng.normal(0, 1, N),
            "g": g,
            "keep": rng.random(N),
        }
    )


@pytest.fixture
def spec(tmp_path: Path, frame: pl.DataFrame) -> ScatterSpec:
    """Return x against y with Facet column g, the lines of x up to 3 standard deviations (a line of n = 2 and a band of n = 3)."""
    path = tmp_path / "rows.parquet"
    frame.write_parquet(path, row_group_size=700)
    return ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["x"],
        y=["y"],
        color=None,
        row=None,
        col="g",
        width=600,
        height=300,
        hover=["x", "y"],
        ref_stats=[RefStat("x", moments=True, sigma=K)],
    )


def expected_shown(rows: pl.DataFrame) -> tuple[tuple[float, float], tuple[float, float]]:
    """Return the automatic range of x over `rows` and that shown with the lines of `K` deviations of each Facet column level, by the formula of Issue #492."""
    auto = padded(rows["x"].min(), rows["x"].max())
    ends = []
    for level in LEVELS:
        values = rows.filter(pl.col("g") == level)["x"].to_numpy()
        mean, std = values.mean(), values.std(ddof=1)
        ends.append((mean - K * std, mean + K * std))
    low, high = min(e[0] for e in ends), max(e[1] for e in ends)
    a, b = auto
    lo, hi = min(a, low), max(b, high)
    width = hi - lo
    shown = (lo - RANGE_PADDING * width if low < a else a, hi + RANGE_PADDING * width if high > b else b)
    return auto, shown


def test_the_overview_spans_the_lines_of_every_panel(
    spec: ScatterSpec, frame: pl.DataFrame
) -> None:
    """The overview's ranges hold the mean plus and minus 3 deviations of both panels; the automatic range of the data stays that of the data."""
    agg = aggregate(spec)
    auto, shown = expected_shown(frame)
    # The lines of a uniform column at n = 3 leave its range on both sides.
    assert shown[0] < auto[0]
    assert shown[1] > auto[1]
    assert agg.x_auto[0] == pytest.approx(auto)
    assert agg.x_shown_auto[0] == pytest.approx(shown)
    assert agg.x_ranges[0] == pytest.approx(shown)
    # y asks for no line: its ranges are the automatic one.
    assert agg.y_shown_auto == agg.y_auto == agg.y_ranges


def test_the_histograms_and_the_smoothing_lines_keep_the_range_of_the_data(
    spec: ScatterSpec,
) -> None:
    """The bins and the smoothing lines span the automatic range of the data, not the range the lines widen."""
    agg = aggregate(replace(spec, hist=Histogram("x", 10), smooth=Smoothing("gcv")))
    auto = agg.x_auto[0]
    assert agg.x_ranges[0] != auto
    (hists,) = agg.hists
    assert hists.edges == edges(auto, 10)
    (smooths,) = agg.smooths
    xs = [v for line in smooths.lines for v in line[3]]
    assert xs
    assert all(auto[0] <= v <= auto[1] for v in xs)


def test_a_view_widens_only_the_columns_without_a_range(
    spec: ScatterSpec, frame: pl.DataFrame
) -> None:
    """A range given stays; a column without one takes the range shown, of the statistics the view knows for the same filter and of the rows of another filter."""
    agg = aggregate(spec)
    known = View(
        x_ranges=[[1.0, 2.0]],
        y_ranges=[None],
        levels=agg.all_levels,
        facets={"row": agg.levels["row"], "col": agg.levels["col"]},
        x_auto=[list(r) for r in agg.x_auto],
        y_auto=[list(r) for r in agg.y_auto],
        ref_stats=agg.ref_stats,
    )
    given = aggregate(replace(spec, view=known))
    assert given.x_ranges[0] == (1.0, 2.0)
    assert given.x_shown_auto == agg.x_shown_auto
    left = aggregate(replace(spec, view=replace(known, x_ranges=[None])))
    assert left.x_ranges[0] == pytest.approx(agg.x_shown_auto[0])
    other = aggregate(
        replace(
            spec,
            view=replace(known, x_ranges=[None], facets=None, x_auto=None, y_auto=None, ref_stats=[]),
            filters=[Filter("keep", range=[0.0, 0.3])],
        )
    )
    auto, shown = expected_shown(frame.filter(pl.col("keep") <= 0.3))
    assert other.x_auto[0] == pytest.approx(auto)
    assert other.x_ranges[0] == pytest.approx(shown)
    assert other.x_ranges[0] != pytest.approx(agg.x_shown_auto[0])
