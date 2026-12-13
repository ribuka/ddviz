"""Which rows a plot draws, and which of them a box drawn on a panel selects.

Both are polars conditions: the aggregation filters the drawn rows with
`ddviz.compute.missing.drawn_conditions`, and the selection layer and the selection table filter
the selected rows with `selection_filter`.
"""

from __future__ import annotations

import math

import polars as pl

from ddviz.compute.axisposition import position, within
from ddviz.compute.bands import band_center, level_index
from ddviz.compute.boxes import BOX, slot_center
from ddviz.compute.cuts import in_level
from ddviz.compute.missing import drawn_conditions, is_missing, role_index
from ddviz.compute.rowfilter import filter_conditions
from ddviz.compute.stacked import marker_boxes, stack_frame
from ddviz.compute.stacks import DX, DY, PX, PY, pair_axes, ranked, stack_groups
from ddviz.shared.missing import MISSING
from ddviz.shared.scatter import BAND, HIST_AXIS, ScatterSpec, filter_reads

# Whether a row's center is in the box along x and along y (`_stacked`).
_IN_X = "__in_x"
_IN_Y = "__in_y"


def selection_filter(spec: ScatterSpec, index: str) -> list[pl.Expr]:
    """Return the conditions that pick the selected rows of a spec with a selection.

    A row is selected when it is drawn in the panel the box was drawn on:
    its facet levels are the panel's, its x and y are in the box, its
    color, symbol, row and col are drawn (`ddviz.compute.missing.drawn_conditions`), and it passes the local filter.
    On a categorical axis, the point drawn for it is in the box: a row
    alone or of a stack that does not fit at the center of its band, a row
    of a stack that fits where its stack puts it (`ddviz.compute.stacks`), as the drawn
    result placed it (`_stacked`; this reads the data).
    In a panel of box plots without the points
    (`ddviz.shared.scatter.ScatterSpec.draws_points`), its level's band
    overlaps the box and its y is in the box, inside a box plot or not.
    In a panel of smoothing lines without the points, its x and y are in
    the box, as if the points were drawn; in a panel of lines or of
    histograms without them, too, a categorical axis's at the center of its
    level's band. In the histograms of x alone (y is
    `ddviz.shared.scatter.HIST_AXIS`), the box's x range alone selects:
    its x is in it, on a categorical axis its level's band overlaps it
    (`_hist_x`); the box's y range is of the bars' heights, not of the rows.

    Parameters
    ----------
    spec : ScatterSpec
        A spec whose ``selection`` is set, with a view holding the ranges,
        levels, facet levels, cuts and axis levels of the drawn result.
    index : str
        Column of the row index, which orders the points of a stack.

    Returns
    -------
    list of polars.Expr
        Conditions to filter on.
    """
    selection = spec.selection
    axis_levels = spec.view.axis_levels if spec.categorical else {}
    cell = _cell_conditions(spec)
    if selection.y == HIST_AXIS:
        return [_hist_x(spec), *cell]
    if _bars_alone(spec):
        y = pl.col(selection.y).cast(pl.Float64)
        return [_bars(spec), y.is_finite(), *cell]
    if spec.points or (selection.x, selection.y) not in spec.box_pairs():
        # Positions on the axes: the log10 of a value on a log axis.
        x = position(
            band_center(selection.x, axis_levels.get(selection.x)),
            selection.x in spec.log_x,
        )
        y = position(
            band_center(selection.y, axis_levels.get(selection.y)),
            selection.y in spec.log_y,
        )
        # A categorical axis stacks the points; a panel of lines without
        # them keeps its rows at the centers of the bands.
        if {selection.x, selection.y} & set(spec.categorical) and spec.draws_points(
            selection.x, selection.y
        ):
            return [
                x.is_finite(),
                y.is_finite(),
                _stacked(spec, index, cell, x, y),
                *cell,
            ]
        conditions = [within(x, *selection.x_range), within(y, *selection.y_range)]
    else:
        lo, hi = selection.x_range
        level = level_index(selection.x, axis_levels[selection.x])
        y = position(pl.col(selection.y).cast(pl.Float64), selection.y in spec.log_y)
        conditions = [
            _overlapping(level, lo, hi),
            y.is_finite(),
            y.is_between(*selection.y_range),
        ]
    return conditions + cell


