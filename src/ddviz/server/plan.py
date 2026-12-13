"""Turns the graph the user built (`ddviz.server.encoding.Encoding`) into what a worker draws."""

from __future__ import annotations

import math
from collections.abc import Collection
from dataclasses import replace

from ddviz.server.encoding import Encoding
from ddviz.server.plotoptions import PlotOptions
from ddviz.shared.axisscale import parse_axis_scales
from ddviz.shared.flagexpr import ExpressionError, check_expression, missing_text
from ddviz.shared.layout import MARGIN_BOTTOM, MARGIN_LEFT, bottom_margin, left_margin
from ddviz.shared.scatter import (
    ECDF_BINS,
    HIST_AXIS,
    LINE_WIDTH,
    MAX_AXIS_LEVELS,
    MAX_LEVELS,
    ONE_BAND,
    POINT_SIZE,
    PSEUDO_COLUMNS,
    SHAPE_SIZE,
    Binning,
    ExpressionFilter,
    Filter,
    Histogram,
    LocalFilter,
    ScatterSpec,
    Smoothing,
    filter_columns,
)
from ddviz.shared.temporal import DATE_KINDS

# A numeric column on Facet column or Facet row is cut into this many intervals of
# about the same number of rows, unless it has at most this many values,
# each then a level of its own.
FACET_BINS = 5


def one_band(encoding: Encoding, numeric: dict[str, bool]) -> bool:
    """Return whether the graph draws every row in one band along x: X is empty and Y holds numeric columns only.

    Parameters
    ----------
    encoding : Encoding
        The graph.
    numeric : dict of str to bool
        Whether each column is numeric; a missing one is numeric.

    Returns
    -------
    bool
        Whether the x axis is the one band (`ddviz.shared.scatter.ONE_BAND`).
    """
    return (
        not encoding.x
        and bool(encoding.y)
        and all(numeric.get(y, True) for y in encoding.y)
    )


def hist_only(encoding: Encoding) -> bool:
    """Return whether the graph draws the histograms of its x columns alone: X holds columns and Y none.

    Its y axis is that of the counts (`ddviz.shared.scatter.HIST_AXIS`).

    Parameters
    ----------
    encoding : Encoding
        The graph.

    Returns
    -------
    bool
        Whether X holds a column and Y none.
    """
    return bool(encoding.x) and not encoding.y


def drawable(encoding: Encoding, numeric: dict[str, bool]) -> bool:
    """Return whether the graph has a figure: x and y columns, numeric y columns alone (`one_band`), or x columns alone (`hist_only`).

    Parameters
    ----------
    encoding : Encoding
        The graph.
    numeric : dict of str to bool
        Whether each column is numeric; a missing one is numeric.

    Returns
    -------
    bool
        Whether it is drawn.
    """
    return (
        bool(encoding.x and encoding.y)
        or one_band(encoding, numeric)
        or hist_only(encoding)
    )


def has_box_pair(encoding: Encoding, numeric: dict[str, bool]) -> bool:
    """Return whether a pair of the graph's axis columns can have box plots: a categorical x and a numeric y.

    Parameters
    ----------
    encoding : Encoding
        The graph.
    numeric : dict of str to bool
        Whether each column is numeric; a missing one is numeric.

    Returns
    -------
    bool
        Whether such a pair exists; the one band (`one_band`) is a
        categorical x.
    """
    return one_band(encoding, numeric) or (
        any(not numeric.get(x, True) for x in encoding.x)
        and any(numeric.get(y, True) for y in encoding.y)
    )


def has_smooth_pair(encoding: Encoding, numeric: dict[str, bool]) -> bool:
    """Return whether a pair of the graph's axis columns can have smoothing lines: a numeric x and a numeric y.

    Parameters
    ----------
    encoding : Encoding
        The graph.
    numeric : dict of str to bool
        Whether each column is numeric; a missing one is numeric.

    Returns
    -------
    bool
        Whether such a pair exists.
    """
    return any(numeric.get(x, True) for x in encoding.x) and any(
        numeric.get(y, True) for y in encoding.y
    )


def has_hist_pair(encoding: Encoding) -> bool:
    """Return whether the graph's panels can have histograms: an x column, of any kind.

    Beside a y column they lie behind the points; without one they are the
    figure (`hist_only`). The one band (`one_band`) and a graph of Y alone
    have none.

    Parameters
    ----------
    encoding : Encoding
        The graph.

    Returns
    -------
    bool
        Whether X has a column.
    """
    return bool(encoding.x)


