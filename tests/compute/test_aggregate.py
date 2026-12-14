"""Tests of the pixel-bin aggregation of overviews and views against a brute-force computation."""

from __future__ import annotations

import datetime as dt
from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from ddviz.compute import aggregate as aggregate_module
from ddviz.compute import plotscan
from ddviz.compute.aggregate import (
    COUNT,
    INDEX,
    KEY,
    Aggregation,
    aggregate,
)
from ddviz.compute.plotscan import range_query
from ddviz.shared.axisscale import NoPositiveValuesError
from ddviz.shared.scatter import (
    RANGE_EXCLUDED,
    BarSpec,
    Filter,
    FilteredLevelsError,
    Histogram,
    ScatterSpec,
    Selection,
    View,
)


def test_aggregate_matches_brute_force(
    scatter_spec: ScatterSpec, scatter_frame: pl.DataFrame
) -> None:
    """Counts, representative rows (largest index) and hover values match numpy."""
    agg = aggregate(scatter_spec)
    grid = agg.grid
    assert agg.levels == {
        "color": ["a", "b", "c"],
        "symbol": [None],
        "row": [None],
        "col": ["p", "q"],
    }
    assert (grid.n_panels, grid.n_series) == (2, 3)
    assert (grid.width, grid.height) == (
        agg.layout.panel_width,
        agg.layout.panel_height,
    )

    frame = scatter_frame.with_row_index(INDEX)
    valid = frame.filter(
        pl.col("x").is_finite(), pl.col("y").is_finite(), pl.col("color").is_not_null()
    )
    ((x0, x1),), ((y0, y1),) = agg.x_ranges, agg.y_ranges
    bx = np.clip(
        np.floor((valid["x"].to_numpy() - x0) * grid.width / (x1 - x0)),
        0,
        grid.width - 1,
    )
    by = np.clip(
        np.floor((valid["y"].to_numpy() - y0) * grid.height / (y1 - y0)),
        0,
        grid.height - 1,
    )
    series = valid["color"].replace_strict({"a": 0, "b": 1, "c": 2}).to_numpy()
    panel = valid["facet"].replace_strict({"p": 0, "q": 1}).to_numpy()
    keys = grid.pack(panel, series, by.astype(np.int64), bx.astype(np.int64))
    expected = (
        pl.DataFrame({KEY: keys, INDEX: valid[INDEX]})
        .group_by(KEY)
        .agg(pl.len().cast(pl.UInt32).alias(COUNT), pl.col(INDEX).max())
        .sort(KEY)
    )

    bins = agg.bins
    assert bins[KEY].to_list() == expected[KEY].to_list()
    assert bins[COUNT].cast(pl.UInt32).to_list() == expected[COUNT].to_list()
    assert (
        bins[INDEX].cast(pl.Int64).to_list() == expected[INDEX].cast(pl.Int64).to_list()
    )
    assert bins[COUNT].sum() == 2000
    rows = frame[bins[INDEX].to_list()]
    assert bins["label"].to_list() == rows["label"].to_list()
    assert bins["x"].to_list() == rows["x"].to_list()


def test_view_bins_only_the_rows_in_its_ranges(
    scatter_spec: ScatterSpec, scatter_frame: pl.DataFrame
) -> None:
    """A view keeps the overview's levels and bins exactly its ranges, leaving out other rows."""
    overview = aggregate(scatter_spec)
    view = replace(
        scatter_spec,
        view=View(
            x_ranges=[[-0.5, 1.0]], y_ranges=[[0.0, 2.0]], levels=overview.levels
        ),
    )
    agg = aggregate(view)
    assert agg.levels == overview.levels
    assert (agg.x_ranges, agg.y_ranges) == ([(-0.5, 1.0)], [(0.0, 2.0)])
    assert agg.grid == overview.grid

    frame = scatter_frame.with_row_index(INDEX)
    inside = frame.filter(
        pl.col("x").is_between(-0.5, 1.0),
        pl.col("y").is_between(0.0, 2.0),
        pl.col("color").is_not_null(),
    )
    grid = agg.grid
    bx = np.clip(
        np.floor((inside["x"].to_numpy() + 0.5) * grid.width / 1.5), 0, grid.width - 1
    )
    by = np.clip(
        np.floor(inside["y"].to_numpy() * grid.height / 2.0), 0, grid.height - 1
    )
    series = inside["color"].replace_strict({"a": 0, "b": 1, "c": 2}).to_numpy()
    panel = inside["facet"].replace_strict({"p": 0, "q": 1}).to_numpy()
    keys = grid.pack(panel, series, by.astype(np.int64), bx.astype(np.int64))
    assert sorted(set(keys.tolist())) == agg.bins[KEY].to_list()
    assert agg.bins[COUNT].sum() == inside.height
    assert 0 < inside.height < 2000