def _overlapping(level: pl.Expr, lo: float, hi: float) -> pl.Expr:
    """Return whether the bands of the levels at `level` (center ± `BAND`) overlap the range from `lo` to `hi`."""
    return level.is_between(math.ceil(lo - BAND), math.floor(hi + BAND))


def _bars_alone(spec: ScatterSpec) -> bool:
    """Return whether the box's panel draws bar charts without the points and box plots."""
    pair = (spec.selection.x, spec.selection.y)
    return not spec.points and pair in spec.bar_pairs() and pair not in spec.box_pairs()


def _bars(spec: ScatterSpec) -> pl.Expr:
    """Return the condition of the rows whose bars the box's x range overlaps in a panel of bar charts alone.

    A bar of a level and series spans, side by side (`BarSpec.position`
    ``"dodge"``), its series' slot of the level's band, `BOX` of it, as the
    box plots do (`ddviz.compute.boxes.slot_center`); stacked (``"stack"``
    and ``"fill"``), the whole stack of the level at the middle of its band,
    `BOX` of the band. A row is of the bar of its x level and series
    (`ddviz.compute.aggregate._Drawn.group`), whatever the bar's height.
    """
    selection, view = spec.selection, spec.view
    lo, hi = selection.x_range
    n_levels = len(view.axis_levels[selection.x])
    n_symbols = len(view.levels["symbol"])
    n_series = len(view.levels["color"]) * n_symbols
    stacked = spec.bar.position != "dodge"
    keys = []
    for level in range(max(math.ceil(lo - BAND), 0), min(math.floor(hi + BAND), n_levels - 1) + 1):
        for series in range(n_series):
            if stacked:
                middle, half = level, BAND * BOX
            else:
                middle = level + slot_center(series, n_series)
                half = BAND / n_series * BOX
            if lo <= middle + half and middle - half <= hi:
                keys.append(level * n_series + series)
    color = role_index(
        spec, "color", view.levels["color"], cuts=view.cuts.get("color")
    )
    series = color * n_symbols + _symbol_index(spec)
    level = level_index(selection.x, view.axis_levels[selection.x])
    return (level * n_series + series).is_in(keys)


def _hist_x(spec: ScatterSpec) -> pl.Expr:
    """Return the condition of the rows whose x a box selects in the histograms of x alone.

    A numeric x (a temporal one too) is in the box's x range, as a position
    on its axis (the log10 on a log axis); a categorical one's level has a
    band overlapping it, as a panel of box plots alone selects.
    """
    selection = spec.selection
    lo, hi = selection.x_range
    if selection.x in spec.categorical:
        level = level_index(selection.x, spec.view.axis_levels[selection.x])
        return _overlapping(level, lo, hi)
    x = position(pl.col(selection.x).cast(pl.Float64), selection.x in spec.log_x)
    return within(x, lo, hi)


def _cell_conditions(spec: ScatterSpec) -> list[pl.Expr]:
    """Return the conditions of a selected row besides its position: drawn, in the box's facet cell, through the local filter."""
    selection = spec.selection
    conditions = drawn_conditions(spec)
    for role, level in (("row", selection.row), ("col", selection.col)):
        column = getattr(spec, role)
        if column is None or level is None:
            continue
        if level == MISSING:
            conditions.append(is_missing(column, role in spec.binned))
        elif role in spec.binned:
            index = spec.view.levels[role].index(level)
            conditions.append(in_level(column, spec.view.cuts[role], index))
        else:
            conditions.append(pl.col(column).cast(pl.String) == level)
    return conditions + filter_conditions(spec.filters)


def _panel_bins(spec: ScatterSpec) -> tuple[int, int]:
    """Return the pixels of a panel of the drawn result along x and y."""
    _, layout = spec.facet_layout(spec.view.facets or spec.view.levels)
    return layout.panel_width, layout.panel_height


def _symbol_index(spec: ScatterSpec) -> pl.Expr:
    """Return each row's symbol level, whose marker its point is drawn in; 0 without a symbol."""
    return role_index(
        spec, "symbol", spec.view.levels["symbol"], cuts=spec.view.cuts.get("symbol")
    )