def has_bar_pair(
    encoding: Encoding,
    numeric: dict[str, bool],
    temporal: dict[str, str],
    log_y: Collection[str],
) -> bool:
    """Return whether a pair of the graph's axis columns can have bar charts.

    The x is categorical, or the one band (`one_band`); the y numeric, not
    a date, datetime or time column (a duration is: its bars are lengths
    from 0) and on a linear axis (0 has no place on a log one).

    Parameters
    ----------
    encoding : Encoding
        The graph.
    numeric : dict of str to bool
        Whether each column is numeric; a missing one is numeric.
    temporal : dict of str to str
        The kind of each temporal column (`ddviz.shared.temporal.KINDS`).
    log_y : collection of str
        The y columns on a log axis.

    Returns
    -------
    bool
        Whether such a pair exists.
    """
    x_ok = one_band(encoding, numeric) or any(
        not numeric.get(x, True) for x in encoding.x
    )
    return x_ok and any(_bar_y(y, numeric, temporal, log_y) for y in encoding.y)


def bars_only(
    encoding: Encoding,
    numeric: dict[str, bool],
    temporal: dict[str, str],
    log_y: Collection[str],
) -> bool:
    """Return whether the graph draws bar charts alone, which the bars stacked to 100 % need.

    The elements are the bar charts alone, and every pair of the graph's
    axis columns has them (`has_bar_pair`): each x categorical, or the one
    band, and each y one that `has_bar_pair` takes. A figure of x columns
    alone (`hist_only`) draws its histograms. The parameters are those of
    `has_bar_pair`.

    Returns
    -------
    bool
        Whether every panel draws bar charts and nothing else.
    """
    if set(encoding.elements) != {"bar"} or hist_only(encoding):
        return False
    x_ok = one_band(encoding, numeric) or (
        bool(encoding.x) and all(not numeric.get(x, True) for x in encoding.x)
    )
    return (
        x_ok
        and bool(encoding.y)
        and all(_bar_y(y, numeric, temporal, log_y) for y in encoding.y)
    )


def _bar_y(
    y: str, numeric: dict[str, bool], temporal: dict[str, str], log_y: Collection[str]
) -> bool:
    """Return whether the y column `y` can have bar charts: numeric, not a date, datetime or time, on a linear axis (`has_bar_pair`)."""
    return numeric.get(y, True) and temporal.get(y) not in DATE_KINDS and y not in log_y


def has_line_pair(encoding: Encoding, numeric: dict[str, bool]) -> bool:
    """Return whether a pair of the graph's axis columns can join its points with lines: any x column and a numeric y.

    A temporal column is numeric; a categorical x joins its levels' bands
    in their order. Without an x column, there are no lines.

    Parameters
    ----------
    encoding : Encoding
        The graph.
    numeric : dict of str to bool
        Whether each column is numeric; a missing one is numeric.

    Returns
    -------
    bool
        Whether such a pair exists.
    """
    return bool(encoding.x) and any(numeric.get(y, True) for y in encoding.y)


def undrawn(
    encoding: Encoding,
    numeric: dict[str, bool],
    temporal: dict[str, str],
    log_y: Collection[str],
) -> list[str]:
    """Return the roles and elements that are placed but cannot be drawn.

    Parameters
    ----------
    encoding : Encoding
        The graph.
    numeric : dict of str to bool
        Whether each column is numeric.
    temporal : dict of str to str
        The kind of each temporal column.
    log_y : collection of str
        The y columns on a log axis.

    Returns
    -------
    list of str
        ``"box"`` without a pair of a categorical x and a numeric y
        (`has_box_pair`), ``"smooth"`` without a pair of a numeric x
        and a numeric y (`has_smooth_pair`), ``"line"`` without an x
        column and a numeric y (`has_line_pair`), ``"hist"`` without an
        x column (`has_hist_pair`), and ``"bar"`` without a pair of a
        categorical x and a numeric y on a linear axis that is not a date
        (`has_bar_pair`).
    """
    return [
        e
        for e in encoding.elements
        if (e == "box" and not has_box_pair(encoding, numeric))
        or (e == "smooth" and not has_smooth_pair(encoding, numeric))
        or (e == "line" and not has_line_pair(encoding, numeric))
        or (e == "hist" and not has_hist_pair(encoding))
        or (e == "bar" and not has_bar_pair(encoding, numeric, temporal, log_y))
    ]


