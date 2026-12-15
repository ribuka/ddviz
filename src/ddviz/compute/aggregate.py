"""Pixel-bin aggregation of a scatter plot with one representative row per bin."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass, field, replace

import polars as pl

from ddviz.compute import regress
from ddviz.compute.axisposition import on_axis, position, within
from ddviz.compute.bands import JITTER_X, jitter, level_index
from ddviz.compute.barstats import bar_stats
from ddviz.compute.boxes import (
    GROUP,
    VALUE,
    BoxGroups,
    box_stats,
    fences,
    is_outlier,
    outlier_position,
)
from ddviz.compute.found import Found, empty_levels, find
from ddviz.compute.foundranges import LogAxes, log_axes, shown_auto, widened
from ddviz.compute.hist import bin_index, count_query, edges, histograms
from ddviz.compute.lines import VALUE as LINE_VALUE
from ddviz.compute.lines import LinePixels, line_frame, line_pixels
from ddviz.compute.missing import (
    drawn_conditions,
    role_index,
)
from ddviz.compute.plotscan import plot_scan
from ddviz.compute.refstats import group_stats
from ddviz.compute.rowfilter import filter_conditions
from ddviz.compute.selection import selection_columns, selection_filter
from ddviz.compute.smooth import bin_query, fit_lines
from ddviz.compute.stacked import (
    OUTLIER,
    ROWS,
    TOP,
    marker_boxes,
    stack_frame,
    stacked_bins,
)
from ddviz.compute.stacks import pair_axes
from ddviz.shared.axisscale import (
    values,
)
from ddviz.shared.keys import BinGrid
from ddviz.shared.layout import AxisGrid, GridLayout
from ddviz.shared.scatter import (
    LINE_METHODS,
    PSEUDO_COLUMNS,
    Bars,
    Boxes,
    Hists,
    RefStats,
    ScatterSpec,
    Smooths,
    filter_reads,
)

KEY = "__key"
COUNT = "__n"
INDEX = "__idx"

# Rows a pair's bins are aggregated from at a time (`_binned`). The peak of a
# streaming group_by with many groups grows with its rows: binning x against
# y with about 700K non-empty bins peaked at 2.34GB on 100M rows and 4.17GB
# on 200M in one query, against 1.53GB and 1.57GB 25M rows at a time, in
# about the same time (2.2s and 1.9s on 200M rows). 10M rows at a time
# peaked a little lower (1.50GB on 200M) but reads the files in more passes.
# The values of the representative rows are read as many rows at a time
# (`_rows_of`): the hover of x, y and three roles on 100M rows peaked at
# 5.7GB in one query, against 2.6GB 25M rows at a time, in about the same
# time (Issue #728).
ROWS_PER_PASS = 25_000_000


@dataclass(frozen=True)
class Aggregation:
    """Result of `aggregate`.

    Parameters
    ----------
    grid : BinGrid
        Key space of the bins.
    layout : GridLayout
        Panels in the figure; one bin is one pixel of a panel.
    axes : AxisGrid
        Facet cell and pair of axis columns of each panel.
    x_ranges, y_ranges : list of tuple of float
        Data range of each x and each y column that the bins cover; along x
        in a panel of the x column ``xi``, bin ``i`` spans
        ``lo + i * (hi - lo) / grid.width`` onward, where ``lo, hi`` is
        ``x_ranges[xi]``. Those of a column on a log axis are positions:
        the log10 of its values (`ddviz.shared.axisscale`).
    x_auto, y_auto : list of tuple of float
        Automatic range of each x and each y column, in the same
        coordinates: a continuous axis spans the finite values (on a log
        axis, the positive ones) of its column alone among the rows that
        pass the local filter, padded (`ddviz.compute.foundranges.padded`, `padded_log_range`); a
        column without one there spans those of every row, and a
        categorical axis its bands. The histograms' bins and the smoothing
        lines span these.
    x_shown_auto, y_shown_auto : list of tuple of float
        Automatic range shown of each x and each y column: the automatic
        range widened to hold the lines and the bands of the mean plus or
        minus n standard deviations of every panel of its axis
        (`ddviz.compute.foundranges.shown_auto`; n is
        `ddviz.shared.scatter.RefStat.sigma`), the automatic range itself
        for a column without them (a categorical, log or temporal axis
        among them) and when only the selection was aggregated. A y column
        with bar charts holds 0 and the ends of every bar of its axis too
        (`ddviz.compute.foundranges.widened`). The
        overview's ranges are these, and so are a view's ranges left to the
        automatic ones.
    levels : dict
        Levels of the ``"color"``, ``"symbol"``, ``"row"`` and ``"col"``
        roles as text, in index order, as drawn: the series of every row
        (pairs of a color and a symbol level), and the facet levels
        that have rows passing the local filter; a role without a column has
        the single level None.
    all_levels : dict
        Levels of the roles (`ddviz.shared.scatter.View.levels`): those of
        `ddviz.shared.scatter.ScatterSpec.levels_of_filter` are of the rows
        of the local filter, the others (a color or symbol column that
        keeps its levels) of every row; the facet levels of `levels` are
        those of them that have rows.
    cuts : dict
        Cuts of each role in the spec's ``binned`` (`ddviz.compute.cuts`);
        those of the color are of the rows of the local filter
        (`ddviz.compute.foundcolor.color_scale`).
    color_range : tuple of float or None
        For a gradient, the finite minimum and maximum of the color column
        among the rows of the local filter (`ddviz.compute.foundcolor.color_scale`); the bins then
        also hold the color of their representative row, and so do the
        selected bins.
    axis_levels : dict
        Levels of each categorical axis column among the rows of the local
        filter, as text: the bands of its axis (`ddviz.compute.bands`).
    boxes : list of Boxes
        Box plots of each pair of `ddviz.shared.scatter.ScatterSpec.box_pairs`.
    smooths : list of Smooths
        Smoothing lines of each pair of
        `ddviz.shared.scatter.ScatterSpec.smooth_pairs`.
    hists : list of Hists
        Histograms behind the points of each pair of
        `ddviz.shared.scatter.ScatterSpec.hist_pairs` (`ddviz.compute.hist`).
    bars : list of Bars
        Bar charts of each pair of
        `ddviz.shared.scatter.ScatterSpec.bar_pairs` (`ddviz.compute.barstats`);
        none when only the selection was aggregated.
    ref_stats : list of RefStats
        Statistics of the reference lines of each pair and role whose
        column is in `ddviz.shared.scatter.ScatterSpec.ref_stats`, over the
        rows each panel draws (`ddviz.compute.refstats`); none when only
        the selection was aggregated.
    lines : LinePixels
        The pixels the lines of each pair of
        `ddviz.shared.scatter.ScatterSpec.line_pairs` cover, one pixel wide
        (`ddviz.compute.lines`); the ranks run on over the pairs. None
        when only the selection was aggregated.
    line_values : polars.Series or None
        For a gradient's lines, the color of each row of every pair's lines
        by rank: item ``r - 1`` colors the pixels of rank ``r``.
    bins : polars.DataFrame or None
        One row per non-empty bin, sorted by `KEY`: the key, the number of
        rows in the bin (`COUNT`), the representative row's index (`INDEX`,
        the largest row index in the bin), whether the bin holds an outlier
        of a box plot over points (`OUTLIER`) and its hover columns. None
        when only the selection was aggregated.
    selected : polars.DataFrame or None
        For a spec with a selection, the bins of the selected rows in every
        panel (`KEY` and `COUNT`), sorted by key.
    selected_rows : int or None
        For a spec with a selection, the number of selected rows; a row in
        several panels counts once.
    selected_hists : list of Hists
        For the histograms of x alone (`ddviz.shared.scatter.ScatterSpec.hist_only`)
        with a selection, the histograms of the selected rows, in the bins
        of `hists`; none otherwise.
    nonpositive : list of tuple of str
        The role (``"x"`` or ``"y"``) and the name of each column on a log
        axis with a finite value that is not positive among the rows of
        the local filter: rows not drawn in its panels.
    empty_levels : dict or None
        For a view of another filter than the overview's, the index of each
        level without a row among the rows of the filter of the color and
        symbol roles that keep the levels of every row
        (`ddviz.compute.found.empty_levels`); None otherwise, and when only
        the selection was aggregated.
    """

    grid: BinGrid
    layout: GridLayout
    axes: AxisGrid
    x_ranges: list[tuple[float, float]]
    y_ranges: list[tuple[float, float]]
    x_auto: list[tuple[float, float]]
    y_auto: list[tuple[float, float]]
    x_shown_auto: list[tuple[float, float]]
    y_shown_auto: list[tuple[float, float]]
    levels: dict[str, list]
    all_levels: dict[str, list]
    bins: pl.DataFrame | None
    selected: pl.DataFrame | None = None
    selected_rows: int | None = None
    selected_hists: list[Hists] = field(default_factory=list)
    cuts: dict[str, dict] = field(default_factory=dict)
    color_range: tuple[float, float] | None = None
    axis_levels: dict[str, list[str]] = field(default_factory=dict)
    boxes: list[Boxes] = field(default_factory=list)
    smooths: list[Smooths] = field(default_factory=list)
    hists: list[Hists] = field(default_factory=list)
    bars: list[Bars] = field(default_factory=list)
    ref_stats: list[RefStats] = field(default_factory=list)
    nonpositive: list[tuple[str, str]] = field(default_factory=list)
    lines: LinePixels | None = None
    line_values: pl.Series | None = None
    empty_levels: dict[str, list[int]] | None = None


def _bin_expr(value: pl.Expr, bounds: tuple[float, float], n: int) -> pl.Expr:
    """Return the bin index of a position over `bounds` split into `n` bins."""
    lo, hi = bounds
    scaled = (value - lo) * (n / (hi - lo))
    return scaled.floor().clip(0, n - 1).cast(pl.Int64)


def _binned(
    scan: pl.LazyFrame, rows: int, query: Callable[[pl.LazyFrame], pl.LazyFrame]
) -> pl.DataFrame:
    """Return the bins of `query` over `scan`, `ROWS_PER_PASS` rows at a time.

    Parameters
    ----------
    scan : polars.LazyFrame
        The rows, with their row index `INDEX` (`ddviz.compute.plotscan.plot_scan`): a slice keeps the
        index of the whole scan, so the representative row of a bin is the
        same row whichever slice it is in.
    rows : int
        Rows of `scan`.
    query : callable
        Turns rows into their bins: `KEY`, `COUNT` (UInt32) and the largest
        `INDEX` of each key.

    Returns
    -------
    polars.DataFrame
        The bins of all the rows, one per key, in no particular order.
    """
    found = None
    for start in range(0, max(rows, 1), ROWS_PER_PASS):
        part = query(scan.slice(start, ROWS_PER_PASS)).collect(engine="streaming")
        if found is not None:
            part = (
                pl.concat([found, part])
                .group_by(KEY)
                .agg(pl.col(COUNT).sum().cast(pl.UInt32), pl.col(INDEX).max())
            )
        found = part
    # `range` has a pass at least, so a part is always found.
    assert found is not None
    return found


def _index(spec: ScatterSpec, found: Found, role: str) -> pl.Expr:
    """Return the index of each row's level of a role among the drawn levels."""
    return role_index(
        spec, role, found.levels[role], found.all_levels[role], found.cuts.get(role)
    )


