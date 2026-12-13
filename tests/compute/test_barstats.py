"""Bar charts: a statistic of the y values of each facet cell, x level and series, over the rows the panel draws (Issue #652)."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from ddviz.compute import boxes
from ddviz.compute.aggregate import Aggregation, aggregate
from ddviz.compute.barstats import bar_stats, t_quantile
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
    for row, col, level, series, n, value, *_ in pair.values:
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
    for bar in bars.values:
        assert bar[5] == medians[tuple(bar[:4])]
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


@pytest.mark.parametrize(
    ("df", "quantile"),
    [
        (1, 12.7062),
        (2, 4.3027),
        (5, 2.5706),
        (10, 2.2281),
        (30, 2.0423),
        (100, 1.9840),
        (1000, 1.9623),
    ],
)
def test_t_quantile_is_that_of_the_table_of_t(df: int, quantile: float) -> None:
    """The 97.5 % point of Student's t is that of a table of t, to its 4 decimals (Issue #657)."""
    assert abs(t_quantile(0.975, df) - quantile) <= 1e-4


def test_t_quantile_is_symmetric_about_0() -> None:
    """The lower quantiles are the upper ones negated, and the median is 0."""
    assert t_quantile(0.025, 4) == pytest.approx(-t_quantile(0.975, 4), rel=1e-12)
    assert t_quantile(0.5, 3) == 0.0


@pytest.mark.parametrize(("p", "df"), [(0.0, 3), (1.0, 3), (0.975, 0), (0.975, -1)])
def test_t_quantile_refuses_a_probability_or_freedom_out_of_range(p: float, df: float) -> None:
    """A probability outside (0, 1) or degrees of freedom not above 0 have no quantile."""
    with pytest.raises(ValueError, match="t_quantile"):
        t_quantile(p, df)


# The single row of its group: Facet column c, x t and color blue.
SINGLE = ("c", "t", "blue")


@pytest.fixture
def error_spec(tmp_path: Path) -> tuple[ScatterSpec, pl.DataFrame]:
    """Return y by the levels of k, Facet column g and Color color, with the bars of the mean, and its rows: 4,000 rows but one group of a single row, with NaN y."""
    rng = np.random.default_rng(657)
    y = rng.normal(20, 6, N)
    y[rng.random(N) < 0.03] = np.nan
    frame = pl.DataFrame(
        {
            "g": rng.choice(FACETS, N),
            "k": rng.choice(KINDS, N),
            "y": y,
            "color": rng.choice(COLORS, N),
        }
    )
    alone = (pl.col("g") == SINGLE[0]) & (pl.col("k") == SINGLE[1]) & (pl.col("color") == SINGLE[2])
    frame = pl.concat(
        [frame.filter(~alone), pl.DataFrame({"g": [SINGLE[0]], "k": [SINGLE[1]], "y": [7.5], "color": [SINGLE[2]]})]
    )
    path = tmp_path / "errors.parquet"
    frame.write_parquet(path, row_group_size=700)
    spec = ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["k"],
        y=["y"],
        color="color",
        row=None,
        col="g",
        width=600,
        height=300,
        hover=["k", "y"],
        categorical=["k"],
        bar=BarSpec(),
    )
    return spec, frame


def error_bars(agg: Aggregation) -> dict[tuple, list[float | None]]:
    """Return ``[low, high]`` of the error bar of each bar of the only pair, by its Facet column, x and color level."""
    (pair,) = agg.bars
    return {
        (agg.levels["col"][col], agg.axis_levels["k"][level], agg.levels["color"][series]): [low, high]
        for _row, col, level, series, _n, _value, low, high in pair.values
    }