def drawn_columns(encoding: Encoding) -> list[str]:
    """Return the columns a scatter plot of the graph reads.

    Parameters
    ----------
    encoding : Encoding
        The graph.

    Returns
    -------
    list of str
        The x and y columns and the color, symbol, row, col and wrap
        columns, once each.
    """
    columns = [
        *encoding.x,
        *encoding.y,
        encoding.color,
        encoding.symbol,
        encoding.row,
        encoding.col,
        encoding.wrap,
    ]
    return list(dict.fromkeys(c for c in columns if c is not None))


def parse_filters(raw: list[dict], numeric: dict[str, bool]) -> list[LocalFilter]:
    """Return the conditions of the local filter the page sent, checked.

    Parameters
    ----------
    raw : list of dict
        ``{"column", "range"}`` for a numeric column, ``{"column",
        "levels"}`` or ``{"column", "contains"}`` (a text that is not blank) for a
        categorical one; one per column. Each may hold ``"nulls"`` (bool,
        default False): whether the missing rows pass too
        (`ddviz.shared.scatter.Filter`). A numeric column may hold only
        ``"nulls": False`` (its rows that are not missing), a categorical one
        only ``"nulls": True`` or empty ``levels`` with it (its missing rows).
        ``{"expr"}`` for a filter by an expression
        (`expression_filter`), as many as sent.
    numeric : dict of str to bool
        Whether each column of the data is numeric.

    Returns
    -------
    list of LocalFilter
        The conditions.

    Raises
    ------
    ValueError
        For an unknown column, a column given twice, a condition that does
        not fit its column, or an expression `expression_filter` refuses.
    """
    filters = [
        expression_filter(item, numeric) if isinstance(item, dict) and "expr" in item else column_filter(item, numeric)
        for item in raw
    ]
    columns = [f.column for f in filters if isinstance(f, Filter)]
    if len(set(columns)) != len(columns):
        raise ValueError("one filter per column")
    return filters


def column_filter(item: object, numeric: dict[str, bool]) -> Filter:
    """Return the condition on one column's values the page sent (`parse_filters`), checked; raise `ValueError` for one that does not fit its column."""
    keys = {"column", "range", "levels", "contains", "nulls"}
    if not isinstance(item, dict) or not set(item) <= keys:
        raise ValueError(f"a filter has a column and a range, levels, contains or nulls: {item}")
    column = item.get("column")
    if column not in numeric:
        raise ValueError(f"unknown filter column: {column}")
    ok = isinstance(item.get("nulls", False), bool)
    if not ok:
        raise ValueError(f"{column}: nulls must be true or false")
    if numeric[column]:
        return _numeric_filter(column, item)
    return _categorical_filter(column, item)


def _numeric_filter(column: str, item: dict) -> Filter:
    """Return the condition on a numeric column's values (`column_filter`): a range, or its rows that are not missing."""
    bounds = item.get("range")
    if item.get("levels") is not None or item.get("contains") is not None:
        raise ValueError(f"{column} needs a range [lo, hi]")
    if bounds is None:
        if item.get("nulls") is not False:
            raise ValueError(f"{column} needs a range [lo, hi]")
        return Filter(column)
    ok = (
        isinstance(bounds, list)
        and len(bounds) == 2
        and all(isinstance(b, int | float) and math.isfinite(b) for b in bounds)
        and bounds[0] <= bounds[1]
    )
    if not ok:
        raise ValueError(f"{column} needs a range [lo, hi]")
    return Filter(column, range=[float(b) for b in bounds], nulls=item.get("nulls", False))


def _categorical_filter(column: str, item: dict) -> Filter:
    """Return the condition on a categorical column's values (`column_filter`): its levels, a text they contain, or its missing rows."""
    bounds, levels = item.get("range"), item.get("levels")
    contains, nulls = item.get("contains"), item.get("nulls", False)
    if contains is not None:
        ok = bounds is None and levels is None and isinstance(contains, str) and contains.strip()
        if not ok:
            raise ValueError(f"{column} needs a text that is not blank to contain")
        return Filter(column, contains=contains, nulls=nulls)
    if levels is None and bounds is None:
        if not nulls:
            raise ValueError(f"{column} needs a list of levels")
        return Filter(column, nulls=True)
    ok = (
        bounds is None
        and isinstance(levels, list)
        and (len(levels) > 0 or nulls)
        and all(isinstance(v, str) for v in levels)
    )
    if not ok:
        raise ValueError(f"{column} needs a list of levels")
    return Filter(column, levels=list(levels), nulls=nulls)


