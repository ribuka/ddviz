"""A box on the histograms of x alone selects the rows whose x is in its x range, and counts them in the result's bins (Issue #461)."""

from __future__ import annotations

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
from ddviz.shared.scatter import HIST_AXIS, Filter, Histogram, ScatterSpec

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