def test_a_role_with_too_many_levels_is_refused(scatter_spec: ScatterSpec) -> None:
    """A numeric column on color has a level per row and is refused before binning, with its levels over every row or of the filter."""
    with pytest.raises(ValueError, match="Too many levels to draw"):
        aggregate(replace(scatter_spec, color="x", keep_unfiltered_color_levels=True))
    with pytest.raises(FilteredLevelsError):
        aggregate(replace(scatter_spec, color="x"))


def test_the_level_limit_comes_from_the_spec(scatter_spec: ScatterSpec) -> None:
    """``max_levels`` refuses a color column with more levels and lets one with as many through."""
    assert aggregate(replace(scatter_spec, max_levels=3)).grid.n_series == 3
    spec = ScatterSpec.from_dict(
        replace(
            scatter_spec, max_levels=2, keep_unfiltered_color_levels=True
        ).to_dict()
    )
    with pytest.raises(
        ValueError, match=r"\(color has 3 levels; the limit of Color, Symbol, Group, and Wrap is 2\)"
    ):
        aggregate(spec)


def _axis_spec(scatter_spec: ScatterSpec, **changes: object) -> ScatterSpec:
    """Return the spec with the 3-level ``color`` column on a categorical x, without color and facets."""
    return replace(
        scatter_spec,
        **{"x": ["color"], "color": None, "col": None, "categorical": ["color"], **changes},
    )


@pytest.mark.parametrize("limit", [2, 3, 4])
def test_the_axis_level_limit_is_its_own(
    scatter_spec: ScatterSpec, limit: int
) -> None:
    """``max_axis_levels`` refuses a categorical x past it (3 levels against 2, 3 and 4); ``max_levels`` does not bind the axis."""
    spec = ScatterSpec.from_dict(
        _axis_spec(scatter_spec, max_levels=1, max_axis_levels=limit).to_dict()
    )
    if limit < 3:
        with pytest.raises(
            ValueError,
            match=rf"\(color has 3 levels; the limit of categorical X and Y axes is {limit}\)\. "
            "Narrow the levels with a filter, or use another column",
        ):
            aggregate(spec)
    else:
        assert aggregate(spec).levels["color"] == [None]


def test_the_axis_level_limit_binds_a_categorical_y(tmp_path: Path) -> None:
    """A categorical y column is refused past ``max_axis_levels`` as an x is."""
    path = tmp_path / "d.parquet"
    pl.DataFrame({"x": [0.0, 1.0, 2.0], "g": ["a", "b", "c"]}).write_parquet(path)
    spec = ScatterSpec(
        files={"x": [str(path)], "g": [str(path)]},
        x=["x"],
        y=["g"],
        color=None,
        row=None,
        col=None,
        width=100,
        height=100,
        hover=["x", "g"],
        categorical=["g"],
        max_axis_levels=2,
    )
    with pytest.raises(ValueError, match="g has 3 levels; the limit of categorical X and Y axes is 2"):
        aggregate(spec)
    assert aggregate(replace(spec, max_axis_levels=3)).axis_levels == {"g": ["a", "b", "c"]}


def test_a_column_on_an_axis_and_color_meets_both_limits(
    scatter_spec: ScatterSpec,
) -> None:
    """The same column on x and color is refused by the lower limit of its roles, either one."""
    both = _axis_spec(scatter_spec, color="color", keep_unfiltered_color_levels=True)
    assert aggregate(replace(both, max_levels=3, max_axis_levels=3)).grid.n_series == 3
    with pytest.raises(ValueError, match="the limit of Color, Symbol, Group, and Wrap is 2"):
        aggregate(replace(both, max_levels=2, max_axis_levels=1_000_000))
    with pytest.raises(ValueError, match="the limit of categorical X and Y axes is 2"):
        aggregate(replace(both, max_levels=100, max_axis_levels=2))


def test_the_series_limit_stays_100_beside_a_million_axis_levels() -> None:
    """The defaults: 100 levels for color and the other series and panel roles, a million for a categorical x or y."""
    assert ScatterSpec.__dataclass_fields__["max_levels"].default == 100
    assert ScatterSpec.__dataclass_fields__["max_axis_levels"].default == 1_000_000