def expression_filter(item: dict, columns: Collection[str]) -> ExpressionFilter:
    """Return the filter by an expression the page sent, ``{"expr"}``, its text checked (Issue #633).

    The text is checked as a flag's (`ddviz.shared.flagexpr.check_expression`)
    and may read any column of the data, flag columns included; the type
    of its result is not checked here (``POST /api/filters/check`` does,
    `ddviz.server.source.Source.check_filter`): a result that is not
    Boolean fails the plot.

    Parameters
    ----------
    item : dict
        The filter as the page sent it.
    columns : collection of str
        Every column of the data.

    Returns
    -------
    ExpressionFilter
        The filter, with the columns it reads.

    Raises
    ------
    ddviz.shared.flagexpr.ExpressionError
        A `ValueError`: for keys but ``expr``, a text that is not a string,
        what `check_expression` refuses, and a column the data lacks (at its
        ``pl.col``, with a column of a close name).
    """
    expr = item.get("expr")
    if set(item) != {"expr"} or not isinstance(expr, str):
        raise ExpressionError(f"a filter by an expression has expr alone, a string: {item}")
    checked = check_expression(expr)
    for column in checked.columns:
        if column not in columns:
            raise ExpressionError(missing_text([column], columns), *checked.places[column])
    return ExpressionFilter(expr, checked.columns)


def color_kind(
    color: str | None, numeric: dict[str, bool], color_bins: Binning | None
) -> str | None:
    """Return how a color column draws: ``"gradient"``, ``"bins"`` (intervals), or None for a categorical one or none.

    Parameters
    ----------
    color : str or None
        The color column.
    numeric : dict of str to bool
        Whether each column is numeric (a temporal one is).
    color_bins : Binning or None
        How a numeric color column is cut, or None for a gradient.

    Returns
    -------
    str or None
        The kind, as `scatter_spec` makes it.
    """
    if not numeric.get(color):
        return None
    return "gradient" if color_bins is None else "bins"


def cut_roles(encoding: Encoding, numeric: dict[str, bool]) -> list[str]:
    """Return the roles cut into intervals by `FACET_BINS`: those of a numeric symbol, row and col (wrap's) column.

    Parameters
    ----------
    encoding : Encoding
        The graph.
    numeric : dict of str to bool
        Whether each column is numeric (a temporal one is).

    Returns
    -------
    list of str
        The roles, as `scatter_spec` cuts them.
    """
    col = encoding.wrap if encoding.wrap is not None else encoding.col
    return [
        role
        for role, column in (
            ("symbol", encoding.symbol),
            ("row", encoding.row),
            ("col", col),
        )
        if numeric.get(column)
    ]


def categorical_axes(encoding: Encoding, numeric: dict[str, bool]) -> list[str]:
    """Return the categorical x and y columns of a graph: those drawn in bands, one per level.

    Parameters
    ----------
    encoding : Encoding
        The graph.
    numeric : dict of str to bool
        Whether each column is numeric (a temporal one is).

    Returns
    -------
    list of str
        The columns, once each, as `scatter_spec` makes them
        `ScatterSpec.categorical`, but the one band of a graph without x,
        which is no column.
    """
    return [
        c
        for c in dict.fromkeys([*encoding.x, *encoding.y])
        if not numeric.get(c, True)
    ]


