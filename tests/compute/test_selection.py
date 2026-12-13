"""A box on the histograms of x alone selects the rows whose x is in its x range, and counts them in the result's bins (Issue #461); on bar charts alone, the rows of the bars its x range overlaps (Issue #654)."""

from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from ddviz.compute.aggregate import COUNT, INDEX, aggregate
from ddviz.compute.plotscan import plot_scan
from ddviz.compute.selection import selection_columns, selection_filter
from ddviz.compute.tasks.plot import run_plot
from ddviz.server.derive import box_selection, selection_spec
from ddviz.shared.manifest import PlotManifest
from ddviz.shared.scatter import HIST_AXIS, BarSpec, Filter, Histogram, ScatterSpec

N = 3000
LEVELS = ["a", "b"]
COLORS = ["r", "s"]
KINDS = ["p", "q", "r", "t"]
# The box's y range holds no 0, the counts' axis of every row: it selects
# nonetheless, as the y range is of the bars' heights.
Y_RANGE = (0.2, 0.3)


@pytest.fixture
def frame() -> pl.DataFrame:
    """Return random rows with two Facet column levels, two colors, a categorical column, a filter column and missing values."""
    rng = np.random.default_rng(461)
    x = rng.lognormal(2, 0.6, N)
    # Values a log axis does not draw, and missing ones.
    x[rng.choice(N, 40, replace=False)] = -1.0
    x[rng.choice(N, 30, replace=False)] = np.nan
    frame = pl.DataFrame(
        {
            "x": x,
            "g": rng.choice(LEVELS, N),
            "color": rng.choice(COLORS, N),
            "kind": rng.choice(KINDS, N),
            "keep": rng.random(N),
        }
    )
    blank = rng.choice(N, 60, replace=False)
    return frame.with_row_index("i").with_columns(
        pl.when(pl.col("i").is_in(blank[:20])).then(None).otherwise(pl.col("g")).alias("g"),
        pl.when(pl.col("i").is_in(blank[20:40]))
        .then(None)
        .otherwise(pl.col("color"))
        .alias("color"),
        pl.when(pl.col("i").is_in(blank[40:])).then(None).otherwise(pl.col("kind")).alias("kind"),
        pl.when(pl.col("i") % 97 == 0).then(None).otherwise(pl.col("x")).alias("x"),
    ).drop("i")


def _manifest(tmp_path: Path, frame: pl.DataFrame, **fields: object) -> PlotManifest:
    """Draw the histograms of x alone with Facet column g, Color color and a local filter; return the result's manifest."""
    path = tmp_path / "rows.parquet"
    frame.write_parquet(path, row_group_size=700)
    spec = ScatterSpec(
        files={**{c: [str(path)] for c in frame.columns}, HIST_AXIS: []},
        **{
            "x": ["x"],
            "y": [HIST_AXIS],
            "color": "color",
            "row": None,
            "col": "g",
            "width": 600,
            "height": 300,
            "hover": ["x"],
            "points": False,
            "hist": Histogram("x", 10),
            "filters": [Filter("keep", range=[0.0, 0.7])],
            **fields,
        },
    )
    out = tmp_path / "plot"
    out.mkdir()
    run_plot(spec, out, lambda _: None)
    return PlotManifest.read(out)


def _selected(spec: ScatterSpec) -> set[int]:
    """Return the row indices `selection_filter` selects."""
    rows = (
        plot_scan(spec, selection_columns(spec), INDEX)
        .filter(*selection_filter(spec, INDEX))
        .select(INDEX)
        .collect()
    )
    return set(rows[INDEX].to_list())


def _drawn(frame: pl.DataFrame, level: str) -> pl.DataFrame:
    """Return the rows of Facet column `level` through the filter, with a color, by their row index."""
    return frame.with_row_index(INDEX).filter(
        pl.col("g") == level, pl.col("color").is_not_null(), pl.col("keep") <= 0.7
    )


def _panel(manifest: PlotManifest, level: str) -> int:
    """Return the panel of Facet column `level`."""
    return manifest.levels["col"].index(level)


def _by_color(hists: list, manifest: PlotManifest) -> dict[str, list[int]]:
    """Return the histogram of each color level of the only pair, all in the col of level "b"."""
    (pair,) = hists
    col = manifest.levels["col"].index("b")
    assert all((row, c) == (0, col) for row, c, *_ in pair.counts)
    return {manifest.levels["color"][level]: counts for *_, level, counts in pair.counts}