@dataclass(frozen=True)
class _Drawn:
    """What every stage after the levels shares: the spec, what was found, the panels and the expressions of each row."""

    spec: ScatterSpec
    found: Found
    logs: LogAxes
    # The columns of the color, symbol, row and col.
    used: list[str]
    axes: AxisGrid
    layout: GridLayout
    grid: BinGrid
    # The panel's row and col of each row, placed (`AxisGrid.place`).
    row: pl.Expr
    col: pl.Expr
    # The facet cell of a box: the drawn row and col levels.
    row_level: pl.Expr
    col_level: pl.Expr
    series: pl.Expr
    # The boxes of the markers of each symbol level (`marker_boxes`).
    marker_box: tuple

    def index(self, role: str) -> pl.Expr:
        """Return the index of each row's level of a role among the drawn levels."""
        return _index(self.spec, self.found, role)

    def box_groups(self, x_col: str) -> BoxGroups:
        """Return the boxes of the pairs of an x column."""
        return BoxGroups(
            len(self.found.levels["row"]),
            len(self.found.levels["col"]),
            len(self.found.axis_levels[x_col]),
            self.grid.n_series,
        )

    def group(self, x_col: str) -> pl.Expr:
        """Return each row's box among those of a pair: its facet cell, x level and series."""
        level = level_index(x_col, self.found.axis_levels[x_col])
        return self.box_groups(x_col).key(
            self.row_level, self.col_level, level, self.series
        )


