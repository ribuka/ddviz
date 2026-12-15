"""Tests of the box plots: exact quartiles, whiskers, the outliers drawn as points and the selection without points."""

from __future__ import annotations

import struct
import zlib
from dataclasses import replace
from pathlib import Path

import numpy as np
import polars as pl
import pytest

from ddviz.compute import boxes
from ddviz.compute.aggregate import COUNT, INDEX, OUTLIER, aggregate
from ddviz.compute.boxes import GROUP, VALUE, BoxGroups, box_stats
from ddviz.compute.selection import selection_filter
from ddviz.compute.tasks.plot import run_plot
from ddviz.shared.manifest import IMAGES, PlotManifest
from ddviz.shared.scatter import Filter, ScatterSpec, Selection, View


def _expected(values: np.ndarray) -> list[float]:
    """Return ``[n, low, q1, median, q3, high, outliers, min, max, mean]`` of `values` worked out in numpy: the outliers are the values beyond the fences of 1.5 interquartile ranges."""
    q1, median, q3 = np.percentile(values, [25, 50, 75])
    iqr = q3 - q1
    kept = (values >= q1 - 1.5 * iqr) & (values <= q3 + 1.5 * iqr)
    inside = values[kept]
    return [
        len(values),
        inside.min(),
        q1,
        median,
        q3,
        inside.max(),
        int((~kept).sum()),
        values.min(),
        values.max(),
        values.mean(),
    ]


