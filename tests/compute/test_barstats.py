"""Bar charts: a statistic of the y values of each facet cell, x level and series, over the rows the panel draws (Issue #652)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from ddviz.compute import boxes
from ddviz.compute.aggregate import Aggregation, aggregate
from ddviz.compute.barstats import bar_stats
from ddviz.shared.scatter import (
    BAR_STATS,
    BarSpec,
    ExpressionFilter,
    Filter,
    ScatterSpec,
    View,
)

N = 4000
FACETS = ["a", "b", "c"]
KINDS = ["p", "q", "r", "s", "t"]
COLORS = ["red", "blue"]
SHAPES = ["o", "v"]
# The local filter: a card of a column and a card of an expression.
FILTERS = [
    Filter("keep", range=[0.0, 0.8]),
    ExpressionFilter('pl.col("other") > 0.1', ["other"]),
]


@pytest.fixture
def frame() -> pl.DataFrame:
    """Return random rows of 3 Facet column levels, 5 x levels, 2 colors and 2 symbols, with a missing x, color, and a NaN and a null y."""
    rng = np.random.default_rng(652)
    y = rng.normal(20, 6, N)
    y[rng.random(N) < 0.03] = np.nan
    frame = pl.DataFrame(
        {
            "g": rng.choice(FACETS, N),
            "k": rng.choice(KINDS, N).astype(object),
            "y": y,
            "color": rng.choice(COLORS, N).astype(object),
            "shape": rng.choice(SHAPES, N),
            "keep": rng.random(N),
            "other": rng.random(N),
        }
    )
    missing = rng.random(N)
    return frame.with_columns(
        pl.when(missing < 0.02).then(None).otherwise(pl.col("k")).alias("k"),
        pl.when((missing >= 0.02) & (missing < 0.04)).then(None).otherwise(pl.col("color")).alias("color"),
        pl.when((missing >= 0.04) & (missing < 0.06)).then(None).otherwise(pl.col("y")).alias("y"),
    )


@pytest.fixture
def spec(tmp_path: Path, frame: pl.DataFrame) -> ScatterSpec:
    """Return y by the levels of k, Facet column g, Color color and Symbol shape, through the local filter, with the points and the bars."""
    path = tmp_path / "rows.parquet"
    frame.write_parquet(path, row_group_size=700)
    return ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["k"],
        y=["y"],
        color="color",
        row=None,
        col="g",
        symbol="shape",
        width=600,
        height=300,
        hover=["k", "y"],
        categorical=["k"],
        filters=FILTERS,
        bar=BarSpec(),
    )


def drawn(frame: pl.DataFrame) -> pl.DataFrame:
    """Return the rows of the bars: through the local filter, with an x, a color, a finite y."""
    return frame.filter(
        pl.col("keep").is_between(0.0, 0.8),
        pl.col("other") > 0.1,
        pl.col("k").is_not_null(),
        pl.col("color").is_not_null(),
        pl.col("y").is_finite(),
    )


def by_group(agg: Aggregation) -> dict[tuple, list[float]]:
    """Return ``[n, value]`` of each bar of the only pair, by its Facet column, x, color and symbol level."""
    (pair,) = agg.bars
    shapes = len(agg.levels["symbol"])
    found = {}
    for row, col, level, series, n, value in pair.values:
        assert row == 0
        key = (
            agg.levels["col"][col],
            agg.axis_levels["k"][level],
            agg.levels["color"][series // shapes],
            agg.levels["symbol"][series % shapes],
        )
        found[key] = [n, value]
    return found


def expected(rows: pl.DataFrame, stat: str) -> dict[tuple, list[float]]:
    """Return ``[n, value]`` of each group of `rows` by polars' group_by (numpy's median)."""
    keys = ["g", "k", "color", "shape"]
    groups = rows.group_by(keys).agg(
        pl.len().alias("n"),
        pl.col("y").mean().alias("mean"),
        pl.col("y").sum().alias("sum"),
        pl.col("y").alias("values"),
    )
    found = {}
    for row in groups.iter_rows(named=True):
        value = {
            "mean": row["mean"],
            "sum": row["sum"],
            "count": float(row["n"]),
            "median": float(np.median(row["values"])),
        }[stat]
        found[tuple(row[k] for k in keys)] = [row["n"], value]
    return found


def assert_same(found: dict[tuple, list[float]], wanted: dict[tuple, list[float]]) -> None:
    """Assert the same bars: the same groups and rows, the values within a relative 1e-9 (a streaming sum adds in any order)."""
    assert found.keys() == wanted.keys()
    for key, (n, value) in wanted.items():
        assert found[key][0] == n
        assert found[key][1] == pytest.approx(value, rel=1e-9)


@pytest.mark.parametrize("stat", BAR_STATS)
def test_each_bar_is_the_statistic_of_its_rows(
    spec: ScatterSpec, frame: pl.DataFrame, stat: str
) -> None:
    """The rows and the value of each bar are those of polars' group_by over the rows drawn: the local filter (a column's card and an expression's), a missing x or color and a NaN or null y left out."""
    agg = aggregate(replace(spec, bar=BarSpec(stat)))
    (pair,) = agg.bars
    assert (pair.x, pair.y, pair.stat) == ("k", "y", stat)
    assert_same(by_group(agg), expected(drawn(frame), stat))