class _RowCount:
    """The rows of the plot, counted once from the files' footers."""

    def __init__(self, spec: ScatterSpec) -> None:
        self._spec = spec
        self._rows: int | None = None

    def __call__(self) -> int:
        """Return the rows of the plot, counting them on the first call."""
        if self._rows is None:
            # Any column read from files: the pseudo columns have none.
            column = next(c for c in [*self._spec.x, *self._spec.y] if c not in PSEUDO_COLUMNS)
            self._rows = plot_scan(self._spec, [column]).select(pl.len()).collect().item()
        return self._rows


def _rows_of(
    spec: ScatterSpec, columns: list[str], index: pl.DataFrame, n_rows: _RowCount
) -> pl.DataFrame:
    """Return the values of `columns` in the rows `index` names, `ROWS_PER_PASS` rows of the plot at a time.

    Parameters
    ----------
    spec : ScatterSpec
        The plot.
    columns : list of str
        The columns to read; one given twice is read once.
    index : polars.DataFrame
        The rows to read: their row index `INDEX`, one column.
    n_rows : _RowCount
        The rows of the plot.

    Returns
    -------
    polars.DataFrame
        `INDEX` and `columns` of the rows, in no particular order.
    """
    columns = list(dict.fromkeys(columns))
    parts = [
        plot_scan(spec, columns, INDEX)
        .slice(start, ROWS_PER_PASS)
        .join(index.lazy(), on=INDEX, how="semi")
        .select(INDEX, *columns)
        .collect(engine="streaming")
        for start in range(0, max(n_rows(), 1), ROWS_PER_PASS)
    ]
    return pl.concat(parts)


def _drawn(spec: ScatterSpec, found: Found, logs: LogAxes, used: list[str]) -> _Drawn:
    """Return the panels of the drawn levels and the expressions of each row's panel and series."""
    levels = found.levels
    axes, layout = spec.facet_layout(levels)
    grid = BinGrid(
        n_panels=layout.nrow * layout.ncol,
        n_series=len(levels["color"]) * len(levels["symbol"]),
        width=layout.panel_width,
        height=layout.panel_height,
    )
    row_level, col_level = _index(spec, found, "row"), _index(spec, found, "col")
    # A series is a pair of a color level and a symbol level.
    series = _index(spec, found, "color") * len(levels["symbol"]) + _index(
        spec, found, "symbol"
    )
    # The panel of a wrapped level is its index (`AxisGrid`).
    row, col = axes.place(row_level, col_level)
    marker_box = marker_boxes(
        spec.marker_shapes(levels["symbol"]), spec.marker_sizes(levels["symbol"])
    )
    return _Drawn(
        spec=spec,
        found=found,
        logs=logs,
        used=used,
        axes=axes,
        layout=layout,
        grid=grid,
        row=row,
        col=col,
        row_level=row_level,
        col_level=col_level,
        series=series,
        marker_box=marker_box,
    )


def aggregate(
    spec: ScatterSpec,
    progress: Callable[[str], None] = lambda _: None,
    selection_only: bool = False,
) -> Aggregation:
    """Aggregate a scatter plot into pixel bins and pick their representative rows.

    Each pair of an x and a y column is a panel of each facet cell
    (`ddviz.shared.layout.AxisGrid`); a row is in the panels of the pairs whose x
    and y it has; a wrapped spec lays its col levels out in rows instead.
    The pairs are aggregated one after another in this
    process. A panel leaves out
    rows with a null or non-finite x or y, and for a view, rows outside the
    ranges of its columns; every panel leaves out rows with a null color,
    symbol, row or col, and rows the local filter leaves out (`ddviz.compute.rowfilter`).
    What the plot draws follows the rows of the local filter: the overview
    finds the levels of the categorical roles and axes among them
    (`ddviz.compute.foundlevels.found_levels`; a color or symbol column that keeps its levels has
    those of every row, `ddviz.compute.foundlevels.overview`), and spans the automatic ranges shown of its
    filter (`Aggregation.x_shown_auto`), found after the statistics of the
    reference lines; a view takes the levels from the spec,
    but for those of another filter it finds again, and its ranges but for
    those it leaves to the automatic ones shown. With a filter, the facet levels
    left without rows are then dropped, with their panels
    (`ddviz.compute.foundlevels.facet_levels`), unless the view already knows the facet levels of
    its filter.

    With a selection, the selected rows are also aggregated into bins of
    their own, in every panel (`ddviz.compute.selection.selection_filter`);
    in the histograms of x alone, they are counted in the bins of the
    histograms instead (`Aggregation.selected_hists`).

    Parameters
    ----------
    spec : ScatterSpec
        What to aggregate.
    progress : callable
        Called with the name of each stage as it starts.
    selection_only : bool
        Aggregate only the selection, for the layer of a result already
        drawn; the spec must have a view (its levels and ranges) and a
        selection.

    Returns
    -------
    Aggregation
        The bins.

    Raises
    ------
    ValueError
        When a column has more levels than a role it is on allows
        (`ddviz.compute.foundlevels.check_levels`); `FilteredLevelsError` for a column past a limit
        among the rows of the filter (`ddviz.compute.foundlevels.found_levels`).
    """
    roles, used = _roles(spec)
    logs = _log_axes(spec, selection_only)
    found = find(spec, roles, logs, progress)
    drawn = _drawn(spec, found, logs, used)
    boxes = _all_boxes(drawn, progress)
    boxes_of = {(b.x, b.y): b for b in boxes}
    smooths = _all_smooths(drawn, progress)
    hists = _all_hists(drawn, progress)
    lines = line_values = None
    ref_stats = []
    bars = []
    x_shown, y_shown = found.x_auto, found.y_auto
    if not selection_only:
        bars = _all_bars(drawn, progress)
        ref_stats = _all_ref_stats(drawn, progress)
        x_shown, y_shown = _shown_auto(spec, found, ref_stats, bars)
        # The points span the automatic ranges shown (`_shown_ranges`).
        drawn = replace(drawn, found=_shown_ranges(spec, found, x_shown, y_shown))
        lines, line_values = _lines(drawn, progress)
    n_rows = _RowCount(spec)

    bins = None
    if not selection_only:
        progress("bins")
        bins = _all_pairs(
            drawn,
            boxes_of,
            n_rows,
            filter_conditions(spec.filters),
            filter_reads(spec.filters),
        )
        progress("rows")
        rows = _rows_of(spec, spec.hover, bins.select(INDEX), n_rows)
        bins = bins.join(rows, on=INDEX, how="left", maintain_order="left")
    selected = selected_rows = None
    selected_hists = []
    if spec.selection is not None:
        progress("selection")
        conditions = selection_filter(spec, INDEX)
        columns = selection_columns(spec)
        if spec.hist_only():
            selected_hists = [
                _hists(drawn, xi, 0, conditions, columns) for xi in range(len(spec.x))
            ]
        selected = _all_pairs(drawn, boxes_of, n_rows, conditions, columns)
        if spec.gradient:
            # The top selected row of each bin colors it, as in the result.
            colors = _rows_of(spec, [spec.color], selected.select(INDEX), n_rows)
            selected = selected.join(
                colors, on=INDEX, how="left", maintain_order="left"
            )
            selected = selected.select(KEY, COUNT, INDEX, spec.color)
        else:
            selected = selected.select(KEY, COUNT)
        selected_rows = (
            plot_scan(spec, columns, INDEX)
            .filter(*conditions)
            .select(pl.len())
            .collect(engine="streaming")
            .item()
        )
    return Aggregation(
        grid=drawn.grid,
        layout=drawn.layout,
        axes=drawn.axes,
        x_ranges=drawn.found.x_ranges,
        y_ranges=drawn.found.y_ranges,
        x_auto=found.x_auto,
        y_auto=found.y_auto,
        x_shown_auto=x_shown,
        y_shown_auto=y_shown,
        levels=found.levels,
        all_levels=found.all_levels,
        bins=bins,
        selected=selected,
        selected_rows=selected_rows,
        selected_hists=selected_hists,
        cuts=found.cuts,
        color_range=found.color_range,
        axis_levels=found.axis_levels,
        boxes=boxes,
        smooths=smooths,
        hists=hists,
        bars=bars,
        ref_stats=ref_stats,
        nonpositive=logs.nonpositive,
        lines=lines,
        line_values=line_values,
        empty_levels=None
        if selection_only
        else empty_levels(spec, roles, found.all_levels, progress),
    )