def scatter_spec(
    encoding: Encoding,
    files: dict[str, list[str]],
    width: int,
    height: int,
    colors: list[str],
    *,
    filters: list[LocalFilter] | None = None,
    numeric: dict[str, bool] | None = None,
    max_levels: int = MAX_LEVELS,
    max_axis_levels: int = MAX_AXIS_LEVELS,
    temporal: dict[str, str] | None = None,
    axis_scales: object = None,
    margin_left: int = MARGIN_LEFT,
    margin_bottom: int = MARGIN_BOTTOM,
    options: PlotOptions | None = None,
) -> ScatterSpec:
    """Return the overview scatter plot of a graph.

    Every pair of an x and a y column is drawn in a panel of each facet
    cell, colored by color and faceted by row and col. Symbol draws the
    points in a marker shape per level (`ScatterSpec.symbol`), with or
    without a color column; without one, the points have the one color. The panels of a categorical x and a numeric y have box
    plots when the elements have them (`ScatterSpec.box`), and those of a
    numeric x and a numeric y smoothing lines (`ScatterSpec.smooth`); every
    panel of an x and a y column has the histograms behind its points when
    the elements have them (`ScatterSpec.hist`), and those of a
    categorical x and a numeric y on a linear axis that is not a date bar
    charts (`ScatterSpec.bar`, `has_bar_pair`). A panel of none of these
    draws the points even without the points element. A categorical x or y column is drawn in bands, one per
    level (`ScatterSpec.categorical`); without an x column, every row lies
    in one band (`one_band`), a categorical x of its own. With x columns
    alone (`hist_only`), every panel draws only the histograms of its x
    column, whatever the elements, over the y column
    `ddviz.shared.scatter.HIST_AXIS`, the axis of the counts. A wrap column takes the col role of the spec, its levels
    wrapping into rows (`ScatterSpec.wrap`). The hover shows the drawn
    columns. The local filter's columns are read too.

    Parameters
    ----------
    encoding : Encoding
        The graph.
    files : dict of str to list of str
        Parquet files holding each drawn column and filter column: its parts
        in the column cache.
    width, height : int
        Figure size in pixels.
    colors : list of str
        Series colors as ``#rrggbb``.
    filters : list of LocalFilter, optional
        Conditions of the local filter.
    numeric : dict of str to bool, optional
        Whether each column is numeric. A numeric row, col, wrap or
        symbol column is cut into `FACET_BINS` intervals
        (`ddviz.compute.cuts`); a numeric color column is a gradient, or cut
        by the ``color_bins`` of `options`. An x or y column
        missing is numeric; the others, categorical.
    max_levels : int, optional
        Most levels a categorical color, symbol, row, col or wrap column
        may have.
    max_axis_levels : int, optional
        Most levels a categorical x or y column may have.
    temporal : dict of str to str, optional
        The kind of each temporal column (`ddviz.shared.temporal.KINDS`);
        such a column is numeric in `numeric` too.
    axis_scales : object, optional
        The scale of each placed x and y column, as the request has it
        (`ddviz.shared.axisscale.parse_axis_scales`); None for all linear.
    margin_left : int, optional
        Left margin the page asks for, in pixels; kept within the width
        (`ddviz.shared.layout.left_margin`).
    margin_bottom : int, optional
        Bottom margin the page asks for, in pixels; kept within the height
        (`ddviz.shared.layout.bottom_margin`).
    options : PlotOptions, optional
        The settings of the drawing
        (`ddviz.server.plotoptions.PlotOptions`, its attributes say how
        each is drawn); None for ``PlotOptions()``.

    Returns
    -------
    ScatterSpec
        What the worker aggregates.

    Raises
    ------
    ValueError
        When the graph is not `drawable`, or wrap has a column beside row,
        col or the n-th axes, or `axis_scales` is wrong, or the bars are
        stacked to 100 % (``"fill"``) in a graph that does not draw bar
        charts alone (`bars_only`).
    """
    numeric = numeric or {}
    options = options or PlotOptions()
    if not drawable(encoding, numeric):
        raise ValueError("x needs a column, or y numeric columns alone")
    # Without an x column, every row lies in one band; without a y column,
    # the histograms of the x columns are drawn alone, along the counts.
    only_hist = hist_only(encoding)
    x = list(encoding.x) or [ONE_BAND]
    y = [HIST_AXIS] if only_hist else list(encoding.y)
    elements = ["hist"] if only_hist else list(encoding.elements)
    log_x, log_y = parse_axis_scales(
        axis_scales, list(encoding.x), list(encoding.y), numeric, temporal or {}
    )
    wrap = encoding.wrap is not None
    if wrap and (encoding.row is not None or encoding.col is not None):
        raise ValueError("wrap cannot be placed with row or col")
    if wrap and (len(encoding.x) > 1 or len(encoding.y) > 1):
        raise ValueError("wrap cannot be placed with the n-th axes")
    col = encoding.wrap if wrap else encoding.col
    color, symbol = encoding.color, encoding.symbol
    show = dict.fromkeys(("color", "symbol", "row", "col", "wrap"), True)
    show.update(options.show_null_rows)
    null_roles = [
        role
        for role, column, setting in (
            ("color", color, "color"),
            ("symbol", symbol, "symbol"),
            ("row", encoding.row, "row"),
            ("col", col, "wrap" if wrap else "col"),
        )
        if column and show[setting]
    ]
    hover = drawn_columns(encoding)
    filters = list(filters or [])
    binned = {
        role: Binning(FACET_BINS, "rows", values_up_to=FACET_BINS)
        for role in cut_roles(encoding, numeric)
    }
    kind = color_kind(color, numeric, options.color_bins)
    gradient = kind == "gradient"
    if kind == "bins":
        binned["color"] = options.color_bins
    read = dict.fromkeys([*hover, *filter_columns(filters)])
    pseudo = {c: [] for c in (*x, *y) if c in PSEUDO_COLUMNS}
    categorical = [
        c
        for c in dict.fromkeys([*x, *y])
        if c == ONE_BAND or (c != HIST_AXIS and not numeric.get(c, True))
    ]
    axis_columns = set(x) | set(encoding.y)
    if options.bar.position == "fill" and not bars_only(
        encoding, numeric, temporal or {}, log_y
    ):
        raise ValueError("bar fills to 100 % the bar charts of a figure of them alone")
    return ScatterSpec(
        files={**{c: files[c] for c in read}, **pseudo},
        x=x,
        y=y,
        color=color,
        row=encoding.row,
        col=col,
        width=width,
        height=height,
        hover=hover,
        colors=colors,
        binned=binned,
        gradient=gradient,
        filters=filters,
        max_levels=max_levels,
        max_axis_levels=max_axis_levels,
        wrap=wrap,
        wrap_cols=options.wrap_cols if wrap else None,
        categorical=categorical,
        points="points" in elements,
        box="box" in elements and has_box_pair(encoding, numeric),
        smooth=(options.smoothing or Smoothing())
        if "smooth" in elements and has_smooth_pair(encoding, numeric)
        else None,
        hist=_histogram(
            options.histogram or Histogram(),
            only_hist,
            any(c not in categorical for c in x),
        )
        if "hist" in elements and has_hist_pair(encoding)
        else None,
        bar=options.bar
        if "bar" in elements
        and has_bar_pair(encoding, numeric, temporal or {}, log_y)
        else None,
        line_width=(options.line_width or LINE_WIDTH)
        if "line" in elements and has_line_pair(encoding, numeric)
        else None,
        line_aggregation=options.line_aggregation,
        symbol=symbol,
        shape_size=options.shape_size
        or (POINT_SIZE if symbol is None else SHAPE_SIZE),
        shape_sizes=dict(options.shape_sizes) if symbol is not None else {},
        level_shapes=dict(options.level_shapes) if symbol is not None else {},
        temporal={c: k for c, k in (temporal or {}).items() if c in read},
        null_roles=null_roles,
        log_x=log_x,
        log_y=log_y,
        margin_left=left_margin(margin_left, width),
        margin_bottom=bottom_margin(margin_bottom, height),
        keep_unfiltered_color_levels=options.keep_unfiltered_color_levels,
        keep_unfiltered_symbol_levels=options.keep_unfiltered_symbol_levels,
        keep_unfiltered_axis_levels=list(options.keep_unfiltered_axis_levels),
        ref_stats=[
            r
            for r in options.ref_stats
            if r.column in axis_columns
            and r.column not in categorical
            and r.column not in (temporal or {})
        ],
        color_scale=options.color_scale,
        kept_cuts=dict(options.cuts),
    )


def _histogram(histogram: Histogram, only_hist: bool, numeric_x: bool) -> Histogram:
    """Return how the histograms are counted and drawn.

    The histograms of x columns alone (`hist_only`) count x, whatever axis
    is set. Their ECDF is drawn only with a numeric x column (`numeric_x`),
    counted in `ECDF_BINS` (a categorical one counts its levels whatever the
    bins); else the histograms are drawn, the ECDF asked for or not.
    """
    if not only_hist:
        return replace(histogram, kind="hist")
    if histogram.kind == "ecdf" and numeric_x:
        return replace(histogram, axis="x", bins=ECDF_BINS)
    return replace(histogram, axis="x", kind="hist")