@pytest.mark.parametrize("cell_rows", [boxes.CELL_ROWS, 5])
def test_the_median_is_that_of_the_box_plots(
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
    spec: ScatterSpec,
    frame: pl.DataFrame,
    cell_rows: int,
) -> None:
    """The bar of the median is the median of the box of the same rows, also of a column whose values gather in one cell and are cut again."""
    monkeypatch.setattr(boxes, "CELL_ROWS", cell_rows)
    # Far values gather the others in one cell of a group's range.
    far = frame.with_columns(
        pl.when(pl.col("keep") > 0.79).then(pl.col("y") * 1e9).otherwise(pl.col("y")).alias("y")
    )
    path = tmp_path / "far.parquet"
    far.write_parquet(path, row_group_size=700)
    files = {c: [str(path)] for c in far.columns}
    agg = aggregate(replace(spec, files=files, box=True, bar=BarSpec("median")))
    (bars,) = agg.bars
    (box,) = agg.boxes
    medians = {tuple(b[:4]): b[7] for b in box.stats}
    assert len(bars.values) == len(medians)
    for *group, _, value in bars.values:
        assert value == medians[tuple(group)]
    assert_same(by_group(agg), expected(drawn(far), "median"))


def test_the_bars_alone_keep_no_bins_and_count_their_rows(spec: ScatterSpec, frame: pl.DataFrame) -> None:
    """Without the points element the bars draw no point, and the bars are those drawn under the points."""
    alone = aggregate(replace(spec, points=False))
    assert alone.bins.height == 0
    assert_same(by_group(alone), by_group(aggregate(spec)))
    assert sum(n for n, _ in by_group(alone).values()) == drawn(frame).height


def test_a_zoom_keeps_the_bars_and_another_filter_finds_them_again(
    spec: ScatterSpec, frame: pl.DataFrame
) -> None:
    """A view that knows the bars of its statistic does not aggregate them; another statistic or filter aggregates again."""
    stages: list[str] = []
    agg = aggregate(spec, stages.append)
    assert "bar" in stages
    view = View(
        x_ranges=[[0.5, 2.5]],
        y_ranges=[[10.0, 30.0]],
        levels=agg.all_levels,
        facets={"row": agg.levels["row"], "col": agg.levels["col"]},
        x_auto=[list(r) for r in agg.x_auto],
        y_auto=[list(r) for r in agg.y_auto],
        axis_levels=agg.axis_levels,
        bars=agg.bars,
    )
    stages.clear()
    zoomed = aggregate(replace(spec, view=view), stages.append)
    assert zoomed.bars == agg.bars
    assert "bar" not in stages
    summed = aggregate(replace(spec, view=view, bar=BarSpec("sum")), stages.append)
    assert "bar" in stages
    assert_same(by_group(summed), expected(drawn(frame), "sum"))
    narrowed = aggregate(
        replace(
            spec,
            view=replace(view, facets=None, x_auto=None, y_auto=None, bars=[]),
            filters=[Filter("keep", range=[0.0, 0.3])],
        )
    )
    rows = frame.filter(
        pl.col("keep") <= 0.3,
        pl.col("k").is_not_null(),
        pl.col("color").is_not_null(),
        pl.col("y").is_finite(),
    )
    assert_same(by_group(narrowed), expected(rows, "mean"))


def test_no_bars_on_a_log_axis_a_date_or_without_them(spec: ScatterSpec) -> None:
    """A y on a log axis or of dates has no bars, nor a spec without them."""
    stages: list[str] = []
    assert aggregate(replace(spec, bar=None), stages.append).bars == []
    assert "bar" not in stages
    assert aggregate(replace(spec, log_y=["y"])).bars == []
    assert replace(spec, temporal={"y": "datetime"}).bar_pairs() == set()
    assert replace(spec, temporal={"y": "duration"}).bar_pairs() == {("k", "y")}