@dataclass(frozen=True)
class Statistics:
    """Result of `statistics`.

    Parameters
    ----------
    levels, all_levels, cuts : dict
        As in `Aggregation`: the drawn levels the indices of the boxes and
        bars point into, the levels of the roles, and the cuts of the
        binned roles.
    axis_levels : dict
        The levels of each categorical axis column, as text, the x levels
        of the boxes and bars point into.
    boxes : list of Boxes
        The box plots of each pair that has them.
    bars : list of Bars
        The bar charts of each pair that has them.
    """

    levels: dict[str, list]
    all_levels: dict[str, list]
    cuts: dict[str, dict]
    axis_levels: dict[str, list[str]]
    boxes: list[Boxes]
    bars: list[Bars]


def statistics(spec: ScatterSpec, progress: Callable[[str], None] = lambda _: None) -> Statistics:
    """Return the box plots and bar charts of a plot, as `aggregate` finds them, and the levels they are of; nothing else is aggregated.

    Those of an overview that carries what an open result found
    (`ddviz.shared.scatter.ScatterSpec.carried`) are that result's, not
    found again.

    Parameters
    ----------
    spec : ScatterSpec
        The plot, without a view.
    progress : callable
        Called with the name of each stage as it starts.

    Returns
    -------
    Statistics
        The boxes and bars, with their levels.
    """
    roles, used = _roles(spec)
    logs = _log_axes(spec, selection_only=False)
    found = find(spec, roles, logs, progress)
    drawn = _drawn(spec, found, logs, used)
    return Statistics(
        levels=found.levels,
        all_levels=found.all_levels,
        cuts=found.cuts,
        axis_levels=found.axis_levels,
        boxes=_all_boxes(drawn, progress),
        bars=_all_bars(drawn, progress),
    )


def _roles(spec: ScatterSpec) -> tuple[dict[str, str | None], list[str]]:
    """Return the column of the color, symbol, row and col roles (None without one), and the columns of them, once each."""
    roles = {
        "color": spec.color,
        "symbol": spec.symbol,
        "row": spec.row,
        "col": spec.col,
    }
    return roles, list(dict.fromkeys(c for c in roles.values() if c is not None))


def _log_axes(spec: ScatterSpec, selection_only: bool) -> LogAxes:
    """Return what the rows of the local filter hold for the log axes (`ddviz.compute.foundranges.log_axes`).

    None for a selection's layer, which keeps the ranges of its result. An
    overview that carries what an open result found
    (`ddviz.shared.scatter.ScatterSpec.carried`), and a view that carries
    both the axes with a value not positive
    (`ddviz.shared.scatter.View.nonpositive`) and the automatic ranges,
    take those axes from it and need no positive range: the automatic
    ranges are not found again (`ddviz.compute.found.find`).
    """
    if selection_only:
        return LogAxes({}, [])
    view = spec.view
    if view is None and spec.carried is not None:
        return LogAxes({}, [(role, column) for role, column in spec.carried.nonpositive])
    if (
        view is not None
        and view.nonpositive is not None
        and view.x_auto is not None
        and view.y_auto is not None
    ):
        return LogAxes({}, [(role, column) for role, column in view.nonpositive])
    return log_axes(spec)