def test_each_pair_of_axis_columns_is_a_panel(tmp_path: Path) -> None:
    """Every pair of an x and a y column bins the rows that have both, in its own panel and ranges."""
    rng = np.random.default_rng(1)
    n = 3000
    frame = pl.DataFrame(
        {
            "x1": rng.normal(0, 1, n),
            "x2": rng.normal(10, 5, n),
            "y1": rng.normal(-3, 1, n),
            "y2": rng.normal(100, 20, n),
            "facet": rng.choice(["p", "q"], n),
        }
    )
    # The columns are sparse: each misses a different part of the rows.
    frame = frame.with_columns(
        pl.when(pl.int_range(n) % 3 == 0)
        .then(None)
        .otherwise(pl.col("x2"))
        .alias("x2"),
        pl.when(pl.int_range(n) % 4 == 1)
        .then(None)
        .otherwise(pl.col("y1"))
        .alias("y1"),
    )
    path = tmp_path / "pairs.parquet"
    frame.write_parquet(path)
    spec = ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["x1", "x2"],
        y=["y1", "y2"],
        color=None,
        row=None,
        col="facet",
        width=600,
        height=500,
        hover=list(frame.columns),
    )
    agg = aggregate(spec)
    axes = agg.axes
    assert (axes.nrow, axes.ncol, axes.nx, axes.ny) == (1, 2, 2, 2)
    assert (agg.layout.nrow, agg.layout.ncol) == (2, 4)
    grid = agg.grid
    assert grid.n_panels == 8

    indexed = frame.with_row_index(INDEX)
    keys = []
    for yj, y_col in enumerate(spec.y):
        for xi, x_col in enumerate(spec.x):
            (x0, x1), (y0, y1) = agg.x_ranges[xi], agg.y_ranges[yj]
            assert x0 < frame[x_col].min() and frame[x_col].max() < x1
            rows = indexed.filter(
                pl.col(x_col).is_not_null(), pl.col(y_col).is_not_null()
            )
            bx = np.clip(
                np.floor((rows[x_col].to_numpy() - x0) * grid.width / (x1 - x0)),
                0,
                grid.width - 1,
            ).astype(np.int64)
            by = np.clip(
                np.floor((rows[y_col].to_numpy() - y0) * grid.height / (y1 - y0)),
                0,
                grid.height - 1,
            ).astype(np.int64)
            col = rows["facet"].replace_strict({"p": 0, "q": 1}).to_numpy()
            panel = axes.panel(0, col, xi, yj)
            keys.append(
                pl.DataFrame(
                    {
                        KEY: grid.pack(panel, 0, by, bx),
                        INDEX: rows[INDEX].cast(pl.Int64),
                    }
                )
            )
    expected = (
        pl.concat(keys)
        .group_by(KEY)
        .agg(pl.len().cast(pl.UInt32).alias(COUNT), pl.col(INDEX).max())
        .sort(KEY)
    )
    bins = agg.bins
    assert bins[KEY].to_list() == expected[KEY].to_list()
    assert bins[COUNT].cast(pl.UInt32).to_list() == expected[COUNT].to_list()
    assert bins[INDEX].cast(pl.Int64).to_list() == expected[INDEX].to_list()
    rows = indexed[bins[INDEX].to_list()]
    assert bins["y2"].to_list() == rows["y2"].to_list()

    # A view keeps the panels and bins each pair over its own columns' ranges.
    view = replace(
        spec,
        view=View(
            x_ranges=[[-1.0, 1.0], [5.0, 15.0]],
            y_ranges=[[-4.0, -2.0], [80.0, 120.0]],
            levels=agg.levels,
        ),
    )
    zoomed = aggregate(view)
    assert zoomed.axes == axes
    panels, *_ = zoomed.grid.unpack(zoomed.bins[KEY].to_numpy())
    for p in np.unique(panels):
        xi, yj = axes.axes(int(p))
        lo, hi = view.view.x_ranges[xi]
        values = indexed[zoomed.bins.filter(pl.Series(panels == p))[INDEX].to_list()]
        assert values[spec.x[xi]].is_between(lo, hi).all()


