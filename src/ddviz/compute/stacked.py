"""The bins of a pair of axis columns with a categorical axis, its points placed by their stacks (`ddviz.compute.stacks`).

The rows of a pair whose panels draw points are read once to estimate their
distinct coordinates, once per part to count the stacks
(`ddviz.compute.stacks.stack_groups`), then once per group of parts (one
group unless the stacks are many): to bin the rows at their centers (the
rows alone, and the rows of the stacks that do not fit), and to rank and
bin the rows of the stacks that fit.
"""

from __future__ import annotations

import numpy as np
import polars as pl

from ddcommon.compute.temporal import temporal_kind
from ddviz.compute.axisposition import position, within
from ddviz.compute.bands import band_center, level_index
from ddviz.compute.scan import scan_columns
from ddviz.compute.stacks import (
    DX,
    DY,
    FIT,
    KC,
    KEYS,
    KV,
    PANEL,
    PX,
    PY,
    SERIES,
    WX,
    WY,
    Axis,
    Coordinates,
    bins_of,
    key_value,
    ranked,
    stack_groups,
)
from ddviz.compute.temporal import with_numbers
from ddviz.shared.keys import BinGrid
from ddviz.shared.shapes import marker

# Whether a row is among those the bins count (a selection's): the stacks
# are placed over every drawn row all the same.
SELECTED = "__selected"
# Whether a row is an outlier of its box plot (`stack_frame`'s `outlier`).
OUTLIER = "__outlier"
# Columns of the bins of a pair (`stacked_bins`); `OUTLIER` too, whether the
# bin holds an outlier.
KEY = "__key"
ROWS = "__rows"
TOP = "__top"
# The coordinates of x and y as compared, before they are packed into `KEYS`.
_KX = "__kx"
_KY = "__ky"


def marker_boxes(
    shapes: list[str | None], sizes: list[int]
) -> tuple[list[int], list[int]]:
    """Return the width and height of the bounding box of each symbol level's marker.

    Parameters
    ----------
    shapes : list of str or None
        Shape of each symbol level
        (`ddviz.shared.scatter.ScatterSpec.marker_shapes`).
    sizes : list of int
        Size of each (`ddviz.shared.scatter.ScatterSpec.marker_sizes`).

    Returns
    -------
    tuple of list of int
        The widths and the heights in pixels, of the pixels the markers
        cover (`ddviz.shared.shapes.marker`), centered on their point.
    """
    widths, heights = [], []
    n = max(len(shapes), len(sizes))
    for i in range(n):
        rows, cols = np.nonzero(marker(shapes[i % len(shapes)], sizes[i % len(sizes)]))
        widths.append(int(cols.max() - cols.min() + 1))
        heights.append(int(rows.max() - rows.min() + 1))
    return widths, heights


def _key(column: str, levels: list[str] | None, dtype: pl.DataType) -> pl.Expr:
    """Return the coordinate of a column as stacks compare it, from its values as read."""
    if levels is not None:
        return level_index(column, levels, strict=False)
    if temporal_kind(dtype) is not None:
        # The temporal value itself, not its number of milliseconds as a float.
        return pl.col(column).to_physical()
    return key_value(pl.col(column), dtype)