def _shown_auto(
    spec: ScatterSpec, found: Found, ref_stats: list[RefStats], bars: list[Bars]
) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Return the automatic ranges shown of the x and the y columns (`Aggregation.x_shown_auto`).

    Of the lines of the standard deviations of the numeric columns on a
    linear axis; the spec asks for none of a categorical or temporal column
    (`ddviz.server.plan.scatter_spec`). A y column with bar charts (on a
    linear axis: `ddviz.shared.scatter.ScatterSpec.bar_pairs`) then holds 0
    and the ends of every bar of its panels, so that each bar is drawn
    whole from 0, and the ends of their error bars; of stacked bars
    (``"stack"``), the top of the positive values and the bottom of the
    negative ones stacked in each facet cell and level (`_bar_ends`).
    """

    def sigma(logs: list[str]) -> dict[str, float]:
        return {
            r.column: r.sigma
            for r in spec.ref_stats
            if r.column not in logs and r.column not in spec.categorical
        }

    y_shown = shown_auto(spec.y, "y", found.y_auto, ref_stats, sigma(spec.log_y))
    ends: dict[str, list[float]] = {}
    stacked = spec.bar is not None and spec.bar.position == "stack"
    for pair in bars:
        ends.setdefault(pair.y, [0.0]).extend(_bar_ends(pair.values, stacked))
    return (
        shown_auto(spec.x, "x", found.x_auto, ref_stats, sigma(spec.log_x)),
        [
            widened(shown, min(ends[y]), max(ends[y])) if y in ends else shown
            for y, shown in zip(spec.y, y_shown, strict=True)
        ],
    )


def _bar_ends(values: list[list], stacked: bool) -> list[float]:
    """Return the ends of the bars of a pair (`ddviz.shared.scatter.Bars.values`) away from 0.

    Each bar's value and the ends of its error bar, or with `stacked` the
    sum of the positive values and that of the negative ones of each facet
    cell and level: the top and the bottom of its stack. A value that is not
    finite has no bar.
    """
    finite = [b for b in values if math.isfinite(b[5])]
    if not stacked:
        return [
            end
            for b in finite
            for end in b[5:8]
            if end is not None and math.isfinite(end)
        ]
    stacks: dict[tuple[float, float, float], list[float]] = {}
    for row, col, level, _series, _n, value, *_ in finite:
        stack = stacks.setdefault((row, col, level), [0.0, 0.0])
        stack[1 if value < 0 else 0] += value
    return [end for stack in stacks.values() for end in stack]


def _shown_ranges(
    spec: ScatterSpec,
    found: Found,
    x_shown: list[tuple[float, float]],
    y_shown: list[tuple[float, float]],
) -> Found:
    """Return what was found with the ranges the points span: the automatic ranges shown for the overview, and for a view's columns without a range given; the ranges given stay."""
    if spec.view is None:
        return replace(found, x_ranges=x_shown, y_ranges=y_shown)

    def ranges(
        given: list, drawn: list[tuple[float, float]], shown: list[tuple[float, float]]
    ) -> list[tuple[float, float]]:
        return [s if g is None else d for g, d, s in zip(given, drawn, shown, strict=True)]

    return replace(
        found,
        x_ranges=ranges(spec.view.x_ranges, found.x_ranges, x_shown),
        y_ranges=ranges(spec.view.y_ranges, found.y_ranges, y_shown),
    )


def _all_boxes(drawn: _Drawn, progress: Callable[[str], None]) -> list[Boxes]:
    """Return the box plots of each pair that has them: those the view knows, the others over the drawn rows that pass the local filter."""
    spec = drawn.spec
    known_boxes_of = {(b.x, b.y): b for b in drawn.found.known_boxes}
    boxes = []
    pairs_with_boxes = spec.box_pairs()
    started = False
    for y_col in spec.y:
        for x_col in spec.x:
            if (x_col, y_col) not in pairs_with_boxes:
                continue
            if (x_col, y_col) in known_boxes_of:
                boxes.append(known_boxes_of[x_col, y_col])
                continue
            if not started:
                progress("boxes")
                started = True
            value = pl.col(y_col).cast(pl.Float64)
            frame = (
                plot_scan(spec, _kept_columns(spec, [x_col, y_col, *drawn.used]))
                .filter(
                    pl.col(x_col).is_not_null(),
                    # On a log axis, the box of the positive values.
                    on_axis(value, y_col in spec.log_y),
                    *_kept(spec),
                )
                .select(drawn.group(x_col).alias(GROUP), value.alias(VALUE))
            )
            boxes.append(
                _boxes(x_col, y_col, box_stats(frame), drawn.box_groups(x_col))
            )
    return boxes


def _all_bars(drawn: _Drawn, progress: Callable[[str], None]) -> list[Bars]:
    """Return the bar charts of each pair that has them: those the view knows, the others over the rows of the pair's box plots (`ddviz.compute.barstats`).

    A bar is a group of the box plots (`_Drawn.group`): the rows that pass
    the local filter with a drawn color, symbol, row and col, an x not null
    and a finite y, whether the points are drawn or not. One query a pair.
    """
    spec = drawn.spec
    pairs = spec.bar_pairs()
    if not pairs:
        return []
    known_of = {(b.x, b.y): b for b in drawn.found.known_bars}
    stat, error = spec.bar.stat, spec.bar.error
    found = []
    started = False
    for y_col in spec.y:
        for x_col in spec.x:
            if (x_col, y_col) not in pairs:
                continue
            known = known_of.get((x_col, y_col))
            if known is not None and (known.stat, known.error) == (stat, error):
                found.append(known)
                continue
            if not started:
                progress("bar")
                started = True
            value = pl.col(y_col).cast(pl.Float64)
            frame = (
                plot_scan(spec, _kept_columns(spec, [x_col, y_col, *drawn.used]))
                .filter(pl.col(x_col).is_not_null(), value.is_finite(), *_kept(spec))
                .select(drawn.group(x_col).alias(GROUP), value.alias(VALUE))
            )
            groups = drawn.box_groups(x_col)
            stats = bar_stats(frame, stat, error)
            found.append(
                Bars(
                    x=x_col,
                    y=y_col,
                    stat=stat,
                    error=error,
                    values=[[*groups.parts(g), *stats[g]] for g in sorted(stats)],
                )
            )
    return found


def _all_smooths(drawn: _Drawn, progress: Callable[[str], None]) -> list[Smooths]:
    """Return the smoothing lines of each pair that has them: those the view knows, the others fitted again (`_smooths`)."""
    spec = drawn.spec
    known_smooths_of = {(k.x, k.y): k for k in drawn.found.known_smooths}
    smooths = []
    pairs_with_smooths = spec.smooth_pairs()
    started = False
    for y_col in spec.y:
        for xi, x_col in enumerate(spec.x):
            if (x_col, y_col) not in pairs_with_smooths:
                continue
            if (x_col, y_col) in known_smooths_of:
                smooths.append(known_smooths_of[x_col, y_col])
                continue
            if not started:
                progress("smooth")
                started = True
            if spec.smooth.method in LINE_METHODS:
                smooths.append(_straight_lines(drawn, x_col, y_col))
                continue
            # The automatic range of the filter, the overview's, whose bins
            # a view's lines keep: a view with another filter fits them
            # again over its own. On a log axis, the lines are fitted over
            # the values themselves of the positive rows (the page draws
            # them at their log10).
            bounds = values(drawn.found.x_auto[xi], x_col in spec.log_x)
            smooths.append(_smooths(drawn, x_col, y_col, bounds))
    return smooths