def test_selection_bins_the_selected_rows_in_every_panel(tmp_path: Path) -> None:
    """A box on the x1 x y panel of facet p selects rows that every pair's panels highlight."""
    rng = np.random.default_rng(2)
    n = 3000
    frame = pl.DataFrame(
        {
            "x1": rng.normal(0, 1, n),
            "x2": rng.normal(10, 5, n),
            "y": rng.normal(0, 1, n),
            "color": rng.choice(["a", "b"], n),
            "facet": rng.choice(["p", "q"], n),
        }
    ).with_columns(
        pl.when(pl.int_range(n) % 3 == 0).then(None).otherwise(pl.col("x2")).alias("x2")
    )
    path = tmp_path / "sel.parquet"
    frame.write_parquet(path)
    spec = ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["x1", "x2"],
        y=["y"],
        color="color",
        row=None,
        col="facet",
        width=600,
        height=400,
        hover=list(frame.columns),
    )
    overview = aggregate(spec)
    selected = replace(
        spec,
        view=View(
            x_ranges=[list(r) for r in overview.x_ranges],
            y_ranges=[list(r) for r in overview.y_ranges],
            levels=overview.levels,
        ),
        selection=Selection(
            x="x1", y="y", x_range=[-0.5, 1.0], y_range=[0.0, 2.0], col="p"
        ),
    )
    agg = aggregate(selected, selection_only=True)
    assert agg.bins is None
    assert agg.grid == overview.grid

    rows = frame.with_row_index(INDEX).filter(
        pl.col("x1").is_between(-0.5, 1.0),
        pl.col("y").is_between(0.0, 2.0),
        pl.col("facet") == "p",
    )
    assert agg.selected_rows == rows.height
    # The selected rows in every panel: the x2 panel shows those with an x2.
    grid, axes = agg.grid, agg.axes
    keys = []
    for xi, x_col in enumerate(spec.x):
        shown = rows.filter(pl.col(x_col).is_not_null())
        (x0, x1), (y0, y1) = agg.x_ranges[xi], agg.y_ranges[0]
        bx = np.clip(
            np.floor((shown[x_col].to_numpy() - x0) * grid.width / (x1 - x0)),
            0,
            grid.width - 1,
        ).astype(np.int64)
        by = np.clip(
            np.floor((shown["y"].to_numpy() - y0) * grid.height / (y1 - y0)),
            0,
            grid.height - 1,
        ).astype(np.int64)
        series = shown["color"].replace_strict({"a": 0, "b": 1}).to_numpy()
        keys.append(grid.pack(axes.panel(0, 0, xi, 0), series, by, bx))
    expected = np.unique(np.concatenate(keys))
    assert agg.selected[KEY].to_list() == expected.tolist()
    panels, *_ = grid.unpack(agg.selected[KEY].to_numpy())
    assert set(panels.tolist()) == {axes.panel(0, 0, 0, 0), axes.panel(0, 0, 1, 0)}


def test_wrapped_levels_are_panels_in_rows(
    scatter_spec: ScatterSpec, scatter_frame: pl.DataFrame
) -> None:
    """Each wrapped level is the panel of its index, two to a row."""
    wrapped = replace(scatter_spec, col="color", wrap=True, wrap_cols=2)
    agg = aggregate(wrapped)
    assert agg.levels["col"] == ["a", "b", "c"]
    assert (agg.axes.nrow, agg.axes.ncol, agg.axes.panels) == (2, 2, 3)
    assert (agg.layout.nrow, agg.layout.ncol) == (2, 2)
    assert agg.grid.n_panels == 4
    panels, *_ = agg.grid.unpack(agg.bins[KEY].to_numpy())
    levels = scatter_frame[agg.bins[INDEX].to_list()]["color"].to_list()
    assert [agg.levels["col"][p] for p in panels] == levels
    assert sorted(set(panels.tolist())) == [0, 1, 2]


def test_levels_are_in_natural_order(tmp_path: Path) -> None:
    """Color, symbol and facet levels compare numbers by value (``2_`` before ``10_``), nulls left out."""
    n = 600
    names = ["10_", "1_", "2_", None]
    frame = pl.DataFrame(
        {
            "x": np.linspace(0, 1, n),
            "y": np.linspace(1, 2, n),
            "g": [names[i % 4] for i in range(n)],
            "h": [["b10", "B2", "a"][i % 3] for i in range(n)],
        }
    )
    path = tmp_path / "levels.parquet"
    frame.write_parquet(path)
    spec = ScatterSpec(
        files={c: [str(path)] for c in ["x", "y", "g", "h"]},
        x=["x"],
        y=["y"],
        color="g",
        symbol="h",
        row="h",
        col="g",
        width=400,
        height=300,
        hover=["x", "y"],
    )
    levels = aggregate(spec).levels
    assert levels["color"] == levels["col"] == ["1_", "2_", "10_"]
    assert levels["symbol"] == levels["row"] == ["a", "B2", "b10"]


def _sliced_and_whole(
    spec: ScatterSpec, monkeypatch: pytest.MonkeyPatch, selection_only: bool = False
) -> tuple[Aggregation, Aggregation]:
    """Return the aggregation of `spec` 7 rows at a time and in one pass."""
    monkeypatch.setattr(aggregate_module, "ROWS_PER_PASS", 7)
    sliced = aggregate(spec, selection_only=selection_only)
    monkeypatch.setattr(aggregate_module, "ROWS_PER_PASS", 2**32 - 1)
    whole = aggregate(spec, selection_only=selection_only)
    return sliced, whole