@pytest.mark.parametrize("error", ["se", "sd", "ci95"])
def test_the_error_bars_are_those_of_the_mean_and_standard_deviation_of_their_rows(
    error_spec: tuple[ScatterSpec, pl.DataFrame], error: str
) -> None:
    """The ends of each error bar are the mean ± the standard error, the standard deviation (ddof 1) or t(0.975, n − 1) standard errors, from polars' mean, std and len over the rows of the group; a group of one row has none (Issue #657)."""
    spec, frame = error_spec
    agg = aggregate(replace(spec, bar=BarSpec("mean", "dodge", error)))
    groups = (
        frame.filter(pl.col("y").is_finite())
        .group_by("g", "k", "color")
        .agg(pl.col("y").mean().alias("mean"), pl.col("y").std(ddof=1).alias("sd"), pl.len().alias("n"))
    )
    wanted: dict[tuple, list[float | None]] = {}
    for row in groups.iter_rows(named=True):
        key = (row["g"], row["k"], row["color"])
        if row["n"] == 1:
            wanted[key] = [None, None]
            continue
        n, sd = row["n"], row["sd"]
        half = {"se": sd / math.sqrt(n), "sd": sd, "ci95": t_quantile(0.975, n - 1) * sd / math.sqrt(n)}[error]
        wanted[key] = [row["mean"] - half, row["mean"] + half]
    found = error_bars(agg)
    assert found.keys() == wanted.keys()
    assert found[SINGLE] == [None, None]
    for key, ends in wanted.items():
        assert found[key] == pytest.approx(ends, rel=1e-9)


def test_bars_without_error_bars_have_no_ends(error_spec: tuple[ScatterSpec, pl.DataFrame]) -> None:
    """Without error bars, every bar's ends are None, also of the other statistics."""
    spec, _ = error_spec
    for bar in (BarSpec(), BarSpec("median"), BarSpec("sum", "stack"), BarSpec("count")):
        assert all(ends == [None, None] for ends in error_bars(aggregate(replace(spec, bar=bar))).values())


def test_a_zoom_finds_the_error_bars_asked_again(error_spec: tuple[ScatterSpec, pl.DataFrame]) -> None:
    """A view that knows the bars of the mean without error bars aggregates them again for error bars, and keeps those it knows of the same error bars."""
    spec, _ = error_spec
    agg = aggregate(spec)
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
    stages: list[str] = []
    sd = replace(spec, view=view, bar=BarSpec("mean", "dodge", "sd"))
    found = aggregate(sd, stages.append)
    assert "bar" in stages
    assert found.bars[0].error == "sd"
    overview = error_bars(aggregate(replace(spec, bar=sd.bar)))
    assert error_bars(found).keys() == overview.keys()
    for key, ends in error_bars(found).items():
        assert ends == pytest.approx(overview[key], rel=1e-9)
    stages.clear()
    assert aggregate(replace(sd, view=replace(view, bars=found.bars)), stages.append).bars == found.bars
    assert "bar" not in stages


def test_the_automatic_range_shown_holds_the_ends_of_the_error_bars(tmp_path: Path) -> None:
    """The error bars of the standard deviation of the values 0, 0, 10, 10 reach past 0 and 10, the range of the data: the automatic range shown holds their ends (Issue #657)."""
    files = write(tmp_path, np.array([0.0, 0.0, 0.0, 0.0, 10.0, 10.0, 10.0, 10.0]))
    agg = aggregate(replace(simple(files, "mean"), bar=BarSpec("mean", "dodge", "sd")))
    lows = [b[6] for b in agg.bars[0].values]
    highs = [b[7] for b in agg.bars[0].values]
    assert min(lows) < 0
    assert max(highs) > 10
    lo, hi = agg.y_shown_auto[0]
    assert lo <= min(lows)
    assert hi >= max(highs)
    assert aggregate(simple(files, "mean")).y_shown_auto[0][1] < max(highs)


def test_bar_stats_has_error_bars_only_of_the_mean() -> None:
    """An error bar of another statistic, or an unknown one, is refused."""
    frame = pl.LazyFrame({boxes.GROUP: [0, 0], boxes.VALUE: [1.0, 2.0]})
    with pytest.raises(ValueError, match="error bar"):
        bar_stats(frame, "median", "se")
    with pytest.raises(ValueError, match="error bar"):
        bar_stats(frame, "mean", "range")