@pytest.mark.parametrize("log", [False, True])
def test_a_box_on_a_numeric_x_selects_its_rows_and_counts_them_as_numpy(
    tmp_path: Path, frame: pl.DataFrame, log: bool
) -> None:
    """The box selects the rows of its cell whose x is in its x range, whatever its y range; their bars match numpy's histogram in the result's bins."""
    manifest = _manifest(tmp_path, frame, log_x=["x"] if log else [])
    selection = box_selection(manifest, _panel(manifest, "b"), (12.0, 4.0), Y_RANGE)
    spec = selection_spec(manifest, selection)
    rows = _drawn(frame, "b").filter(pl.col("x").is_between(4.0, 12.0))
    assert 0 < rows.height < _drawn(frame, "b").height
    assert _selected(spec) == set(rows[INDEX].to_list())

    agg = aggregate(spec, selection_only=True)
    assert agg.selected_rows == rows.height
    bounds = manifest.x_auto[0]
    assert manifest.hists[0].edges == pytest.approx(np.linspace(*bounds, 11).tolist())
    expected = {}
    for color in COLORS:
        values = rows.filter(pl.col("color") == color)["x"].to_numpy()
        positions = np.log10(values) if log else values
        expected[color] = np.histogram(positions, bins=10, range=bounds)[0].tolist()
    assert _by_color(agg.selected_hists, manifest) == expected


def test_a_box_on_a_categorical_x_selects_the_levels_whose_bands_it_overlaps(
    tmp_path: Path, frame: pl.DataFrame
) -> None:
    """A box from 0.3 to 1.7 overlaps the bands of the first three levels (center ± 0.4), not the fourth: their rows are selected and counted per level."""
    manifest = _manifest(tmp_path, frame, x=["kind"], categorical=["kind"], hover=["kind"])
    levels = manifest.axis_levels["kind"]
    selection = box_selection(manifest, _panel(manifest, "b"), (0.3, 1.7), Y_RANGE)
    spec = selection_spec(manifest, selection)
    rows = _drawn(frame, "b").filter(pl.col("kind").is_in(levels[:3]))
    assert 0 < rows.height < _drawn(frame, "b").height
    assert _selected(spec) == set(rows[INDEX].to_list())

    agg = aggregate(spec, selection_only=True)
    assert agg.selected_rows == rows.height
    expected = {
        color: [
            rows.filter(pl.col("color") == color, pl.col("kind") == k).height
            for k in levels
        ]
        for color in COLORS
    }
    assert _by_color(agg.selected_hists, manifest) == expected
    assert all(counts[3] == 0 for counts in expected.values())


def test_a_box_beside_every_band_selects_nothing(
    tmp_path: Path, frame: pl.DataFrame
) -> None:
    """A box between two bands (from 0.45 to 0.55) overlaps none: no row, no bar."""
    manifest = _manifest(tmp_path, frame, x=["kind"], categorical=["kind"], hover=["kind"])
    selection = box_selection(manifest, 0, (0.45, 0.55), Y_RANGE)
    spec = selection_spec(manifest, selection)
    assert _selected(spec) == set()
    agg = aggregate(spec, selection_only=True)
    assert agg.selected_rows == 0
    assert agg.selected_hists[0].counts == []


def test_a_selection_of_a_scatter_plot_counts_no_bars(tmp_path: Path) -> None:
    """Beside a y column, the selection counts no bars of its own: the bars behind the points stay the result's."""
    frame = pl.DataFrame({"x": [1.0, 2.0, 3.0, 4.0], "y": [1.0, 2.0, 3.0, 4.0]})
    path = tmp_path / "xy.parquet"
    frame.write_parquet(path)
    spec = ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["x"],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=300,
        height=200,
        hover=["x", "y"],
        hist=Histogram("x", 4),
    )
    out = tmp_path / "plot"
    out.mkdir()
    run_plot(spec, out, lambda _: None)
    manifest = PlotManifest.read(out)
    selection = box_selection(manifest, 0, (1.5, 3.5), (0.0, 5.0))
    agg = aggregate(selection_spec(manifest, selection), selection_only=True)
    assert agg.selected_rows == 2
    assert agg.selected_hists == []
    assert int(agg.selected[COUNT].sum()) == 2


# ---- bar charts alone (Issue #654) ----

# With two series (the colors r and s), the bar of level l and series 0
# spans l - 0.36 .. l - 0.04, that of series 1 l + 0.04 .. l + 0.36; a
# stack spans l - 0.32 .. l + 0.32.
ONE_BAR = (0.75, 0.85)
TWO_LEVELS = (0.6, 2.4)
BETWEEN = (1.4, 1.6)
# Under the top of every bar (the means of y are about 50), and above it.
IN_BARS = (10.0, 20.0)
ABOVE_BARS = (80.0, 90.0)


@pytest.fixture
def bar_frame() -> pl.DataFrame:
    """Return random rows with two Facet column levels, four x levels, two colors, a filter column, missing x and colors, and y not finite."""
    rng = np.random.default_rng(654)
    y = rng.normal(50, 10, N)
    y[rng.choice(N, 30, replace=False)] = np.nan
    frame = pl.DataFrame(
        {
            "kind": rng.choice(KINDS, N),
            "y": y,
            "g": rng.choice(LEVELS, N),
            "color": rng.choice(COLORS, N),
            "keep": rng.random(N),
        }
    )
    blank = rng.choice(N, 80, replace=False)
    return frame.with_row_index("i").with_columns(
        pl.when(pl.col("i").is_in(blank[:40])).then(None).otherwise(pl.col("kind")).alias("kind"),
        pl.when(pl.col("i").is_in(blank[40:])).then(None).otherwise(pl.col("color")).alias("color"),
    ).drop("i")