def write(tmp_path: Path, y: np.ndarray) -> dict[str, list[str]]:
    """Write rows of y by two levels of k; return the files of each column."""
    path = tmp_path / "bars.parquet"
    pl.DataFrame({"k": ["p", "q"] * (len(y) // 2), "y": y}).write_parquet(path)
    return {"k": [str(path)], "y": [str(path)]}


def simple(files: dict[str, list[str]], stat: str, **changes: object) -> ScatterSpec:
    """Return y by k with the bars of `stat`."""
    return ScatterSpec(
        files=files,
        x=["k"],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=400,
        height=300,
        categorical=["k"],
        hover=["k", "y"],
        bar=BarSpec(stat),
        **changes,
    )


def test_the_automatic_range_shown_holds_0_and_every_bar(tmp_path: Path) -> None:
    """The bars of values from 100 to 200 start at 0, below the range of the data, and a negative sum's bar lies within the range too."""
    rng = np.random.default_rng(3)
    files = write(tmp_path, rng.uniform(100, 200, 1000))
    agg = aggregate(simple(files, "mean"))
    lo, hi = agg.y_shown_auto[0]
    assert agg.y_auto[0][0] > 90
    assert lo <= 0
    assert hi >= max(b[5] for b in agg.bars[0].values)
    assert agg.y_ranges[0] == agg.y_shown_auto[0]
    files = write(tmp_path, rng.uniform(-5, -1, 1000))
    agg = aggregate(simple(files, "sum"))
    lo, hi = agg.y_shown_auto[0]
    assert lo <= min(b[5] for b in agg.bars[0].values) < -500
    assert hi >= 0


def test_the_automatic_range_shown_of_stacked_bars_holds_the_ends_of_every_stack(tmp_path: Path) -> None:
    """Stacked, the sums of positive and negative series of a level stack apart: the automatic range shown holds the top of the positive ones and the bottom of the negative ones of each level, past every single bar (Issue #653)."""
    rng = np.random.default_rng(5)
    n = 400
    color = np.array(["u", "v", "w", "z"])[np.arange(n) % 4]
    sign = np.where(np.isin(color, ["u", "v"]), 1.0, -1.0)
    path = tmp_path / "stacked.parquet"
    pl.DataFrame(
        {"k": np.array(["p", "q"])[(np.arange(n) // 4) % 2], "c": color, "y": sign * rng.uniform(1, 3, n)}
    ).write_parquet(path)
    files = {c: [str(path)] for c in ("k", "c", "y")}
    stacked = aggregate(replace(simple(files, "sum"), color="c", bar=BarSpec("sum", "stack")))
    side = aggregate(replace(simple(files, "sum"), color="c", bar=BarSpec("sum", "dodge")))
    values = stacked.bars[0].values
    tops = [sum(b[5] for b in values if b[2] == level and b[5] > 0) for level in (0, 1)]
    bottoms = [sum(b[5] for b in values if b[2] == level and b[5] < 0) for level in (0, 1)]
    lo, hi = stacked.y_shown_auto[0]
    assert hi >= max(tops)
    assert lo <= min(bottoms)
    side_lo, side_hi = side.y_shown_auto[0]
    assert side_hi < max(tops)
    assert side_lo > min(bottoms)
    assert side_hi >= max(b[5] for b in values)
    assert side_lo <= min(b[5] for b in values)


def test_a_range_given_stays(tmp_path: Path) -> None:
    """A view's range given (the lock of the axes) is drawn as it is, the bars beyond it or not."""
    files = write(tmp_path, np.random.default_rng(4).uniform(100, 200, 1000))
    overview = aggregate(simple(files, "mean"))
    view = View(
        x_ranges=[None],
        y_ranges=[[120.0, 180.0]],
        levels=overview.all_levels,
        axis_levels=overview.axis_levels,
    )
    agg = aggregate(simple(files, "mean", view=view))
    assert agg.y_ranges[0] == (120.0, 180.0)


def test_bar_stats_of_no_rows_is_empty() -> None:
    """No rows make no bars, whatever the statistic."""
    frame = pl.LazyFrame(
        {boxes.GROUP: [], boxes.VALUE: []},
        schema={boxes.GROUP: pl.Int64, boxes.VALUE: pl.Float64},
    )
    assert all(bar_stats(frame, stat) == {} for stat in BAR_STATS)
    with pytest.raises(ValueError, match="statistic"):
        bar_stats(frame, "max")