def _all_hists(drawn: _Drawn, progress: Callable[[str], None]) -> list[Hists]:
    """Return the histograms of each pair that has them: those the view knows, the others counted again (`_hists`)."""
    spec = drawn.spec
    pairs = spec.hist_pairs()
    if not pairs:
        return []
    known_of = {(k.x, k.y): k for k in drawn.found.known_hists}
    found = []
    started = False
    for yj, y_col in enumerate(spec.y):
        for xi, x_col in enumerate(spec.x):
            if (x_col, y_col) in known_of:
                found.append(known_of[x_col, y_col])
                continue
            if not started:
                progress("hist")
                started = True
            found.append(_hists(drawn, xi, yj))
    return found


def _hists(
    drawn: _Drawn,
    xi: int,
    yj: int,
    conditions: list[pl.Expr] | None = None,
    columns: list[str] | None = None,
) -> Hists:
    """Return the histograms of a pair over the rows its panels draw, one per facet cell and color level (`ddviz.compute.hist`).

    The rows are those of the reference lines' statistics
    (`_all_ref_stats`): through the local filter, with a drawn color,
    symbol, row and col, and an x and a y on their axes; with
    `conditions` (reading `columns`), only those of them that pass them,
    such as the selected rows. A numeric column is cut over its automatic
    range (the overview's, which a view keeps); a categorical one counts
    its levels.
    """
    spec, found = drawn.spec, drawn.found
    x_col, y_col = spec.x[xi], spec.y[yj]
    axis = spec.hist.axis
    column = x_col if axis == "x" else y_col
    read = _kept_columns(spec, [x_col, y_col, *drawn.used, *(columns or [])])
    frame = plot_scan(spec, list(dict.fromkeys(read))).filter(
        _on_its_axis(spec, x_col, spec.log_x),
        _on_its_axis(spec, y_col, spec.log_y),
        *_kept(spec),
        *(conditions or []),
    )
    if column in spec.categorical:
        levels = found.axis_levels[column]
        bins = level_index(column, levels)
        n_bins, cut = len(levels), None
    else:
        bounds = found.x_auto[xi] if axis == "x" else found.y_auto[yj]
        logs = spec.log_x if axis == "x" else spec.log_y
        value = position(pl.col(column).cast(pl.Float64), column in logs)
        bins = bin_index(value, bounds, spec.hist.bins)
        n_bins, cut = spec.hist.bins, edges(bounds, spec.hist.bins)
    n_col = len(found.levels["col"])
    cells = drawn.row_level * n_col + drawn.col_level
    counts = count_query(frame, cells, drawn.index("color"), bins).collect(
        engine="streaming"
    )
    return Hists(
        x=x_col,
        y=y_col,
        axis=axis,
        edges=cut,
        levels=None if cut is not None else n_bins,
        counts=histograms(counts, n_bins, n_col),
    )