def _bar_manifest(
    tmp_path: Path, frame: pl.DataFrame, points: bool, bar: BarSpec
) -> PlotManifest:
    """Draw the bar charts of y by kind with Facet column g, Color color and a local filter; return the result's manifest."""
    path = tmp_path / "bars.parquet"
    frame.write_parquet(path, row_group_size=700)
    spec = ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["kind"],
        y=["y"],
        color="color",
        row=None,
        col="g",
        width=600,
        height=300,
        hover=["kind", "y"],
        categorical=["kind"],
        points=points,
        bar=bar,
        filters=[Filter("keep", range=[0.0, 0.7])],
    )
    out = tmp_path / "plot"
    out.mkdir()
    run_plot(spec, out, lambda _: None)
    return PlotManifest.read(out)


def _bar_rows(
    frame: pl.DataFrame, manifest: PlotManifest, bars: list[tuple[int, int]]
) -> set[int]:
    """Return the row indices of the bars ``(level, series)`` of Facet column b: through the filter, with a color, a finite y and their x level and color."""
    kinds, colors = manifest.axis_levels["kind"], manifest.levels["color"]
    drawn = frame.with_row_index(INDEX).filter(
        pl.col("g") == "b", pl.col("keep") <= 0.7, pl.col("y").is_finite()
    )
    picked = pl.lit(False)
    for level, series in bars:
        picked = picked | ((pl.col("kind") == kinds[level]) & (pl.col("color") == colors[series]))
    return set(drawn.filter(picked)[INDEX].to_list())


def _bar_selected(
    manifest: PlotManifest, x_range: tuple[float, float], y_range: tuple[float, float]
) -> set[int]:
    """Return the rows a box on the panel of Facet column b selects."""
    selection = box_selection(manifest, _panel(manifest, "b"), x_range, y_range)
    return _selected(selection_spec(manifest, selection))


@pytest.mark.parametrize(
    ("x_range", "y_range", "bars"),
    [
        (ONE_BAR, IN_BARS, [(1, 0)]),
        (TWO_LEVELS, IN_BARS, [(1, 0), (1, 1), (2, 0), (2, 1)]),
        (ONE_BAR, ABOVE_BARS, [(1, 0)]),
        (BETWEEN, IN_BARS, []),
    ],
    ids=["one-bar", "two-levels", "above-the-bar", "between-bands"],
)
def test_a_box_on_bar_charts_alone_selects_the_rows_of_the_bars_it_overlaps(
    tmp_path: Path,
    bar_frame: pl.DataFrame,
    x_range: tuple[float, float],
    y_range: tuple[float, float],
    bars: list[tuple[int, int]],
) -> None:
    """Side by side, the box selects the rows of its cell whose bar (x level and series) its x range overlaps, whatever its y range: as many as the bars count."""
    manifest = _bar_manifest(tmp_path, bar_frame, False, BarSpec())
    rows = _bar_rows(bar_frame, manifest, bars)
    assert _bar_selected(manifest, x_range, y_range) == rows
    col = manifest.levels["col"].index("b")
    (pair,) = manifest.bars
    counted = sum(
        n for _, c, level, series, n, *_ in pair.values if c == col and (level, series) in bars
    )
    assert counted == len(rows)
    if bars:
        assert len(rows) > 0


def test_a_box_on_stacked_bars_selects_every_series_of_the_level(
    tmp_path: Path, bar_frame: pl.DataFrame
) -> None:
    """Stacked, a box over one series' slot overlaps the level's whole stack (its middle ± 0.32): every series of the level; between the stacks, none."""
    manifest = _bar_manifest(tmp_path, bar_frame, False, BarSpec("sum", "stack"))
    assert _bar_selected(manifest, ONE_BAR, ABOVE_BARS) == _bar_rows(
        bar_frame, manifest, [(1, 0), (1, 1)]
    )
    assert _bar_selected(manifest, (1.33, 1.67), IN_BARS) == set()


def test_a_box_on_points_over_bar_charts_selects_the_points_as_without_the_bars(
    tmp_path: Path, bar_frame: pl.DataFrame
) -> None:
    """With the points, a box above the bars selects the points in it, as the same box over the points alone of the same result."""
    manifest = _bar_manifest(tmp_path, bar_frame, True, BarSpec())
    selection = box_selection(manifest, _panel(manifest, "b"), ONE_BAR, ABOVE_BARS)
    spec = selection_spec(manifest, selection)
    found = _selected(spec)
    assert found == _selected(replace(spec, bar=None))
    assert found != _bar_rows(bar_frame, manifest, [(1, 0)])
