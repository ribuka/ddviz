"""Tasks that aggregate a plot: its result with hover files, or the layer of a selection."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import polars as pl

from ddviz.compute.aggregate import COUNT, INDEX, KEY, OUTLIER, Aggregation, aggregate
from ddviz.compute.codes import text_codes
from ddviz.compute.hoverfit import fit_hover
from ddviz.compute.progress import Emit
from ddviz.compute.raster import occupancy
from ddviz.compute.tasks.images import (
    gradient_grays,
    write_gradient,
    write_images,
    write_lines,
    write_outliers,
)
from ddviz.shared.keys import BinGrid
from ddviz.shared.layout import AxisGrid
from ddviz.shared.manifest import HoverColumn, PlotManifest, SelectionManifest
from ddviz.shared.missing import MISSING, MISSING_COLOR
from ddviz.shared.palette import series_color
from ddviz.shared.scatter import Bars, Hists, ScatterSpec


def _column_array(series: pl.Series) -> tuple[np.ndarray, list | None]:
    """Return a hover column as a numpy array, with labels for codes of a non-numeric column."""
    if series.dtype.is_numeric():
        if series.dtype.is_integer() and series.null_count() == 0:
            return series.cast(pl.Int64).to_numpy(), None
        return series.cast(pl.Float64).fill_null(np.nan).to_numpy(), None
    return text_codes(series)


def _column_bytes(dtype: pl.DataType) -> int:
    """Return the bytes per bin of a hover column as `_column_array` writes it."""
    return 8 if dtype.is_numeric() else 4


def _shapes(spec: ScatterSpec, levels: dict[str, list]) -> int:
    """Return the number of symbol levels, whose shapes the series take; 0 without a symbol."""
    return len(levels["symbol"]) if spec.symbol is not None else 0


def _colors(spec: ScatterSpec, n_series: int, levels: dict[str, list]) -> list[str]:
    """Return the color of each series: that of its color level (`ScatterSpec.symbol`).

    The missing color level (`ddviz.shared.missing.MISSING`) is gray; the
    other levels keep the colors of their places.
    """
    shapes = max(_shapes(spec, levels), 1)
    color = levels["color"]
    return [
        MISSING_COLOR
        if color[s // shapes] == MISSING
        else series_color(spec.colors, s // shapes)
        for s in range(n_series)
    ]


def _solid(spec: ScatterSpec, colors: list[str], levels: dict[str, list]) -> dict:
    """Return the series of a gradient's missing level, drawn in one color (`write_gradient`)."""
    shapes = max(_shapes(spec, levels), 1)
    return {
        s: c for s, c in enumerate(colors) if levels["color"][s // shapes] == MISSING
    }


def _shown(
    spec: ScatterSpec, axes: AxisGrid, grid: BinGrid, keys: np.ndarray
) -> np.ndarray:
    """Return which bins are drawn as points: not those of the panels of lines without points.

    Such a panel keeps the bins of its rows for the hover and the selection
    (`ddviz.compute.aggregate.aggregate`).
    """
    # Only the panels of lines: those of box plots without points draw
    # their outliers, with lines or not, and those of smoothing lines or
    # histograms have no bins.
    lines = spec.line_pairs() - spec.box_pairs()
    hidden = []
    for p in range(axes.panels):
        x, y = spec.x[axes.axes(p)[0]], spec.y[axes.axes(p)[1]]
        if (x, y) in lines and not spec.draws_points(x, y):
            hidden.append(p)
    if not hidden or len(keys) == 0:
        return np.ones(len(keys), dtype=bool)
    panel, _, _, _ = grid.unpack(keys)
    return ~np.isin(panel, hidden)


def _drawn_rows(
    spec: ScatterSpec, bins: pl.DataFrame, hists: list[Hists], bars: list[Bars]
) -> int:
    """Return the rows drawn: those of the bins, or for the histograms of x alone those their bars count.

    The panels of bar charts that keep no bins (no points, box plots nor
    lines) add the rows their bars count. A row drawn in several panels
    counts once in each.
    """
    if spec.hist_only():
        return sum(sum(counts) for h in hists for *_, counts in h.counts)
    binned = spec.box_pairs() | spec.line_pairs()
    alone = sum(
        b[4]
        for pair in bars
        if (pair.x, pair.y) not in binned and not spec.draws_points(pair.x, pair.y)
        for b in pair.values
    )
    return int(bins[COUNT].sum()) + int(alone)


def _write_points(
    spec: ScatterSpec,
    agg: Aggregation,
    out: Path,
    keys: np.ndarray,
    color_values: pl.Series | None,
    rows: np.ndarray | None,
    colors: list[str],
) -> list[list[int] | None]:
    """Write the images of the points (`write_gradient` or `write_images`); return where each lies.

    The plot and the layer of a selection both call this, so that their
    points get the same colors, shapes and sizes. `color_values` and `rows`
    are required for a gradient and unused otherwise.
    """
    shapes = spec.marker_shapes(agg.levels["symbol"])
    sizes = spec.marker_sizes(agg.levels["symbol"])
    if spec.gradient:
        if color_values is None or rows is None:
            raise ValueError("a gradient needs the color values and rows of its points")
        return write_gradient(
            out,
            keys,
            color_values,
            rows,
            agg.grid,
            agg.layout.ncol,
            agg.color_range,
            shapes,
            sizes,
            _solid(spec, colors, agg.levels),
        )
    return write_images(out, keys, agg.grid, agg.layout.ncol, colors, shapes, sizes)


def _outlier_images(
    spec: ScatterSpec, agg: Aggregation, out: Path, keys: np.ndarray
) -> list:
    """Append the masks of the outliers of the box plots over points to the images file (`write_outliers`); return where each lies, or none without them."""
    if len(keys) == 0:
        return []
    shapes = spec.marker_shapes(agg.levels["symbol"])
    sizes = spec.marker_sizes(agg.levels["symbol"])
    return write_outliers(out, keys, agg.grid, agg.layout.ncol, shapes, sizes)


def _line_images(
    spec: ScatterSpec, agg: Aggregation, out: Path, colors: list[str]
) -> list:
    """Append the images of the lines to the images file (`write_lines`); return where each lies."""
    if spec.line_width is None or agg.lines is None:
        return []
    shapes = max(_shapes(spec, agg.levels), 1)
    n_colors = len(agg.levels["color"])
    solid = {
        c: colors[c * shapes]
        for c in range(n_colors)
        if not spec.gradient or agg.levels["color"][c] == MISSING
    }
    grays = None
    if spec.gradient and agg.line_values is not None:
        grays = gradient_grays(agg.line_values, agg.color_range)
    return write_lines(
        out,
        agg.lines,
        agg.grid,
        agg.layout.ncol,
        n_colors,
        spec.line_width,
        solid,
        grays,
    )


def run_plot(spec: ScatterSpec, out: Path, emit: Emit) -> None:
    """Aggregate a scatter plot and write its series images and hover files.

    The hover files keep within ``spec.hover_bytes`` (`ddviz.compute.hoverfit`):
    columns off the axes are left out, or all the files when even the axis
    columns do not fit.

    Parameters
    ----------
    spec : ScatterSpec
        What to plot.
    out : pathlib.Path
        Directory to write the result into.
    emit : callable
        Receives progress messages.
    """
    agg = aggregate(spec, lambda stage: emit({"type": "progress", "stage": stage}))
    bins = agg.bins
    keys = bins[KEY].to_numpy()
    emit({"type": "progress", "stage": "raster"})
    bitmask = occupancy(keys, agg.grid)
    colors = _colors(spec, agg.grid.n_series, agg.levels)
    shown = _shown(spec, agg.axes, agg.grid, keys)
    images = _write_points(
        spec,
        agg,
        out,
        keys[shown],
        bins[spec.color].filter(shown) if spec.gradient else None,
        bins[INDEX].to_numpy()[shown] if spec.gradient else None,
        colors,
    )
    line_images = _line_images(spec, agg, out, colors)
    outlier_images = _outlier_images(
        spec, agg, out, keys[shown & bins[OUTLIER].to_numpy()]
    )

    emit({"type": "progress", "stage": "write"})
    hover = list(dict.fromkeys(spec.hover))
    sizes = {name: _column_bytes(bins[name].dtype) for name in hover}
    kept = fit_hover(
        sizes, [*spec.x, *spec.y], len(bins), bitmask.nbytes, spec.hover_bytes
    )
    columns = []
    files = []
    if kept is not None:
        arrays = {
            "keys.npy": keys,
            "count.npy": bins[COUNT].cast(pl.UInt32).to_numpy(),
            "index.npy": bins[INDEX].cast(pl.Int64).to_numpy(),
            "occupancy.npy": bitmask,
        }
        for i, name in enumerate(kept):
            arrays[f"col{i}.npy"], labels = _column_array(bins[name])
            columns.append(HoverColumn(name, f"col{i}.npy", labels))
        for file, array in arrays.items():
            np.save(out / file, array)
            files.append(out / file)

    PlotManifest(
        spec=spec,
        grid=agg.grid,
        layout=agg.layout,
        axes=agg.axes,
        x_ranges=[list(r) for r in agg.x_ranges],
        y_ranges=[list(r) for r in agg.y_ranges],
        x_auto=[list(r) for r in agg.x_auto],
        y_auto=[list(r) for r in agg.y_auto],
        x_shown_auto=[list(r) for r in agg.x_shown_auto],
        y_shown_auto=[list(r) for r in agg.y_shown_auto],
        range_exclude=spec.range_exclude is not None,
        levels=agg.levels,
        all_levels=agg.all_levels,
        cuts=agg.cuts,
        color_range=None if agg.color_range is None else list(agg.color_range),
        colors=colors,
        columns=columns,
        images=images,
        line_images=line_images,
        outlier_images=outlier_images,
        rows=_drawn_rows(spec, bins, agg.hists, agg.bars),
        hover_files=kept is not None,
        hover_dropped=[c for c in hover if kept is None or c not in kept],
        hover_bytes=sum(f.stat().st_size for f in files),
        axis_levels=agg.axis_levels,
        boxes=agg.boxes,
        smooths=agg.smooths,
        hists=agg.hists,
        bars=agg.bars,
        ref_stats=agg.ref_stats,
        nonpositive=[list(p) for p in agg.nonpositive],
        empty_levels=agg.empty_levels,
    ).write(out)


def run_selection(spec: ScatterSpec, out: Path, emit: Emit) -> None:
    """Aggregate the selected rows of a drawn result and write their images.

    Parameters
    ----------
    spec : ScatterSpec
        The drawn result's spec with its view (levels and ranges) and a
        selection.
    out : pathlib.Path
        Directory to write the result into.
    emit : callable
        Receives progress messages.
    """
    agg = aggregate(
        spec,
        lambda stage: emit({"type": "progress", "stage": stage}),
        selection_only=True,
    )
    emit({"type": "progress", "stage": "raster"})
    selected = agg.selected.filter(
        _shown(spec, agg.axes, agg.grid, agg.selected[KEY].to_numpy())
    )
    keys = selected[KEY].to_numpy()
    colors = _colors(spec, agg.grid.n_series, agg.levels)
    images = _write_points(
        spec,
        agg,
        out,
        keys,
        selected[spec.color] if spec.gradient else None,
        selected[INDEX].to_numpy() if spec.gradient else None,
        colors,
    )
    SelectionManifest(
        selection=spec.selection,
        grid=agg.grid,
        images=images,
        rows=agg.selected_rows,
        hists=agg.selected_hists,
    ).write(out)