def _all_ref_stats(drawn: _Drawn, progress: Callable[[str], None]) -> list[RefStats]:
    """Return the statistics of the reference lines of each pair and role whose column asks for them: those the view knows, the others over the rows each panel draws (`ddviz.compute.refstats`).

    A panel's rows are those it draws as points, whether the points are
    drawn or not, as its smoothing lines': the rows that pass the local
    filter with a drawn color, symbol, row and col, and an x and a y on
    their axes (finite, and positive on a log axis; a categorical one not
    null). A categorical axis column has none.
    """
    spec = drawn.spec
    asked = {r.column: r for r in spec.ref_stats if r.column not in spec.categorical}
    if not asked:
        return []
    known_of = {(k.x, k.y, k.role): k for k in drawn.found.known_ref_stats}
    n_col = len(drawn.found.levels["col"])
    cells = drawn.row_level * n_col + drawn.col_level
    found = []
    started = False
    for y_col in spec.y:
        for x_col in spec.x:
            for role, column in (("x", x_col), ("y", y_col)):
                if column not in asked:
                    continue
                if (x_col, y_col, role) in known_of:
                    found.append(known_of[x_col, y_col, role])
                    continue
                if not started:
                    progress("ref_stats")
                    started = True
                frame = (
                    plot_scan(spec, _kept_columns(spec, [x_col, y_col, *drawn.used]))
                    .filter(
                        _on_its_axis(spec, x_col, spec.log_x),
                        _on_its_axis(spec, y_col, spec.log_y),
                        *_kept(spec),
                    )
                    .select(
                        cells.alias(GROUP), pl.col(column).cast(pl.Float64).alias(VALUE)
                    )
                )
                stats = group_stats(frame, asked[column])
                found.append(
                    RefStats(
                        x=x_col,
                        y=y_col,
                        role=role,
                        stats=[[c // n_col, c % n_col, *stats[c]] for c in sorted(stats)],
                    )
                )
    return found


def _on_its_axis(spec: ScatterSpec, column: str, logs: list[str]) -> pl.Expr:
    """Return whether each row has a place on the axis of a column: a level of a categorical one, else `on_axis`."""
    if column in spec.categorical:
        return pl.col(column).is_not_null()
    return on_axis(pl.col(column).cast(pl.Float64), column in logs)


def _pair(
    drawn: _Drawn,
    boxes_of: dict[tuple[str, str], Boxes],
    n_rows: _RowCount,
    xi: int,
    yj: int,
    extra: list[pl.Expr],
    extra_columns: list[str],
) -> pl.DataFrame:
    """Return the bins of the panels of one pair of axis columns, of the rows `extra` keeps."""
    spec, grid, found = drawn.spec, drawn.grid, drawn.found
    x_col, y_col = spec.x[xi], spec.y[yj]
    outlier = pl.lit(True)
    lines_only = (x_col, y_col) in spec.line_pairs() and not (
        (x_col, y_col) in spec.box_pairs()
    )
    if lines_only or spec.draws_points(x_col, y_col):
        # Two numeric axes: the stacks place the points of a categorical
        # one. A pair of lines without points keeps the bins of its rows
        # for the hover and the selection, a categorical x's at the centers
        # of its bands; its images leave them out
        # (`ddviz.compute.tasks.plot`), and its rows do not stack.
        if x_col in spec.categorical:
            x = level_index(x_col, found.axis_levels[x_col]).cast(pl.Float64)
        else:
            x = pl.col(x_col).cast(pl.Float64)
        y = pl.col(y_col).cast(pl.Float64)
    elif (x_col, y_col) not in spec.box_pairs():
        # Only the smoothing lines or the histograms: no row is drawn as a
        # point. The rows keep no bins either.
        if x_col in spec.categorical:
            x = level_index(x_col, found.axis_levels[x_col]).cast(pl.Float64)
        else:
            x = pl.col(x_col).cast(pl.Float64)
        if y_col in spec.categorical:
            y = level_index(y_col, found.axis_levels[y_col]).cast(pl.Float64)
        else:
            y = pl.col(y_col).cast(pl.Float64)
        outlier = pl.lit(False)
    else:
        # Only the outliers, spread in the slot of their series' box.
        y = pl.col(y_col).cast(pl.Float64)
        x = outlier_position(
            x_col,
            found.axis_levels[x_col],
            drawn.series,
            grid.n_series,
            jitter(INDEX, JITTER_X),
        )
        outlier = _is_outlier(drawn, boxes_of, x_col, y_col)
    # Positions on the axes: the log10 of a value on a log axis; the
    # outliers above are of the values themselves.
    x = position(x, x_col in spec.log_x)
    y = position(y, y_col in spec.log_y)
    key = grid.pack(
        drawn.axes.panel(drawn.row, drawn.col, xi, yj),
        drawn.series,
        _bin_expr(y, found.y_ranges[yj], grid.height),
        _bin_expr(x, found.x_ranges[xi], grid.width),
    )
    valid = drawn_conditions(spec)

    def query(rows: pl.LazyFrame) -> pl.LazyFrame:
        return (
            rows.filter(
                within(x, *found.x_ranges[xi]),
                within(y, *found.y_ranges[yj]),
                *valid,
                *extra,
            )
            # The group, like the key, reads the drawn facet levels: only
            # the rows kept above have one.
            # Whether a row is an outlier of its box plot, or any row of a
            # pair whose panels draw points.
            .select(key.alias(KEY), pl.col(INDEX), outlier.alias(OUTLIER))
            .filter(pl.col(OUTLIER))
            .group_by(KEY)
            .agg(pl.len().alias(COUNT), pl.col(INDEX).max())
        )

    # The slices are of the scan, before the filter: each holds the same
    # rows whatever the filter keeps.
    return _binned(
        plot_scan(spec, [x_col, y_col, *drawn.used, *extra_columns], INDEX),
        n_rows(),
        query,
    )


def _stacked(
    drawn: _Drawn,
    boxes_of: dict[tuple[str, str], Boxes],
    xi: int,
    yj: int,
    extra: list[pl.Expr],
    extra_columns: list[str],
) -> pl.DataFrame:
    """Return the bins of a pair with a categorical axis drawing points (`ddviz.compute.stacked`).

    Under box plots, `OUTLIER` marks the bins holding an outlier of its box;
    the page draws them at the points' opacity, the rest faded.
    """
    spec, grid, axes, levels = drawn.spec, drawn.grid, drawn.axes, drawn.found.levels
    x_ranges, y_ranges = drawn.found.x_ranges, drawn.found.y_ranges
    x_col, y_col = spec.x[xi], spec.y[yj]
    x, y = pair_axes(
        spec, x_col, y_col, x_ranges[xi], y_ranges[yj], grid.width, grid.height
    )
    columns = _kept_columns(spec, [x_col, y_col, *drawn.used, *extra_columns])
    n_col = len(levels["col"])
    panels = []
    for cell in range(len(levels["row"]) * n_col):
        r, c = axes.place(*divmod(cell, n_col))
        panels.append(axes.panel(r, c, xi, yj))
    frame, coordinates = stack_frame(
        spec.scan_files(columns),
        INDEX,
        x_col,
        y_col,
        x,
        y,
        drawn.found.axis_levels,
        _kept(spec),
        drawn.row_level * n_col + drawn.col_level,
        panels,
        drawn.series,
        drawn.index("symbol"),
        drawn.marker_box,
        extra,
        _is_outlier(drawn, boxes_of, x_col, y_col)
        if (x_col, y_col) in spec.box_pairs()
        else None,
    )
    return stacked_bins(frame, x, y, grid, INDEX, coordinates).select(
        KEY,
        pl.col(ROWS).cast(pl.UInt32).alias(COUNT),
        pl.col(TOP).cast(pl.get_index_type()).alias(INDEX),
        OUTLIER,
    )


def _is_outlier(
    drawn: _Drawn, boxes_of: dict[tuple[str, str], Boxes], x_col: str, y_col: str
) -> pl.Expr:
    """Return whether each row of a pair of box plots is an outlier of its box, of the values themselves."""
    groups = drawn.box_groups(x_col)
    stats = _group_stats(boxes_of[x_col, y_col], groups)
    y = pl.col(y_col).cast(pl.Float64)
    return is_outlier(y, drawn.group(x_col), fences(stats, groups.size))


def _all_pairs(
    drawn: _Drawn,
    boxes_of: dict[tuple[str, str], Boxes],
    n_rows: _RowCount,
    extra: list[pl.Expr],
    extra_columns: list[str],
) -> pl.DataFrame:
    """Return the bins of every pair."""
    spec = drawn.spec
    categorical = set(spec.categorical)
    # One query per pair, one after another: the pairs' panels differ, so
    # their keys do too. One query over all pairs was about 10% faster but
    # its peak grew with the pairs (9 pairs of 100M rows: 9.0GB against 4.0GB).
    found = []
    for yj in range(drawn.axes.ny):
        for xi in range(drawn.axes.nx):
            x_col, y_col = spec.x[xi], spec.y[yj]
            if {x_col, y_col} & categorical and spec.draws_points(x_col, y_col):
                found.append(_stacked(drawn, boxes_of, xi, yj, extra, extra_columns))
            else:
                pair = _pair(drawn, boxes_of, n_rows, xi, yj, extra, extra_columns)
                found.append(pair.with_columns(pl.lit(False).alias(OUTLIER)))
    return pl.concat(found).sort(KEY)


def _kept(spec: ScatterSpec) -> list[pl.Expr]:
    """Return the conditions of the rows drawn that pass the local filter: `drawn_conditions` then `filter_conditions`."""
    return [*drawn_conditions(spec), *filter_conditions(spec.filters)]


def _kept_columns(spec: ScatterSpec, columns: list[str]) -> list[str]:
    """Return `columns` then the columns the local filter reads."""
    return [*columns, *filter_reads(spec.filters)]


def _lines(
    drawn: _Drawn, progress: Callable[[str], None]
) -> tuple[LinePixels, pl.Series | None]:
    """Return the pixels of the lines of each pair, over the drawn rows that pass the local filter (`ddviz.compute.lines`).

    A pair's series are its facet cells by color level; a gradient's color
    splits none, and the color of each row is kept instead. A categorical
    x joins the centers of its bands, in the order of its levels. The rows
    are aggregated (`ddviz.shared.scatter.ScatterSpec.line_aggregation`)
    before the view's ranges, so that a zoom keeps the lines as they are.
    """
    spec, grid = drawn.spec, drawn.grid
    pairs = spec.line_pairs()
    if not pairs:
        return LinePixels.empty(), None
    progress("lines")
    categorical = set(spec.categorical)
    color = drawn.index("color")
    # A gradient's lines are one series a panel; the others', one a color level.
    n_series = 1 if spec.gradient else len(drawn.found.levels["color"])
    parts, values = [], []
    offset = 0
    for yj, y_col in enumerate(spec.y):
        for xi, x_col in enumerate(spec.x):
            if (x_col, y_col) not in pairs:
                continue
            rows = plot_scan(
                spec, _kept_columns(spec, [x_col, y_col, *drawn.used]), INDEX
            ).filter(*_kept(spec))
            frame = line_frame(
                rows,
                x_col,
                y_col,
                drawn.axes.panel(drawn.row, drawn.col, xi, yj),
                pl.lit(0) if spec.gradient else color,
                n_series,
                color,
                INDEX,
                pl.col(spec.color) if spec.gradient else None,
                drawn.found.axis_levels.get(x_col) if x_col in categorical else None,
                spec.line_aggregation,
                y_col in spec.log_y,
                # Not streaming: its sort peaked at 1.34GB on 10M rows,
                # against 0.90GB in memory (`docs/spec/chart-elements.md`, "点を結ぶ線").
            ).collect()
            found = line_pixels(
                frame,
                x_col in spec.log_x,
                y_col in spec.log_y,
                drawn.found.x_ranges[xi],
                drawn.found.y_ranges[yj],
                grid.width,
                grid.height,
                n_series,
            )
            parts.append(LinePixels(found.pixel, found.layer, found.rank + offset))
            if spec.gradient:
                values.append(frame[LINE_VALUE])
            offset += frame.height
    return LinePixels.concat(parts), pl.concat(values) if values else None


def _smooths(
    drawn: _Drawn, x_col: str, y_col: str, bounds: tuple[float, float]
) -> Smooths:
    """Return the smoothing lines of a pair over the drawn rows that pass the local filter, one per facet cell and series (`ddviz.compute.smooth`)."""
    spec = drawn.spec
    frame, x, y, cells, n_col = _smooth_rows(drawn, x_col, y_col)
    bins = bin_query(frame, x, y, cells, drawn.series, bounds).collect(
        engine="streaming"
    )
    lines = [
        [cell // n_col, cell % n_col, s, xs, ys]
        for cell, s, xs, ys in fit_lines(bins, spec.smooth)
    ]
    return Smooths(x=x_col, y=y_col, lines=lines)


def _straight_lines(drawn: _Drawn, x_col: str, y_col: str) -> Smooths:
    """Return the straight lines of a pair over the same rows as its smoothing lines', one per facet cell and series, with what was fitted (`ddviz.compute.regress`)."""
    spec = drawn.spec
    frame, x, y, cells, n_col = _smooth_rows(drawn, x_col, y_col)
    sums = regress.line_sums(
        frame, x, y, cells, drawn.series, spec.smooth.coef == "spearman"
    )
    lines, fits = regress.fit_lines(
        sums, spec.smooth, x_col in spec.temporal, x_col in spec.log_x
    )
    return Smooths(
        x=x_col,
        y=y_col,
        lines=[[c // n_col, c % n_col, s, xs, ys] for c, s, xs, ys in lines],
        fits=[[c // n_col, c % n_col, s, fit] for c, s, fit in fits],
    )


def _smooth_rows(
    drawn: _Drawn, x_col: str, y_col: str
) -> tuple[pl.LazyFrame, pl.Expr, pl.Expr, pl.Expr, int]:
    """Return the rows of a pair's smoothing lines: the drawn rows that pass the local filter with x and y on their axes, their x and y, facet cell, and the facet columns."""
    spec = drawn.spec
    x = pl.col(x_col).cast(pl.Float64)
    y = pl.col(y_col).cast(pl.Float64)
    # On a log axis, only the positive values have a place to be drawn.
    frame = plot_scan(spec, _kept_columns(spec, [x_col, y_col, *drawn.used])).filter(
        on_axis(x, x_col in spec.log_x),
        on_axis(y, y_col in spec.log_y),
        *_kept(spec),
    )
    n_col = len(drawn.found.levels["col"])
    cells = drawn.row_level * n_col + drawn.col_level
    return frame, x, y, cells, n_col


def _boxes(x: str, y: str, stats: dict[int, list[float]], groups: BoxGroups) -> Boxes:
    """Return the box plots of a pair from the boxes of its groups (`_Drawn.group`)."""
    rows = [[*groups.parts(g), *stats[g]] for g in sorted(stats)]
    return Boxes(x=x, y=y, stats=rows)


def _group_stats(boxes: Boxes, groups: BoxGroups) -> dict[int, list[float]]:
    """Return the boxes of a pair by their group, as `ddviz.compute.boxes.box_stats` gives them."""
    return {
        groups.key(int(b[0]), int(b[1]), int(b[2]), int(b[3])): b[4:]
        for b in boxes.stats
    }