def stack_frame(
    files: dict[str, list[str]],
    index: str,
    x_col: str,
    y_col: str,
    x: Axis,
    y: Axis,
    axis_levels: dict[str, list[str]],
    conditions: list[pl.Expr],
    cell: pl.Expr,
    panels: list[int],
    series: pl.Expr,
    symbol: pl.Expr,
    boxes: tuple[list[int], list[int]],
    selected: list[pl.Expr],
    outlier: pl.Expr | None = None,
) -> tuple[pl.LazyFrame, Coordinates]:
    """Return the drawn rows of a pair with what their stacks need, and how their keys hold their coordinates.

    Parameters
    ----------
    files : dict of str to list of str
        Files of the columns to read (`ddviz.compute.scan.scan_columns`):
        the pair's, and those `conditions`, `cell`, `series`, `symbol` and
        `selected` read.
    index : str
        Name of the row index column.
    x_col, y_col : str
        The pair's columns.
    x, y : Axis
        The pair's axes.
    axis_levels : dict
        Levels of each categorical axis column.
    conditions : list of polars.Expr
        Conditions of the drawn rows, besides their centers in the panel.
    cell : polars.Expr
        Each row's facet cell.
    panels : list of int
        The panel of each facet cell.
    series, symbol : polars.Expr
        Each row's series and symbol level.
    boxes : tuple of list of int
        Width and height of the marker of each symbol level (`marker_boxes`).
    selected : list of polars.Expr
        Conditions of the rows the bins count; the stacks hold every drawn row.
    outlier : polars.Expr or None
        Whether each row is an outlier of its box plot, over the columns of
        `files`; None for none.

    Returns
    -------
    tuple
        The rows, with `index`, the columns of `files`, `KEYS`, `PX`, `PY`,
        `PANEL`, `SERIES`, `WX`, `WY`, `SELECTED` and `OUTLIER`; and the
        `ddviz.compute.stacks.Coordinates` of their keys.
    """
    raw = scan_columns(files, index, numbers=False)
    schema = raw.collect_schema()
    levels_of = {c: axis_levels.get(c) for c in (x_col, y_col)}
    # The coordinates of a temporal column are its values, not their numbers.
    frame = with_numbers(
        raw.with_columns(
            _key(x_col, levels_of[x_col], schema.get(x_col, pl.String)).alias(_KX),
            _key(y_col, levels_of[y_col], schema.get(y_col, pl.String)).alias(_KY),
        )
    )
    # The center of a row on a log axis is the log10 of its value.
    cx = position(band_center(x_col, levels_of[x_col]), x.log)
    cy = position(band_center(y_col, levels_of[y_col]), y.log)
    widths, heights = boxes
    packed = cell.cast(pl.Int64)
    value, dtype = pl.lit(0, pl.Int64), None
    for column, key, levels in (
        (x_col, _KX, levels_of[x_col]),
        (y_col, _KY, levels_of[y_col]),
    ):
        if levels is None:
            value, dtype = pl.col(key), schema[column]
        else:
            packed = packed * len(levels) + pl.col(key)
    coordinates = Coordinates(
        x_levels=None if levels_of[x_col] is None else len(levels_of[x_col]),
        y_levels=None if levels_of[y_col] is None else len(levels_of[y_col]),
        value=dtype,
        panels=panels,
        widths=widths,
        heights=heights,
    )
    frame = (
        frame.filter(
            within(cx, x.lo, x.hi),
            within(cy, y.lo, y.hi),
            *conditions,
        )
        .with_columns(packed.alias(KC), value.alias(KV))
        .drop(_KX, _KY)
        .with_columns(
            x.pixel(cx).alias(PX),
            y.pixel(cy).alias(PY),
            pl.lit(pl.Series(panels, dtype=pl.Int64)).gather(cell).alias(PANEL),
            series.cast(pl.Int64).alias(SERIES),
            pl.lit(pl.Series(widths, dtype=pl.Int64)).gather(symbol).alias(WX),
            pl.lit(pl.Series(heights, dtype=pl.Int64)).gather(symbol).alias(WY),
            pl.all_horizontal(pl.lit(True), *selected).alias(SELECTED),
            (pl.lit(False) if outlier is None else outlier).alias(OUTLIER),
        )
    )
    return frame, coordinates


def _bin_rows(
    frame: pl.LazyFrame | pl.DataFrame,
    grid: BinGrid,
    x: Axis,
    y: Axis,
    index: str,
    dx: pl.Expr,
    dy: pl.Expr,
) -> pl.LazyFrame | pl.DataFrame:
    """Return the bins of the selected rows of a frame placed at their centers plus offsets."""
    bx, b_y = bins_of(x, y, dx, dy)
    key = grid.pack(pl.col(PANEL), pl.col(SERIES), b_y, bx)
    return (
        frame.filter(pl.col(SELECTED))
        .with_columns(key.alias(KEY))
        .group_by(KEY)
        .agg(
            pl.len().cast(pl.Int64).alias(ROWS),
            pl.col(index).max().alias(TOP),
            pl.col(OUTLIER).any(),
        )
    )


def _merge(frames: list[pl.DataFrame]) -> pl.DataFrame:
    """Return bins of several parts as one, summed where parts share a bin, by key."""
    if not frames:
        return pl.DataFrame(
            schema={KEY: pl.Int64, ROWS: pl.Int64, TOP: pl.Int64, OUTLIER: pl.Boolean}
        )
    return (
        pl.concat(frames)
        .group_by(KEY)
        .agg(pl.col(ROWS).sum(), pl.col(TOP).max(), pl.col(OUTLIER).any())
        .sort(KEY)
    )


def stacked_bins(
    frame: pl.LazyFrame,
    x: Axis,
    y: Axis,
    grid: BinGrid,
    index: str,
    coordinates: Coordinates,
) -> pl.DataFrame:
    """Return the bins of a pair's rows placed by their stacks.

    The rows alone and the rows of the stacks that do not fit lie at their
    centers; the rows of the stacks that fit move apart.

    Parameters
    ----------
    frame : polars.LazyFrame
        The pair's drawn rows (`stack_frame`).
    x, y : Axis
        The pair's axes.
    grid : BinGrid
        Key space of the bins.
    index : str
        Column of the row index.
    coordinates : Coordinates
        How the rows' keys hold their coordinates (`stack_frame`).

    Returns
    -------
    polars.DataFrame
        `KEY`, its rows (`ROWS`), the largest row index (`TOP`) and whether
        one is an outlier (`OUTLIER`), of the selected rows, sorted by key.
    """
    points = []
    for rows, stacks, part in stack_groups(frame, x, y, coordinates):
        fitting = stacks.filter(pl.col(FIT)).select(KEYS).lazy()
        centered = rows.join(fitting, on=KEYS, how="anti")
        points.append(
            _bin_rows(centered, grid, x, y, index, pl.lit(0.0), pl.lit(0.0)).collect(
                engine="streaming"
            )
        )
        for placed in ranked(rows, stacks, part, index, x, y, [SERIES, SELECTED, OUTLIER]):
            points.append(
                _bin_rows(placed, grid, x, y, index, pl.col(DX), pl.col(DY))
            )
    return _merge(points)