def _groups(n: int, seed: int = 0) -> tuple[np.ndarray, np.ndarray]:
    """Return groups and values: normal, a few far outliers, and many rows of one value."""
    rng = np.random.default_rng(seed)
    group = rng.integers(0, 4, n)
    value = rng.normal(size=n)
    value[:20] = 1e9
    value[100 : n // 3] = 0.25
    # A group whose rows all have one value.
    group[-50:] = 4
    value[-50:] = 7.0
    return group, value


@pytest.mark.parametrize("cell_rows", [boxes.CELL_ROWS, 5])
def test_box_stats_match_numpy(monkeypatch: pytest.MonkeyPatch, cell_rows: int) -> None:
    """The quartiles are exact, also when a group's values gather in one cell and its cells are cut again."""
    monkeypatch.setattr(boxes, "CELL_ROWS", cell_rows)
    group, value = _groups(5000)
    frame = pl.DataFrame({GROUP: group, VALUE: value}).lazy()
    stats = box_stats(frame)
    assert sorted(stats) == [0, 1, 2, 3, 4]
    for g, found in stats.items():
        assert found == pytest.approx(_expected(value[group == g]), rel=1e-12)
    assert stats[4] == [50, 7.0, 7.0, 7.0, 7.0, 7.0, 0, 7.0, 7.0, 7.0]
    # The 20 rows of 1e9 are outliers of their groups.
    assert sum(found[6] for found in stats.values()) >= 20


def test_box_stats_match_numpy_after_cutting_twice(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A column of normal values, 3 in 10 of them one value and one far outlier, cuts its cells at least twice and keeps numpy's values."""
    monkeypatch.setattr(boxes, "CELL_ROWS", 1000)
    cuts = []
    cut = boxes._Regions.cut

    def counted(self: boxes._Regions, cells: dict) -> boxes._Regions:
        cuts.append(len(cells))
        return cut(self, cells)

    monkeypatch.setattr(boxes._Regions, "cut", counted)
    n = 1_000_000
    rng = np.random.default_rng(388)
    group = rng.integers(0, 3, n)
    value = rng.standard_normal(n)
    value[rng.choice(n, size=n * 3 // 10, replace=False)] = 1.0
    value[rng.integers(n)] = 1e9
    stats = box_stats(pl.DataFrame({GROUP: group, VALUE: value}).lazy())
    assert len(cuts) >= 2
    assert sorted(stats) == [0, 1, 2]
    for g, found in stats.items():
        assert found == pytest.approx(_expected(value[group == g]), rel=1e-12)


def test_box_stats_of_no_rows_is_empty() -> None:
    """No rows make no boxes."""
    frame = pl.DataFrame(
        {GROUP: pl.Series([], dtype=pl.Int64), VALUE: pl.Series([], dtype=pl.Float64)}
    )
    assert box_stats(frame.lazy()) == {}


@pytest.fixture
def box_spec(scatter_spec: ScatterSpec) -> ScatterSpec:
    """Return `scatter_spec` with box plots of y by the facet column, a series per color, and no points."""
    return replace(
        scatter_spec,
        x=["facet"],
        col=None,
        categorical=["facet"],
        hover=["facet", "y", "label"],
        points=False,
        box=True,
    )


def _drawn(frame: pl.DataFrame) -> pl.DataFrame:
    """Return the rows of `frame` a box plot of y by facet and color draws, with their row index."""
    return frame.with_row_index(INDEX).filter(
        pl.col("facet").is_not_null(),
        pl.col("color").is_not_null(),
        pl.col("y").is_finite(),
    )


def test_box_plots_hold_each_level_and_series(
    box_spec: ScatterSpec, scatter_frame: pl.DataFrame
) -> None:
    """Each x level and series has its box; only the outliers are drawn as points, in their series' slot."""
    agg = aggregate(box_spec)
    (pair,) = agg.boxes
    assert (pair.x, pair.y) == ("facet", "y")
    rows = _drawn(scatter_frame)
    outliers = 0
    assert len(pair.stats) == 2 * 3
    for row, col, level, series, *found in pair.stats:
        assert (row, col) == (0, 0)
        values = rows.filter(
            pl.col("facet") == ["p", "q"][level],
            pl.col("color") == ["a", "b", "c"][series],
        )["y"].to_numpy()
        expected = _expected(values)
        assert found == pytest.approx(expected, rel=1e-12)
        fence = 1.5 * (expected[4] - expected[2])
        outliers += int(
            ((values < expected[2] - fence) | (values > expected[4] + fence)).sum()
        )
    assert 0 < agg.bins[COUNT].sum() == outliers


def test_box_plots_over_points_draw_every_row(
    box_spec: ScatterSpec, scatter_frame: pl.DataFrame
) -> None:
    """With the points, every row is drawn in the bands, under the boxes."""
    agg = aggregate(replace(box_spec, points=True))
    assert len(agg.boxes) == 1
    assert agg.bins[COUNT].sum() == _drawn(scatter_frame).height


def test_a_view_keeps_the_boxes_and_another_filter_finds_them_again(
    box_spec: ScatterSpec,
) -> None:
    """A zoom reuses the overview's boxes; without them, the rows the filter keeps make new ones."""
    overview = aggregate(box_spec)
    view = View(
        x_ranges=[list(r) for r in overview.x_ranges],
        y_ranges=[list(r) for r in overview.y_ranges],
        levels=overview.all_levels,
        axis_levels=overview.axis_levels,
        boxes=overview.boxes,
    )
    known = replace(overview.boxes[0], stats=[[0, 0, 0, 0, 1, 0, 0, 0, 0, 0, 0, 0, 0, 0]])
    zoomed = aggregate(replace(box_spec, view=replace(view, boxes=[known])))
    assert zoomed.boxes == [known]
    (again,) = aggregate(replace(box_spec, view=replace(view, boxes=[]))).boxes
    (first,) = overview.boxes
    # The mean is a sum of the streaming engine, whose order may change its
    # last digits; the other values are exact.
    assert [b[:-1] for b in again.stats] == [b[:-1] for b in first.stats]
    assert [b[-1] for b in again.stats] == pytest.approx([b[-1] for b in first.stats], rel=1e-12)


def test_a_selection_without_points_takes_the_rows_of_the_bands_it_covers(
    box_spec: ScatterSpec, scatter_frame: pl.DataFrame
) -> None:
    """A box over part of a band selects that level's rows whose y is in it, inside the boxes too."""
    overview = aggregate(box_spec)
    view = View(
        x_ranges=[list(r) for r in overview.x_ranges],
        y_ranges=[list(r) for r in overview.y_ranges],
        levels=overview.all_levels,
        axis_levels=overview.axis_levels,
        boxes=overview.boxes,
    )
    box = Selection(x="facet", y="y", x_range=[0.65, 2.0], y_range=[-0.5, 0.5])
    spec = replace(box_spec, view=view, selection=box)
    found = (
        scatter_frame.lazy()
        .with_row_index(INDEX)
        .filter(*selection_filter(spec, INDEX))
        .collect()
    )
    expected = _drawn(scatter_frame).filter(
        pl.col("facet") == "q", pl.col("y").is_between(-0.5, 0.5)
    )
    assert 0 < found.height == expected.height
    assert found[INDEX].to_list() == expected[INDEX].to_list()
    agg = aggregate(spec, selection_only=True)
    assert agg.selected_rows == expected.height


def test_box_plots_follow_a_filter_that_drops_facet_levels(
    box_spec: ScatterSpec, scatter_frame: pl.DataFrame
) -> None:
    """A filter that leaves a Facet column level without rows drops its panel; the other's outliers are found."""
    spec = replace(
        box_spec,
        x=["color"],
        col="facet",
        color=None,
        categorical=["color"],
        filters=[Filter(column="facet", levels=["p"])],
    )
    agg = aggregate(spec)
    assert agg.levels["col"] == ["p"]
    (pair,) = agg.boxes
    assert {tuple(b[:4]) for b in pair.stats} == {(0, 0, i, 0) for i in range(3)}
    assert agg.bins[COUNT].sum() > 0


def test_box_plots_without_series_draw_nothing(
    box_spec: ScatterSpec, tmp_path: Path, scatter_frame: pl.DataFrame
) -> None:
    """A color column with no values makes no series: no boxes and no outliers, and no error."""
    path = tmp_path / "nulls.parquet"
    scatter_frame.with_columns(pl.lit(None, pl.String).alias("color")).write_parquet(
        path
    )
    spec = replace(box_spec, files={**box_spec.files, "color": [str(path)]})
    agg = aggregate(spec)
    assert agg.grid.n_series == 0
    assert agg.boxes[0].stats == []
    assert agg.bins.height == 0


def _months(tmp_path: Path) -> ScatterSpec:
    """Return a spec of box plots of y by ``month``, 420 levels ("1990-01" to "2024-12"), without points."""
    months = [f"{y}-{m:02d}" for y in range(1990, 2025) for m in range(1, 13)]
    rng = np.random.default_rng(0)
    path = tmp_path / "months.parquet"
    pl.DataFrame(
        {
            "month": [months[i % 420] for i in range(4200)][::-1],
            "y": rng.normal(size=4200),
        }
    ).write_parquet(path)
    return ScatterSpec(
        files={c: [str(path)] for c in ("month", "y")},
        x=["month"],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=400,
        height=300,
        hover=["month", "y"],
        categorical=["month"],
        points=False,
        box=True,
    )


def test_box_plots_of_420_levels_draw_past_the_series_limit(tmp_path: Path) -> None:
    """A categorical x of 420 levels has a box per level, in natural order, under the default limits."""
    agg = aggregate(_months(tmp_path))
    (pair,) = agg.boxes
    assert sorted(s[2] for s in pair.stats) == list(range(420))
    assert agg.axis_levels["month"][:2] == ["1990-01", "1990-02"]
    assert agg.axis_levels["month"][-1] == "2024-12"


def test_the_box_column_on_color_too_meets_the_series_limit(tmp_path: Path) -> None:
    """The same 420 levels on x and color are refused by color's limit of 100, kept over every row."""
    spec = replace(_months(tmp_path), color="month", keep_unfiltered_color_levels=True)
    with pytest.raises(
        ValueError,
        match="month has 420 levels; the limit of Color, Symbol, Group, and Wrap is 100",
    ):
        aggregate(spec)


def test_box_groups_number_each_box_once() -> None:
    """Each box has its own group from 0 to the last, and its parts come back from it."""
    groups = BoxGroups(2, 3, 4, 5)
    keys = []
    for row in range(2):
        for col in range(3):
            for level in range(4):
                for series in range(5):
                    key = groups.key(row, col, level, series)
                    assert groups.parts(key) == (row, col, level, series)
                    keys.append(key)
    assert groups.size == 120
    assert sorted(keys) == list(range(groups.size))


def test_box_groups_key_works_on_polars_expressions() -> None:
    """The group of polars expressions is that of the ints."""
    groups = BoxGroups(2, 3, 4, 5)
    frame = pl.DataFrame({"r": [1], "c": [2], "l": [3], "s": [4]})
    key = groups.key(pl.col("r"), pl.col("c"), pl.col("l"), pl.col("s"))
    assert frame.select(key).item() == groups.key(1, 2, 3, 4) == 119


def test_box_plots_over_points_mark_the_bins_of_their_outliers(
    box_spec: ScatterSpec, scatter_frame: pl.DataFrame
) -> None:
    """With the points, a bin whose top row is an outlier of its box (beyond 1.5 IQR) is marked, and the marked bins hold every outlier (Issue #604)."""
    agg = aggregate(replace(box_spec, points=True))
    rows = _drawn(scatter_frame)
    outlier = np.zeros(scatter_frame.height, dtype=bool)
    for facet in ["p", "q"]:
        for color in ["a", "b", "c"]:
            box = rows.filter(pl.col("facet") == facet, pl.col("color") == color)
            values = box["y"].to_numpy()
            q1, q3 = np.quantile(values, [0.25, 0.75])
            fence = 1.5 * (q3 - q1)
            beyond = (values < q1 - fence) | (values > q3 + fence)
            outlier[box[INDEX].to_numpy()[beyond]] = True
    marked = agg.bins[OUTLIER].to_numpy()
    assert marked.any()
    assert (marked | ~outlier[agg.bins[INDEX].to_numpy()]).all()
    counts = agg.bins[COUNT].to_numpy()
    assert counts[marked].sum() >= outlier.sum()
    assert counts[~marked].sum() <= rows.height - outlier.sum()


@pytest.mark.parametrize(("points", "box"), [(True, False), (False, True)])
def test_points_or_box_plots_alone_mark_no_outliers(
    box_spec: ScatterSpec, points: bool, box: bool
) -> None:
    """Only points under box plots mark their outliers: points alone have no boxes, and box plots alone draw nothing but their outliers, at full opacity."""
    agg = aggregate(replace(box_spec, points=points, box=box))
    assert not agg.bins[OUTLIER].any()


def _mask_rows(png: bytes) -> set[int]:
    """Return the rows holding a pixel of a 1-bit mask PNG."""
    chunks, pos = {}, 8
    while pos < len(png):
        (length,) = struct.unpack(">I", png[pos : pos + 4])
        kind = png[pos + 4 : pos + 8]
        chunks[kind] = chunks.get(kind, b"") + png[pos + 8 : pos + 8 + length]
        pos += 12 + length
    _, height = struct.unpack(">II", chunks[b"IHDR"][:8])
    raw = np.frombuffer(zlib.decompress(chunks[b"IDAT"]), np.uint8).reshape(height, -1)
    return set(np.flatnonzero(raw[:, 1:].any(axis=1)).tolist())


@pytest.mark.parametrize("box", [True, False])
def test_the_mask_of_the_outliers_covers_their_markers_only(
    tmp_path: Path, box: bool
) -> None:
    """Under box plots, the mask of the outliers covers the 5 rows of the 100's marker and none of the zeros', which the points' image holds too; without box plots there is no mask."""
    path = tmp_path / "boxes.parquet"
    pl.DataFrame({"g": ["a"] * 6, "y": [0.0] * 5 + [100.0]}).write_parquet(path)
    spec = ScatterSpec(
        files={c: [str(path)] for c in ["g", "y"]},
        x=["g"],
        y=["y"],
        color=None,
        row=None,
        col=None,
        width=400,
        height=300,
        hover=["g", "y"],
        categorical=["g"],
        points=True,
        box=box,
    )
    out = tmp_path / "out"
    out.mkdir()
    run_plot(spec, out, lambda _: None)
    manifest = PlotManifest.read(out)
    if not box:
        assert manifest.outlier_images == []
        return
    data = (out / IMAGES).read_bytes()
    (mask,) = manifest.outlier_images
    (points,) = manifest.images
    assert mask is not None and points is not None
    outliers = _mask_rows(data[mask[0] : mask[0] + mask[1]])
    drawn = _mask_rows(data[points[0] : points[0] + points[1]])
    assert len(outliers) == 5
    assert outliers < drawn
    assert len(drawn - outliers) == 5