def test_bins_in_slices_match_one_pass(
    scatter_spec: ScatterSpec, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Binning a few rows at a time gives the keys, counts and representative rows of one pass."""
    sliced, whole = _sliced_and_whole(scatter_spec, monkeypatch)
    assert sliced.bins.equals(whole.bins)
    # Few values: the rows of a bin fall in many slices.
    path = tmp_path / "few.parquet"
    i = pl.int_range(100, eager=True)
    pl.DataFrame(
        {"x": (i % 5).cast(pl.Float32), "y": (i % 3).cast(pl.Float32)}
    ).write_parquet(path)
    spec = replace(
        scatter_spec,
        files={"x": [str(path)], "y": [str(path)]},
        color=None,
        col=None,
        hover=["x", "y"],
    )
    sliced, whole = _sliced_and_whole(spec, monkeypatch)
    assert sliced.bins.equals(whole.bins)
    assert sliced.bins[COUNT].dtype == pl.UInt32
    # i mod 15 picks the bin: 10 bins of 7 rows and 5 of 6, each over many slices.
    assert sorted(sliced.bins[COUNT].to_list()) == [6] * 5 + [7] * 10
    assert sliced.bins[INDEX].max() == 99


def test_outliers_in_slices_match_one_pass(
    scatter_spec: ScatterSpec, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A pair drawing only the outliers of its box plots bins the same rows in slices."""
    spec = replace(
        scatter_spec,
        x=["facet"],
        col=None,
        categorical=["facet"],
        hover=["facet", "y", "label"],
        points=False,
        box=True,
    )
    sliced, whole = _sliced_and_whole(spec, monkeypatch)
    assert sliced.bins.height > 0
    assert sliced.bins.equals(whole.bins)


def test_selection_in_slices_matches_one_pass(
    scatter_spec: ScatterSpec, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The bins of a selection are the same in slices and in one pass."""
    overview = aggregate(scatter_spec)
    spec = replace(
        scatter_spec,
        view=View(
            x_ranges=[list(r) for r in overview.x_ranges],
            y_ranges=[list(r) for r in overview.y_ranges],
            levels=overview.levels,
        ),
        selection=Selection(
            x="x", y="y", x_range=list(overview.x_ranges[0]), y_range=[-1.0, 1.0]
        ),
    )
    sliced, whole = _sliced_and_whole(spec, monkeypatch, selection_only=True)
    assert sliced.selected.height > 0
    assert sliced.selected.equals(whole.selected)
    assert sliced.selected_rows == whole.selected_rows


# 100 rows, each in a bin of its own: 14 slices of 7 rows and a last one of
# 2. h is null in every 9th row; s is null in every 11th, and not ASCII.
ROWS = pl.DataFrame(
    {
        "x": [float(i) for i in range(100)],
        "y": [float(i % 3) for i in range(100)],
        "h": [None if i % 9 == 0 else (i - 50) / 4 for i in range(100)],
        "s": [None if i % 11 == 0 else f"行{i}-é-😀" for i in range(100)],
    }
)


def _rows_spec(tmp_path: Path, **fields: object) -> ScatterSpec:
    """Return a spec of x × y over `ROWS`, written in row groups of 10, hovering every column."""
    path = tmp_path / "rows.parquet"
    ROWS.write_parquet(path, row_group_size=10)
    return ScatterSpec(
        **{
            "files": {c: [str(path)] for c in ROWS.columns},
            "x": ["x"],
            "y": ["y"],
            "color": None,
            "row": None,
            "col": None,
            "width": 400,
            "height": 300,
            "hover": ["x", "y", "h", "s"],
            **fields,
        }
    )


def _of_rows(found: pl.DataFrame, columns: list[str]) -> pl.DataFrame:
    """Return the rows of `ROWS` at the row index of `found`, in its order."""
    indexed = ROWS.with_row_index(INDEX).with_columns(pl.col(INDEX).cast(found[INDEX].dtype))
    return found.select(INDEX).join(indexed, on=INDEX, how="left", maintain_order="left").select(INDEX, *columns)


def test_the_hover_values_read_in_slices_are_those_of_the_representative_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read 7 rows at a time, each bin holds the values of its own row, on and across the slices' boundaries and in the last short slice."""
    monkeypatch.setattr(aggregate_module, "ROWS_PER_PASS", 7)
    bins = aggregate(_rows_spec(tmp_path)).bins
    assert sorted(bins[INDEX].to_list()) == list(range(100))
    columns = ["x", "y", "h", "s"]
    assert bins.select(INDEX, *columns).equals(_of_rows(bins, columns))


def test_the_selected_colors_read_in_slices_are_those_of_their_rows(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Read 7 rows at a time, each selected bin of a gradient holds the color of its own row; the rows of a null color are left out."""
    spec = _rows_spec(tmp_path, color="h", gradient=True)
    overview = aggregate(spec)
    spec = replace(
        spec,
        view=View(
            x_ranges=[list(r) for r in overview.x_ranges],
            y_ranges=[list(r) for r in overview.y_ranges],
            levels=overview.levels,
            color_range=list(overview.color_range),
        ),
        selection=Selection(
            x="x",
            y="y",
            x_range=list(overview.x_ranges[0]),
            y_range=list(overview.y_ranges[0]),
        ),
    )
    monkeypatch.setattr(aggregate_module, "ROWS_PER_PASS", 7)
    selected = aggregate(spec, selection_only=True).selected
    kept = [i for i in range(100) if i % 9]
    assert sorted(selected[INDEX].to_list()) == kept
    assert selected.select(INDEX, "h").equals(_of_rows(selected, ["h"]))


def test_range_skips_nan_inf_and_null(tmp_path: Path) -> None:
    """The range of a column is that of its finite values; one without any has none."""
    path = tmp_path / "r.parquet"
    pl.DataFrame(
        {
            "v": [3.0, float("nan"), None, float("inf"), -2.5, float("-inf")],
            "nan": [float("nan")] * 6,
        }
    ).write_parquet(path)
    spec = ScatterSpec(
        files={"v": [str(path)], "nan": [str(path)]},
        x=["v"],
        y=["nan"],
        color=None,
        row=None,
        col=None,
        width=100,
        height=100,
        hover=[],
    )
    assert range_query(spec, "v").collect().row(0) == (-2.5, 3.0)
    assert range_query(spec, "nan").collect().row(0) == (None, None)


def _auto_spec(tmp_path: Path, frame: pl.DataFrame, **fields: object) -> ScatterSpec:
    """Return a spec of x × y over a frame written to a file, with no roles."""
    path = tmp_path / "auto.parquet"
    frame.write_parquet(path)
    return ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        **{
            "x": ["x"],
            "y": ["y"],
            "color": None,
            "row": None,
            "col": None,
            "width": 100,
            "height": 100,
            "hover": ["x"],
            **fields,
        },
    )


STEPS = pl.DataFrame(
    {
        "x": [0.0, 10.0, 20.0, 30.0],
        "y": [1.0, 2.0, 3.0, 4.0],
        "g": ["a", "a", "b", "b"],
    }
)


def test_the_overview_spans_the_rows_of_the_filter(tmp_path: Path) -> None:
    """An x of 0 to 30 filtered to 10..20 spans 10 to 20 with its 2% margin; the y of those rows too."""
    spec = _auto_spec(tmp_path, STEPS, filters=[Filter("x", range=[10.0, 20.0])])
    agg = aggregate(spec)
    assert agg.x_ranges == agg.x_auto == [pytest.approx((9.8, 20.2))]
    assert agg.y_ranges == agg.y_auto == [pytest.approx((1.98, 3.02))]
    assert agg.bins[COUNT].sum() == 2


def test_the_filters_and_their_removal_set_the_automatic_ranges(
    tmp_path: Path,
) -> None:
    """Filters meet all together; without them the ranges are those of every row."""
    spec = _auto_spec(
        tmp_path,
        STEPS,
        filters=[Filter("x", range=[0.0, 20.0]), Filter("g", levels=["a"])],
    )
    agg = aggregate(spec)
    assert agg.x_auto == [pytest.approx((-0.2, 10.2))]
    assert agg.y_auto == [pytest.approx((0.98, 2.02))]
    whole = aggregate(replace(spec, filters=[]))
    assert whole.x_auto == whole.x_ranges == [pytest.approx((-0.6, 30.6))]


def test_a_constant_and_invalid_values_under_the_filter(tmp_path: Path) -> None:
    """A single value spans a unit range; null, NaN and ±inf take no part."""
    frame = pl.DataFrame(
        {
            "x": [5.0, None, float("nan"), float("inf"), float("-inf"), 100.0],
            "y": [1.0, 2.0, 3.0, 4.0, 5.0, 6.0],
        }
    )
    spec = _auto_spec(tmp_path, frame, filters=[Filter("y", range=[1.0, 5.0])])
    assert aggregate(spec).x_auto == [pytest.approx((4.5, 5.5))]


def test_a_missing_other_axis_or_color_does_not_narrow_an_axis(
    tmp_path: Path,
) -> None:
    """Rows not drawn for a null y or color still count in the range of x."""
    frame = pl.DataFrame(
        {
            "x": [0.0, 10.0, 20.0, 30.0],
            "y": [1.0, None, 3.0, float("nan")],
            "c": ["a", "b", None, "a"],
            "f": [1.0, 1.0, 1.0, 2.0],
        }
    )
    spec = _auto_spec(
        tmp_path, frame, color="c", filters=[Filter("f", range=[1.0, 1.0])]
    )
    agg = aggregate(spec)
    assert agg.x_auto == [pytest.approx((-0.4, 20.4))]
    assert agg.y_auto == [pytest.approx((0.96, 3.04))]
    # Only the row with a y and a color is drawn.
    assert agg.bins[COUNT].sum() == 1


def test_an_axis_the_filter_leaves_empty_takes_every_row(tmp_path: Path) -> None:
    """Only the axis without a value under the filter falls back to every row."""
    frame = pl.DataFrame({"x": [0.0, 10.0, 20.0], "y": [None, None, 5.0]})
    spec = _auto_spec(tmp_path, frame, filters=[Filter("x", range=[0.0, 10.0])])
    agg = aggregate(spec)
    assert agg.x_auto == [pytest.approx((-0.2, 10.2))]
    # y has no value in the rows kept: that of every row (one value).
    assert agg.y_auto == [pytest.approx((4.5, 5.5))]
    assert agg.bins[COUNT].sum() == 0
    none = aggregate(replace(spec, filters=[Filter("x", range=[50.0, 60.0])]))
    assert none.x_auto == [pytest.approx((-0.4, 20.4))]
    # A column without any value at all spans the unit range.
    blank = pl.DataFrame({"x": [1.0, 2.0], "y": [None, float("nan")]})
    empty = aggregate(
        _auto_spec(tmp_path, blank, filters=[Filter("x", range=[1.0, 1.0])])
    )
    assert empty.y_auto == [(0.0, 1.0)]


# 3,000 rows of 4 levels in turn, so that every part of the file holds the
# levels a filter leaves out beside those it keeps.
LEVELS = pl.DataFrame(
    {
        "x": [["a", "b", "c", "d"][i % 4] for i in range(3000)],
        "y": np.random.default_rng(724).normal(10.0, 2.0, 3000),
    }
)


def _kept_level(tmp_path: Path, **fields: object) -> tuple[Aggregation, pl.Series]:
    """Aggregate a categorical x filtered to level b without the points; return the result and the y of the rows of b."""
    spec = _auto_spec(
        tmp_path,
        LEVELS,
        categorical=["x"],
        points=False,
        filters=[Filter("x", levels=["b"])],
        **fields,
    )
    return aggregate(spec), LEVELS.filter(pl.col("x") == "b")["y"]


def test_bars_of_a_filtered_categorical_x_hold_the_rows_kept(tmp_path: Path) -> None:
    """The one bar is that of b, its mean over b's rows: the rows the filter leaves out fail no query (Issue #724)."""
    agg, kept = _kept_level(tmp_path, bar=BarSpec())
    assert agg.axis_levels["x"] == ["b"]
    [[row, col, level, series, n, value, low, high]] = agg.bars[0].values
    assert (row, col, level, series, n) == (0, 0, 0, 0, 750)
    assert value == pytest.approx(float(np.mean(kept.to_numpy())))
    assert (low, high) == (None, None)


def test_boxes_of_a_filtered_categorical_x_hold_the_rows_kept(tmp_path: Path) -> None:
    """The one box is that of b, its median over b's rows (Issue #724)."""
    agg, kept = _kept_level(tmp_path, box=True)
    [box] = agg.boxes[0].stats
    assert box[:5] == [0, 0, 0, 0, 750]
    assert box[7] == pytest.approx(float(np.median(kept.to_numpy())))


def test_lines_of_a_filtered_categorical_x_bin_the_rows_kept(tmp_path: Path) -> None:
    """The lines' pair bins b's rows alone (Issue #724)."""
    agg, _ = _kept_level(tmp_path, line_width=1)
    assert agg.lines is not None
    assert agg.bins[COUNT].sum() == 750


def test_hists_of_a_filtered_categorical_x_count_the_rows_kept(tmp_path: Path) -> None:
    """The histogram of y counts b's rows alone (Issue #724)."""
    agg, _ = _kept_level(tmp_path, hist=Histogram("y"))
    [[row, col, level, counts]] = agg.hists[0].counts
    assert (row, col, level) == (0, 0, 0)
    assert sum(counts) == 750


def test_a_log_axis_spans_the_positive_values_of_the_filter(tmp_path: Path) -> None:
    """A log axis spans the exponents of the filter's positive values, or of every row's when it has none."""
    frame = pl.DataFrame({"x": [-5.0, 1.0, 10.0, 1000.0], "y": [1.0, 2.0, 3.0, 4.0]})
    spec = _auto_spec(
        tmp_path, frame, log_x=["x"], filters=[Filter("y", range=[1.0, 3.0])]
    )
    agg = aggregate(spec)
    assert agg.x_ranges == agg.x_auto == [pytest.approx((-0.02, 1.02))]
    assert agg.nonpositive == [("x", "x")]
    empty = aggregate(replace(spec, filters=[Filter("y", range=[1.0, 1.0])]))
    # No positive value under the filter: those of every row, no row drawn,
    # still on a log axis.
    assert empty.x_auto == [pytest.approx((-0.06, 3.06))]
    assert empty.bins[COUNT].sum() == 0


def test_a_log_axis_without_positive_values_at_all_is_refused(
    tmp_path: Path,
) -> None:
    """A column with no positive value among every row is refused, filter or not."""
    frame = pl.DataFrame({"x": [-5.0, 0.0], "y": [1.0, 2.0]})
    spec = _auto_spec(
        tmp_path, frame, log_x=["x"], filters=[Filter("y", range=[1.0, 1.0])]
    )
    with pytest.raises(NoPositiveValuesError):
        aggregate(spec)


def test_temporal_axes_span_the_rows_of_the_filter(tmp_path: Path) -> None:
    """Datetime, date, time and duration axes span their filtered values in their units, the filter's ends included."""
    start = dt.datetime(2026, 11, 1, tzinfo=dt.UTC)
    frame = pl.DataFrame(
        {
            "at": [start + dt.timedelta(hours=h) for h in range(4)],
            "day": [dt.date(2026, 11, 1 + d) for d in range(4)],
            "clock": [dt.time(h, 0) for h in range(4)],
            "took": [dt.timedelta(seconds=s) for s in (0, 10, 20, 30)],
            "y": [1.0, 2.0, 3.0, 4.0],
        }
    )
    hour = 3_600_000.0
    day = 86_400_000.0
    first = start.timestamp() * 1000
    # The 2nd and 3rd rows, by the ends of the datetime filter.
    filters = [Filter("at", range=[first + hour, first + 2 * hour])]
    spec = _auto_spec(
        tmp_path,
        frame,
        x=["at", "day", "clock"],
        y=["took"],
        hover=["y"],
        filters=filters,
    )
    agg = aggregate(spec)
    second_day = dt.datetime(2026, 11, 2, tzinfo=dt.UTC).timestamp() * 1000
    assert agg.x_auto == [
        pytest.approx((first + 0.98 * hour, first + 2.02 * hour)),
        pytest.approx((second_day - 0.02 * day, second_day + 1.02 * day)),
        pytest.approx((0.98 * hour, 2.02 * hour)),
    ]
    # A duration is in seconds, as on its axis.
    assert agg.y_auto == [pytest.approx((9.8, 20.2))]


def _view(agg: Aggregation, **fields: object) -> View:
    """Return the view of a result's levels over the given ranges."""
    return View(
        **{
            "x_ranges": [list(r) for r in agg.x_ranges],
            "y_ranges": [list(r) for r in agg.y_ranges],
            "levels": agg.all_levels,
            "axis_levels": agg.axis_levels,
            **fields,
        }
    )


def test_a_view_finds_the_automatic_ranges_of_its_filter_unless_known(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A view of another filter finds its automatic ranges, once; one that knows them, or fills a range from them, does not."""
    spec = _auto_spec(tmp_path, STEPS)
    overview = aggregate(spec)
    calls = []
    found = plotscan.found_ranges

    def counted(*args: object, **kwargs: object) -> object:
        calls.append(args[1])
        return found(*args, **kwargs)

    monkeypatch.setattr(plotscan, "found_ranges", counted)
    filtered = replace(
        spec,
        filters=[Filter("x", range=[10.0, 20.0])],
        view=_view(overview, x_ranges=[[0.0, 5.0]], y_ranges=[None]),
    )
    stages = []
    agg = aggregate(filtered, stages.append)
    assert "ranges" in stages
    assert calls == [["x", "y"]]
    # The view keeps its x, and its y is the automatic one of the filter.
    assert agg.x_ranges == [(0.0, 5.0)]
    assert agg.x_auto == [pytest.approx((9.8, 20.2))]
    assert agg.y_ranges == agg.y_auto == [pytest.approx((1.98, 3.02))]
    calls.clear()
    known = replace(
        filtered,
        view=replace(
            filtered.view,
            x_auto=[list(r) for r in agg.x_auto],
            y_auto=[list(r) for r in agg.y_auto],
        ),
    )
    stages.clear()
    again = aggregate(known, stages.append)
    assert calls == []
    assert "ranges" not in stages
    assert again.y_ranges == agg.y_ranges
    assert again.bins[COUNT].sum() == agg.bins[COUNT].sum()


def test_the_overview_scans_the_ranges_only_with_a_filter_or_rows_left_out(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Without a filter and rows left out (`ScatterSpec.range_exclude` None), the overview takes the ranges of the levels' pass; with rows left out, it reads them once (Issue #493)."""
    frame = STEPS.with_columns(
        pl.Series(RANGE_EXCLUDED, ["included", "included", "included", "excluded"])
    )
    spec = _auto_spec(tmp_path, frame)
    calls = []
    found = plotscan.found_ranges

    def counted(*args: object, **kwargs: object) -> object:
        calls.append((args[1], args[2]))
        return found(*args, **kwargs)

    monkeypatch.setattr(plotscan, "found_ranges", counted)
    stages = []
    whole = aggregate(spec, stages.append)
    assert calls == []
    assert "ranges" not in stages
    assert whole.y_auto == [pytest.approx((0.94, 4.06))]
    excluded = aggregate(replace(spec, range_exclude=RANGE_EXCLUDED), stages.append)
    assert calls == [(["x", "y"], "range")]
    assert "ranges" in stages
    assert excluded.y_auto == [pytest.approx((0.96, 3.04))]