def _stacked(
    spec: ScatterSpec, index: str, cell: list[pl.Expr], x: pl.Expr, y: pl.Expr
) -> pl.Expr:
    """Return the condition of the rows whose points a box selects in a panel with a categorical axis.

    A row is selected when its center (`x`, `y`) is in the box, unless its
    stack fits and puts its point out of the box, or when its stack puts
    its point in the box from a center out of it. Only the stacks whose
    band crosses an edge of the box can do either: their rows are placed
    again as the drawn result placed them (the stacks of every drawn row of
    the panel, whatever the box, in the result's ranges and panel size),
    and those whose point is across the edge from their center are listed
    by their row index. Those are at most the rows of the levels along the
    box's edges.
    """
    selection = spec.selection
    view = spec.view
    xi, yj = spec.x.index(selection.x), spec.y.index(selection.y)
    width, height = _panel_bins(spec)
    axis_x, axis_y = pair_axes(
        spec,
        selection.x,
        selection.y,
        view.x_ranges[xi],
        view.y_ranges[yj],
        width,
        height,
    )
    x0, x1 = selection.x_range
    y0, y1 = selection.y_range
    in_box = x.is_between(x0, x1) & y.is_between(y0, y1)
    near, around = pl.lit(False), []
    for axis, center, (lo, hi) in ((axis_x, x, (x0, x1)), (axis_y, y, (y0, y1))):
        if axis.banded:
            near = near | ((center - lo).abs() < BAND) | ((center - hi).abs() < BAND)
            around.append(center.is_between(lo - BAND, hi + BAND))
        else:
            around.append(center.is_between(lo, hi))
    levels = view.levels["symbol"] if spec.symbol is not None else []
    columns = [
        selection.x,
        selection.y,
        *(c for c in (spec.color, spec.symbol, spec.row, spec.col) if c),
        *filter_reads(spec.filters),
    ]
    frame, coordinates = stack_frame(
        spec.scan_files(columns),
        index,
        selection.x,
        selection.y,
        axis_x,
        axis_y,
        view.axis_levels,
        [*cell, *around, near],
        pl.lit(0, pl.Int64),
        [0],
        pl.lit(0, pl.Int64),
        _symbol_index(spec),
        marker_boxes(spec.marker_shapes(levels), spec.marker_sizes(levels)),
        [],
    )
    frame = frame.with_columns(
        x.is_between(x0, x1).alias(_IN_X), y.is_between(y0, y1).alias(_IN_Y)
    )
    added, dropped = [], []
    for rows, stacks, part in stack_groups(frame, axis_x, axis_y, coordinates):
        for placed in ranked(rows, stacks, part, index, axis_x, axis_y, [_IN_X, _IN_Y]):
            at = []
            for axis, pixel, offset, inside, (lo, hi) in (
                (axis_x, PX, DX, _IN_X, (x0, x1)),
                (axis_y, PY, DY, _IN_Y, (y0, y1)),
            ):
                if axis.banded:
                    where = axis.position(pl.col(pixel) + pl.col(offset))
                    at.append(where.is_between(lo, hi))
                else:
                    at.append(pl.col(inside))
            moved = placed.select(
                index,
                (at[0] & at[1]).alias("__at"),
                (pl.col(_IN_X) & pl.col(_IN_Y)).alias("__center"),
            )
            added.append(moved.filter(pl.col("__at") & ~pl.col("__center"))[index])
            dropped.append(moved.filter(~pl.col("__at") & pl.col("__center"))[index])
    if not added:
        return in_box
    plus, minus = pl.concat(added), pl.concat(dropped)
    return (in_box & ~pl.col(index).is_in(minus.implode())) | pl.col(index).is_in(
        plus.implode()
    )


def selection_columns(spec: ScatterSpec) -> list[str]:
    """Return the columns `selection_filter` reads.

    Parameters
    ----------
    spec : ScatterSpec
        A spec whose ``selection`` is set.

    Returns
    -------
    list of str
        The columns, once each.
    """
    columns = [
        spec.selection.x,
        spec.selection.y,
        spec.color,
        spec.symbol,
        spec.row,
        spec.col,
    ]
    columns += filter_reads(spec.filters)
    return list(dict.fromkeys(c for c in columns if c is not None))
