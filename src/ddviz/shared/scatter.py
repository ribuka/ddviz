"""Scatter plot request passed from the UI server to a worker process."""

from __future__ import annotations

from collections.abc import Iterable, Mapping, Sequence
from dataclasses import asdict, dataclass, field

from ddviz.shared.layout import (
    GAP,
    MARGIN_BOTTOM,
    MARGIN_LEFT,
    WRAP_GAP,
    AxisGrid,
    GridLayout,
    facet_grid,
    grid_layout,
)
from ddviz.shared.missing import MISSING, MISSING_SHAPE
from ddviz.shared.shapes import default_shape
from ddviz.shared.temporal import DATE_KINDS

# Default of the most levels a color, symbol, row or col column may have
# (`ScatterSpec.max_levels`).
MAX_LEVELS = 100
# Default of the most levels a categorical x or y column may have
# (`ScatterSpec.max_axis_levels`). A million levels drew in about 8s at a
# peak of 1GB in the worker; more were not measured (`docs/spec/axes.md`,
# "カテゴリの軸の水準の上限").
MAX_AXIS_LEVELS = 1_000_000
# Default size in pixels of the markers (`ScatterSpec.shape_size`): the
# shapes of the symbol levels, and the filled circles of the points without
# a symbol.
SHAPE_SIZE = 7
POINT_SIZE = 5
# Default width in pixels of the lines joining the points
# (`ScatterSpec.line_width`).
LINE_WIDTH = 2
# How the lines treat the rows of one x (`ScatterSpec.line_aggregation`):
# each joined in the order of the rows, or their y's mean or median as one
# point.
LINE_AGGREGATIONS = ("raw", "mean", "median")
# The x column of a graph whose X is empty: a categorical column of one
# level, so that every row lies in one band. It is no column of the data;
# the scan makes it (`ddviz.compute.scan.scan_columns`).
ONE_BAND = "\x00one band"
# The y column of a graph whose X alone holds columns
# (`ddviz.server.plan.hist_only`): a numeric column of 0 on every row, so
# that the panels of the X columns are laid out as those of any y. Its axis
# is that of the histograms' counts, whose range the figure sets
# (`ddviz.server.figure`). It is no column of the data; the scan makes it
# (`ddviz.compute.scan.scan_columns`).
HIST_AXIS = "\x00hist axis"
# The columns of a spec that are no column of the data and are read from no
# files (``ScatterSpec.files`` holds no parts of them): what converts, keeps
# or names the columns a spec reads leaves them out.
PSEUDO_COLUMNS = frozenset({ONE_BAND, HIST_AXIS})
# Half the width of a band of a categorical axis, as a part of the step
# between levels (`ddviz.compute.bands`): the points of a band and its
# boxes lie within it.
BAND = 0.4
# Bins of the histograms behind the points (`Histogram.bins`): the default,
# the fewest and the most.
HIST_BINS = 10
HIST_BINS_MIN = 2
HIST_BINS_MAX = 1000
# Axes the histograms count (`Histogram.axis`).
HIST_AXES = ("x", "y")
# Kinds of a figure of X alone (`Histogram.kind`): the histograms, or the
# empirical cumulative distributions (ECDF) of their x columns.
HIST_KINDS = ("hist", "ecdf")
# Bins an ECDF counts over a numeric x column's automatic range, whatever
# number of bins the histograms take: finer than a panel's pixels.
ECDF_BINS = 1000
# Methods of the smoothing lines that fit a straight line to the rows
# (`ddviz.compute.regress`): least squares, least squares through a fixed
# intercept, orthogonal regression.
LINE_METHODS = ("ols", "ols_fixed", "tls")
# What the bars of a bar chart show of the y values of each group
# (`BarSpec.stat`, `ddviz.compute.barstats`): their mean, median, sum, or
# the number of rows.
BAR_STATS = ("mean", "median", "sum", "count")
# How the bars of the series of a level are placed (`BarSpec.position`):
# side by side, stacked, or stacked to 100 % of the level.
BAR_POSITIONS = ("dodge", "stack", "fill")
# The statistics whose bars can be stacked (`BarSpec.position`): those whose
# sum over the series means something.
BAR_STACKABLE = ("sum", "count")
# What the error bars of the bars of the mean span (`BarSpec.error`,
# `ddviz.compute.barstats`): none, the mean ± the standard error, ± the
# standard deviation, or its 95 % confidence interval.
BAR_ERRORS = ("none", "se", "sd", "ci95")
# Coefficients of correlation of a straight line (`Smoothing.coef`).
COEFS = ("pearson", "spearman")
# The flag of the selected rows that marks the rows left out of the
# automatic ranges (`ScatterSpec.range_exclude`; docs/spec/axes.md,
# "自動範囲から除外する行"), the value of those rows, and that of the others.
RANGE_EXCLUDED = "range_excluded"
RANGE_EXCLUDED_LABEL = "excluded"
RANGE_INCLUDED_LABEL = "included"


class FilteredLevelsError(ValueError):
    """A categorical column has more levels than a role it is on allows among the rows of the local filter (`ScatterSpec.levels_of_filter`, the categorical axes)."""


def filtered_levels_message(over: list[tuple[str, str, int]]) -> str:
    """Return the error of columns past their limits among the rows of the local filter.

    Parameters
    ----------
    over : list of tuple of (str, str, int)
        The name of each role refused (``"Color"``, ``"Symbol"``, ...), its
        column and its limit.

    Returns
    -------
    str
        The message. The levels are not all counted, so their number is
        not told.
    """
    parts = "; ".join(
        f"{column} on {name} (limit {limit:,})" for name, column, limit in over
    )
    return (
        f"Too many levels to draw, even after the filter ({parts})."
        " Narrow the levels with a filter, or use another column"
    )


@dataclass(frozen=True)
class Binning:
    """How a numeric column on the color, symbol, row or col role becomes levels of intervals (`ddviz.compute.cuts`).

    Parameters
    ----------
    n : int
        Number of intervals.
    by : str
        ``"rows"`` for intervals of about the same number of rows (cut at
        the quantiles), ``"values"`` for intervals of the same width.
    values_up_to : int
        A column with at most this many values gets one level per value
        instead; 0 never does.
    """

    n: int
    by: str = "rows"
    values_up_to: int = 0


# What a box of `Boxes` holds after its facet cell, x level and series
# (`ddviz.compute.boxes.box_stats`). The page draws them up to ``high``
# (`BOX_DRAWN`); the others go to the file of the statistics alone
# (`ddviz.compute.statstable`).
BOX_STATS = ("n", "low", "q1", "median", "q3", "high", "outliers", "min", "max", "mean")
BOX_DRAWN = BOX_STATS.index("high") + 1


@dataclass(frozen=True)
class Boxes:
    """Box plots of a pair of axis columns: a categorical x and a numeric y (`ddviz.compute.boxes`).

    Parameters
    ----------
    x, y : str
        The pair's x and y columns.
    stats : list of list of float
        One box per facet cell, x level and series with rows:
        ``[row, col, level, series, n, low, q1, median, q3, high, outliers,
        min, max, mean]`` (`BOX_STATS` after the first four), where ``row``
        and ``col`` index the drawn facet levels
        (`ddviz.compute.aggregate.Aggregation.levels`), ``level`` the x
        level, ``n`` counts the rows, ``low`` and ``high`` are the ends of
        the whiskers, ``outliers`` counts the rows beyond them, and
        ``min``, ``max`` and ``mean`` are of every value of the box.
    """

    x: str
    y: str
    stats: list[list[float]]


@dataclass(frozen=True)
class Smoothing:
    """How the smoothing lines are fitted (`ddviz.compute.smooth`).

    Parameters
    ----------
    method : str
        ``"gcv"`` (a smoothing spline whose penalty generalized
        cross-validation picks), ``"csaps"`` (a smoothing spline of the
        parameter ``p``) or ``"lowess"``.
    p : float or None
        For csaps, the smoothing parameter from 0 (a straight line) to 1
        (through the points), with x scaled to [0, 1]; None picks it from
        the data, as the ``csaps`` package does.
    frac : float
        For lowess, the part of the rows each local fit uses, above 0 and
        at most 1.
    intercept : float
        For ``"ols_fixed"``, the intercept the line goes through at x = 0.
    coef : str
        For a straight line (`LINE_METHODS`), its coefficient of
        correlation: ``"pearson"`` or ``"spearman"`` (`COEFS`).

    The methods of `LINE_METHODS` fit a straight line to the rows
    themselves (`ddviz.compute.regress`): ``"ols"`` (least squares),
    ``"ols_fixed"`` (least squares through ``intercept``) and ``"tls"``
    (orthogonal regression).
    """

    method: str = "gcv"
    p: float | None = None
    frac: float = 2 / 3
    intercept: float = 0.0
    coef: str = "pearson"


@dataclass(frozen=True)
class Smooths:
    """Smoothing lines of a pair of numeric axis columns (`ddviz.compute.smooth`).

    Parameters
    ----------
    x, y : str
        The pair's x and y columns.
    lines : list of list
        One line per facet cell and series with rows:
        ``[row, col, series, xs, ys]``, where ``row`` and ``col`` index the
        drawn facet levels, and ``xs`` and ``ys`` are the points of the
        line, increasing in x.
    fits : list of list
        For a straight line (`LINE_METHODS`), what was fitted per facet
        cell and series with a line: ``[row, col, series, fit]``, where
        ``fit`` is the dict of `ddviz.compute.regress.fit_values`; empty for
        the other methods.
    """

    x: str
    y: str
    lines: list[list]
    fits: list[list] = field(default_factory=list)


@dataclass(frozen=True)
class Histogram:
    """How the histograms behind the points are counted (`ddviz.compute.hist`).

    Parameters
    ----------
    axis : str
        ``"x"`` or ``"y"``: the axis column of each panel whose rows are
        counted.
    bins : int
        Bins of equal width over the column's automatic range, for a
        numeric column (`HIST_BINS_MIN` to `HIST_BINS_MAX`, `ECDF_BINS` for
        an ECDF); a categorical one counts each of its levels instead.
    kind : str
        ``"hist"`` or ``"ecdf"`` (`HIST_KINDS`): what the page draws of the
        counts. ``"ecdf"`` only in a figure of X alone with a numeric x
        column (`ddviz.server.plan.scatter_spec`).
    """

    axis: str = "x"
    bins: int = HIST_BINS
    kind: str = "hist"


@dataclass(frozen=True)
class Hists:
    """Histograms of a pair of axis columns (`ddviz.compute.hist`).

    Parameters
    ----------
    x, y : str
        The pair's x and y columns.
    axis : str
        ``"x"`` or ``"y"``: the column counted.
    edges : list of float or None
        For a numeric column, the ``bins + 1`` edges of the bins, as
        positions on its axis (the log10 of the values on a log axis); None
        for a categorical one.
    levels : int or None
        For a categorical column, the number of its levels, one bin each;
        None for a numeric one.
    counts : list of list
        One histogram per facet cell and color level with rows:
        ``[row, col, level, counts]``, where ``row`` and ``col`` index the
        drawn facet levels, ``level`` the color level and ``counts`` holds
        the rows of each bin.
    """

    x: str
    y: str
    axis: str
    edges: list[float] | None
    levels: int | None
    counts: list[list]


@dataclass(frozen=True)
class BarSpec:
    """How the bars of a bar chart are aggregated (`ddviz.compute.barstats`).

    Parameters
    ----------
    stat : str
        What a bar shows of the y values of its group (`BAR_STATS`):
        ``"mean"``, ``"median"``, ``"sum"`` or ``"count"`` (the rows).
    position : str
        How the bars of the series of a level are placed (`BAR_POSITIONS`):
        ``"dodge"`` side by side, ``"stack"`` stacked (the positive values
        up from 0, the negative ones down), or ``"fill"`` stacked as shares
        of the sum of the absolute values of the level, 100 %. Only the
        statistics of `BAR_STACKABLE` stack.
    error : str
        What the error bar of each bar spans (`BAR_ERRORS`): ``"none"``, or
        about the mean ``"se"`` its standard error, ``"sd"`` the standard
        deviation of the values, ``"ci95"`` its 95 % confidence interval.
        Only the bars of the mean side by side have error bars.
    """

    stat: str = "mean"
    position: str = "dodge"
    error: str = "none"


@dataclass(frozen=True)
class Bars:
    """Bar chart of a pair of axis columns: a categorical x and a numeric y (`ddviz.compute.barstats`).

    Parameters
    ----------
    x, y : str
        The pair's x and y columns.
    stat : str
        What the bars show (`BarSpec.stat`).
    error : str
        What their error bars span (`BarSpec.error`).
    values : list of list
        One bar per facet cell, x level and series with rows, the groups of
        the box plots (`Boxes`): ``[row, col, level, series, n, value, low,
        high]``, where ``row`` and ``col`` index the drawn facet levels,
        ``level`` the x level, ``n`` counts the rows, ``value`` is the
        statistic and ``low`` and ``high`` are the ends of its error bar,
        None without one (`error` ``"none"``, or a single row).
    """

    x: str
    y: str
    stat: str
    error: str
    values: list[list]


@dataclass(frozen=True)
class RefStat:
    """The statistics the reference lines of a numeric axis column need (`ddviz.compute.refstats`).

    Parameters
    ----------
    column : str
        The column.
    moments : bool
        Whether its mean and sample standard deviation are found (the
        lines of the mean plus or minus n standard deviations).
    quantiles : list of float
        The percentiles found, from 0 to 100, ascending and without
        repeats (the lines of a quantile).
    sigma : float
        The largest n of the lines and the bands of the mean plus or minus
        n standard deviations, 0 without any: the automatic range shown of
        the column holds them (`ddviz.compute.foundranges.shown_auto`).
    """

    column: str
    moments: bool = False
    quantiles: list[float] = field(default_factory=list)
    sigma: float = 0.0


@dataclass(frozen=True)
class RefStats:
    """The statistics of one axis column of the panels of a pair of axis columns (`ddviz.compute.refstats`).

    Parameters
    ----------
    x, y : str
        The pair's x and y columns.
    role : str
        ``"x"`` or ``"y"``: the column of the pair the statistics are of.
    stats : list of list
        One item per facet cell with rows: ``[row, col, n, mean, std,
        quantiles]``, where ``row`` and ``col`` index the drawn facet
        levels, ``n`` counts the rows, ``mean`` and ``std`` (sample, ddof
        1) are None when not asked for (``std`` too for a single row), and
        ``quantiles`` holds ``[p, value]`` of each percentile asked for.
    """

    x: str
    y: str
    role: str
    stats: list[list]


@dataclass(frozen=True)
class View:
    """Zoomed view of a scatter plot.

    Parameters
    ----------
    x_ranges, y_ranges : list of list of float or None
        Data range of each x and each y column to aggregate: the bins of a
        panel cover exactly the ranges of its columns and rows outside them
        are left out of it. A column on a log axis has the positions of
        its range: the log10 of the values (`ddviz.shared.axisscale`).
        None for a column shown over its automatic range (``x_auto``),
        which the worker finds when the view does not know it.
    x_auto, y_auto : list of list of float or None
        The automatic range of each x and each y column over the rows of
        the spec's local filter (`ddviz.compute.aggregate.Aggregation.x_auto`),
        known from a result of that filter; None to find them again.
    levels : dict
        Levels of the roles from a result
        (`ddviz.compute.aggregate.Aggregation.all_levels`), so that the
        levels need no pass over the data: those of the roles of
        `ScatterSpec.levels_of_filter` are of the rows of the result's
        filter, and found again (``find_levels``) for another.
    facets : dict or None
        Levels of the ``"row"`` and ``"col"`` roles drawn as panels
        (`ddviz.compute.aggregate.Aggregation.levels`), known from a result with the
        same local filter; None to find them again from the filter.
    cuts : dict
        Cuts of each role in ``binned`` of the spec (`ddviz.compute.cuts`), from the
        overview; those of the color, of the color scale the view draws with.
    color_range : list of float or None
        Finite minimum and maximum of a gradient's color column that the
        view draws with: of the rows of its filter, from a result of that
        filter, or kept by the page (`ScatterSpec.color_scale`).
    axis_levels : dict of str to list of str
        Levels of each categorical axis column from a result: those of the
        rows of its filter; those of ``find_axis_levels`` are found again.
    boxes : list of Boxes
        Box plots of each pair, from a result with the same local filter; a
        pair without them has them found again.
    smooths : list of Smooths
        Smoothing lines of each pair, from a result with the same local
        filter; a pair without them has them fitted again.
    hists : list of Hists
        Histograms of each pair, from a result with the same local filter;
        a pair without them has them counted again.
    bars : list of Bars
        Bar charts of each pair, from a result with the same local filter;
        a pair without them has them aggregated again.
    ref_stats : list of RefStats
        Statistics of the reference lines of each pair and role, from a
        result with the same local filter; those left out are found again.
    find_levels : list of str
        The roles of `ScatterSpec.levels_of_filter` whose levels the worker
        finds again over the rows of the local filter in place of those of
        ``levels``, which are of another filter: the levels of a categorical
        column, or whether a numeric one has its missing level.
    find_axis_levels : list of str
        The categorical axis columns whose levels the worker finds again
        over the rows of the local filter in place of those of
        ``axis_levels``, which are of another filter.
    find_color_scale : bool
        Whether the worker finds the color scale of a numeric color column
        again over the rows of the local filter (the gradient's range, or
        the cuts of the color) in place of ``color_range`` and the color's
        ``cuts``, which are of another filter.
    find_cuts : list of str
        The roles of ``binned`` but the color (``"symbol"``, ``"row"``,
        ``"col"``) whose cuts the worker finds again over the rows of the
        local filter in place of those of ``cuts``, which are of another
        filter.
    range_levels : dict of str to list of str
        Levels of the categorical axis columns that the page's ranges
        (``x_ranges``, ``y_ranges``) are positions of: those of the result
        it shows. A column whose given range is of other levels than those
        the view draws takes its automatic range instead (the bands of the
        levels drawn); one left out keeps the range given.
    empty_levels : dict of str to list of int or None
        For a view of another filter than the overview's, the index of each
        level without a row among the rows of the local filter, of the
        ``"color"`` and ``"symbol"`` roles (those of
        `ScatterSpec.kept_level_roles`; none for the others), known from a
        view of that filter: the legend marks them
        (``static/js/legend.js``). None when not known, or for the
        overview's filter, whose legend marks the levels the overview draws
        nothing of.
    find_empty_levels : bool
        Whether the worker finds ``empty_levels`` over the rows of the
        local filter.
    nonpositive : list of list of str or None
        The roles and columns of the log axes with a finite value not
        positive among the rows of the local filter
        (`ddviz.compute.aggregate.Aggregation.nonpositive`), known from a
        result of that filter; None to find them again. With the automatic
        ranges (``x_auto``, ``y_auto``) the worker reads the log axes no
        more (`ddviz.compute.aggregate.aggregate`).
    """

    x_ranges: list[list[float] | None]
    y_ranges: list[list[float] | None]
    levels: dict[str, list]
    facets: dict[str, list] | None = None
    x_auto: list[list[float]] | None = None
    y_auto: list[list[float]] | None = None
    cuts: dict[str, dict] = field(default_factory=dict)
    color_range: list[float] | None = None
    axis_levels: dict[str, list[str]] = field(default_factory=dict)
    boxes: list[Boxes] = field(default_factory=list)
    smooths: list[Smooths] = field(default_factory=list)
    hists: list[Hists] = field(default_factory=list)
    bars: list[Bars] = field(default_factory=list)
    ref_stats: list[RefStats] = field(default_factory=list)
    find_levels: list[str] = field(default_factory=list)
    find_axis_levels: list[str] = field(default_factory=list)
    find_color_scale: bool = False
    find_cuts: list[str] = field(default_factory=list)
    range_levels: dict[str, list[str]] = field(default_factory=dict)
    empty_levels: dict[str, list[int]] | None = None
    find_empty_levels: bool = False
    nonpositive: list[list[str]] | None = None


@dataclass(frozen=True)
class Carried:
    """What an overview takes from an open result whose spec reads the same as its own (`ddviz.server.derive.carried`).

    The ranges, levels, cuts and color scale of the rows of the filter,
    and the elements aggregated with the same settings: the worker finds
    none of them again (`ddviz.compute.found.find`), but aggregates the
    overview as usual otherwise. Unlike `View`, it gives no ranges: the
    points span the automatic ranges shown, found again from the
    statistics of the elements.

    Parameters
    ----------
    x_auto, y_auto : list of list of float
        The automatic range of each x and each y column
        (`ddviz.compute.aggregate.Aggregation.x_auto`).
    all_levels, levels : dict
        The levels of the roles, and those drawn
        (`ddviz.compute.aggregate.Aggregation.all_levels`, ``levels``).
    cuts : dict
        The cuts of each role of ``binned``.
    color_range : list of float or None
        The range of a gradient's color column.
    axis_levels : dict of str to list of str
        The levels of each categorical axis column.
    nonpositive : list of list of str
        The role and the name of each column on a log axis with a value not
        positive (`ddviz.compute.aggregate.Aggregation.nonpositive`).
    boxes, smooths, hists, bars, ref_stats : list
        The elements of each pair aggregated with the same settings; a pair
        left out has its own aggregated again.
    """

    x_auto: list[list[float]]
    y_auto: list[list[float]]
    all_levels: dict[str, list]
    levels: dict[str, list]
    cuts: dict[str, dict]
    color_range: list[float] | None
    axis_levels: dict[str, list[str]]
    nonpositive: list[list[str]]
    boxes: list[Boxes] = field(default_factory=list)
    smooths: list[Smooths] = field(default_factory=list)
    hists: list[Hists] = field(default_factory=list)
    bars: list[Bars] = field(default_factory=list)
    ref_stats: list[RefStats] = field(default_factory=list)


@dataclass(frozen=True)
class Selection:
    """Rows chosen by a box drawn on one panel of a scatter plot.

    The rows are those of the panel's facet cell whose x and y columns fall
    in the box; every panel highlights them (`ddviz.compute.aggregate.aggregate`
    with ``selection_only``), and the table lists them.

    Parameters
    ----------
    x, y : str
        The panel's x and y columns.
    x_range, y_range : list of float
        The box along them, as positions (on a log axis, the log10 of the
        values: `ddviz.shared.axisscale`).
    row, col : str or None
        The panel's facet levels (as text), or None without a row or col
        column.
    """

    x: str
    y: str
    x_range: list[float]
    y_range: list[float]
    row: str | None = None
    col: str | None = None


@dataclass(frozen=True)
class Filter:
    """Condition of the local filter on one column (`ddviz.compute.rowfilter`).

    The condition on the values is that a row's value of the column is in
    the range (a numeric column), or, for a categorical column compared as
    text, is among the levels or contains the text. A row passes when it
    meets that condition or, with `nulls`, when its value is missing (null,
    or NaN in a float column; `ddviz.compute.missing.is_missing`); without
    `nulls`, a missing row never passes. Without a condition on the values,
    the missing rows alone pass (`nulls`, a categorical column) or every row
    but them (not `nulls`, a numeric column).

    Parameters
    ----------
    column : str
        The column.
    range : list of float or None
        Bounds, both included, for a numeric column.
    levels : list of str or None
        Levels kept, for a categorical column; empty only with `nulls`.
    contains : str or None
        Keywords the kept values all contain, in any order, matched literally
        and case-insensitively (`ddviz.shared.keywords`), for a categorical
        column with too many levels to tick
        (`ddviz.compute.summary.MAX_FILTER_LEVELS`); never blank.
    nulls : bool
        Whether the rows with a missing value pass too.
    """

    column: str
    range: list[float] | None = None
    levels: list[str] | None = None
    contains: str | None = None
    nulls: bool = False

    @property
    def numeric(self) -> bool:
        """Whether the column is numeric: a range, or no condition on the values but not `nulls`."""
        return self.range is not None or (
            self.levels is None and self.contains is None and not self.nulls
        )

    @property
    def columns(self) -> list[str]:
        """The columns of the data the condition reads: its column."""
        return [self.column]

    @property
    def reads(self) -> list[str]:
        """The columns of a scan the condition reads (`ScatterSpec.scan_files`): its column, a temporal one as numbers."""
        return [self.column]


@dataclass(frozen=True)
class ExpressionFilter:
    """Condition of the local filter by an expression (`ddviz.compute.rowfilter`, Issue #633).

    A row passes when the expression gives true; false and null leave it
    out. The expression reads its columns' values as they are: a temporal
    column's are not numbers there (`as_read`), and a NaN stays a NaN, as
    polars' ``filter`` takes it.

    Parameters
    ----------
    expr : str
        The expression, as written (`ddviz.shared.flagexpr`), whose
        result is Boolean.
    columns : list of str
        The columns its ``pl.col`` read, in the order first written.
    """

    expr: str
    columns: list[str]

    @property
    def reads(self) -> list[str]:
        """The columns of a scan the condition reads (`ScatterSpec.scan_files`): its columns' values as they are (`as_read`)."""
        return [as_read(c) for c in self.columns]


#: A condition of the local filter: on one column's values, or by an expression.
type LocalFilter = Filter | ExpressionFilter

#: What starts the name in a scan of a column whose values an expression
#: filter reads as they are (`ExpressionFilter`), beside the column read as
#: numbers by the plot (`ddviz.compute.scan.scan_columns`). No column of the
#: data starts so (a flag's name may not start with NUL).
AS_READ = "\x00as read "


def as_read(column: str) -> str:
    """Return the name in a scan of `column`'s values as they are (`AS_READ`)."""
    return AS_READ + column


def is_as_read(name: str) -> bool:
    """Return whether a scan's column `name` is a name of `as_read`."""
    return name.startswith(AS_READ)


def read_column(name: str) -> str:
    """Return the column of the data a scan's column `name` holds: that of a name of `as_read`, else `name` itself."""
    return name.removeprefix(AS_READ)


def filter_from_dict(data: dict) -> LocalFilter:
    """Return a condition of the local filter from its dict, as ``asdict`` makes it: by an expression when it has ``expr``."""
    return ExpressionFilter(**data) if "expr" in data else Filter(**data)


def filter_columns(filters: Sequence[LocalFilter]) -> list[str]:
    """Return the columns of the data the conditions of `filters` read, once each: those to convert and whose parts a spec holds."""
    return list(dict.fromkeys(c for f in filters for c in f.columns))


def filter_reads(filters: Sequence[LocalFilter]) -> list[str]:
    """Return the columns of a scan the conditions of `filters` read, once each (`ScatterSpec.scan_files`)."""
    return list(dict.fromkeys(c for f in filters for c in f.reads))


@dataclass(frozen=True)
class ScatterSpec:
    """What a worker aggregates for one scatter plot.

    Made from the graph's `ddviz.server.encoding.Encoding` by `ddviz.server.plan`; it
    holds only the roles that are drawn.

    Parameters
    ----------
    files : dict of str to list of str
        Parquet files holding each column of the plot, read one after another:
        its parts in the column cache (`ddviz.compute.scan.scan_columns`);
        none for `ONE_BAND`.
    x, y : list of str
        Columns on the x and y axes, at least one each. Every pair of an x and
        a y column is a panel of each facet cell: the x columns side by side,
        the y columns stacked from the top (`ddviz.shared.layout.AxisGrid`).
        A column in ``categorical`` is drawn by its levels, in bands
        (`ddviz.compute.bands`); the x column `ONE_BAND` puts every row in
        one band.
    color : str or None
        Column whose levels make the series' colors, or None for a single
        color.
    row, col : str or None
        Columns whose levels make the facet rows and columns.
    width, height : int
        Figure size in pixels. The worker splits it into panels by
        `ddviz.shared.layout.grid_layout` once it knows the facet levels; one bin is
        one pixel of a panel.
    wrap : bool
        Whether the col levels wrap into rows of panels (``facet_col_wrap``
        of plotly express; `ddviz.shared.layout.AxisGrid`); row is then None
        and x and y have one column each.
    wrap_cols : int or None
        Wrapped panels to a row; None to make the panels closest to square
        (`ddviz.shared.layout.wrap_columns`).
    hover : list of str
        Columns whose values the hover shows for the representative rows.
    colors : list of str
        Series colors as ``#rrggbb``, cycled over the series.
    view : View or None
        Zoomed view to aggregate, or None for the overview, whose bins cover
        the padded data range of each column.
    selection : Selection or None
        Rows chosen by a box, aggregated as a layer of their own.
    binned : dict of str to Binning
        Roles (``"color"``, ``"symbol"``, ``"row"``, ``"col"``) whose numeric column is cut
        into intervals, each a level (`ddviz.compute.cuts`).
    gradient : bool
        Whether the color column is numeric and colors each pixel by the
        value of its representative row, in a single series.
    filters : list of LocalFilter
        Conditions of the local filter, all of which a row must meet to be
        drawn, hovered, selected or listed. Whatever the plot draws follows
        the rows they keep (`ddviz.compute.aggregate.aggregate`): the levels
        of the categorical roles (`levels_of_filter`) and axes, the missing
        levels, the automatic ranges, the color scale and the cuts, but for
        what the page keeps (`keep_unfiltered_color_levels`,
        `keep_unfiltered_symbol_levels`, `keep_unfiltered_axis_levels`, `color_scale`, `kept_cuts`).
    max_levels : int
        Most levels a color, symbol, row or col column may have; more are refused
        before binning. A numeric column on these roles has about one level
        per row: its masks would not fit in memory.
    max_axis_levels : int
        Most levels a categorical x or y column may have; more are refused
        before binning. A column also on a role of `max_levels` has to meet
        both.
    hover_bytes : int or None
        Most bytes the result's hover files may take
        (`ddviz.compute.hoverfit`); None for no limit.
    categorical : list of str
        Columns of x and y that are not numeric: each of their levels is a
        band of the axis, up to ``max_axis_levels`` levels.
    points : bool
        Whether the points of every row are drawn. A panel that cannot have
        box plots draws them anyway.
    box : bool
        Whether the panels of a categorical x and a numeric y have box plots
        (`box_pairs`); without points, such a panel draws only the outliers
        as points (`ddviz.compute.boxes`).
    smooth : Smoothing or None
        How the panels of a numeric x and a numeric y fit smoothing lines
        (`smooth_pairs`), or None for none; without points, such a panel
        draws only the lines.
    hist : Histogram or None
        How every panel counts the histogram drawn behind its points
        (`hist_pairs`, `ddviz.compute.hist`), or None for none; without
        points, a panel of nothing else draws only the histogram.
    bar : BarSpec or None
        How the panels of a categorical x and a numeric y on a linear axis
        that is not a date, datetime or time aggregate their bar charts
        (`bar_pairs`, `ddviz.compute.barstats`), or None for none; without
        points, such a panel draws only the bars.
    line_width : int or None
        Width in pixels of the lines joining the points of each series in
        the panels of a numeric y (`line_pairs`, `ddviz.compute.lines`), or
        None for no lines. Without points, such a panel draws only the
        lines, though its rows still have their bins for the hover and the
        selection; a categorical x then stacks none of them either.
    line_aggregation : str
        How the lines treat the rows of one x (`LINE_AGGREGATIONS`):
        ``"raw"`` joins every row in the order of the rows, ``"mean"`` and
        ``"median"`` join one point of the mean or median of their y.
    symbol : str or None
        Column whose levels draw the points in marker shapes
        (`ddviz.shared.shapes`), or None for filled circles. The series are
        then the pairs of a color level and a symbol level: series ``s``
        has color level ``s // n`` and symbol level ``s % n``, where ``n``
        counts the symbol levels.
    shape_size : int
        Width and height in pixels of the markers, odd: the symbol's
        shapes, or the circles without a symbol
        (`ddviz.shared.shapes.marker`).
    shape_sizes : dict of str to int
        Size of the shapes of single symbol levels, by the level's name
        (`marker_sizes`), in place of `shape_size`.
    level_shapes : dict of str to str
        Shape of single symbol levels, by the level's name
        (`marker_shapes`), one of `ddviz.shared.shapes.SHAPES`, in place of
        the shape the level's place takes.
    temporal : dict of str to str
        The kind of each temporal column read (`ddviz.shared.temporal.KINDS`).
        Such a column is numeric: it is read as numbers
        (`ddviz.compute.temporal`), and its intervals are named and its axis
        drawn as dates, times or seconds.
    null_roles : list of str
        Roles (``"color"``, ``"symbol"``, ``"row"``, ``"col"``) whose rows with a null or NaN
        value are drawn as the role's missing level
        (`ddviz.shared.missing.MISSING`), the last of its levels, when the
        column has such rows; the other roles' rows, and those of a role not
        listed, are left out. An infinite value is always left out.
    log_x, log_y : list of str
        The x and the y columns on log10 axes (`ddviz.shared.axisscale`):
        the ranges of their columns in the view, and the bins along them,
        are of the log10 of their values, and a panel of such a column
        draws only its rows with a positive finite value there. Box plots
        and smoothing lines are found from those rows' values themselves.
    margin_left : int
        Left margin of the figure in pixels, for the y tick labels the page
        measured (`ddviz.shared.layout.left_margin`): the panels have the
        width left of `width`.
    margin_bottom : int
        Bottom margin of the figure in pixels, for the x tick labels the
        page measured at an angle set (`ddviz.shared.layout.bottom_margin`):
        the panels have the height left of `height`.
    keep_unfiltered_color_levels : bool
        Whether a categorical color column keeps its levels over every row,
        the local filter aside, with those left without rows in the legend;
        otherwise its levels are those of the rows of the local filter
        (`filters_color`).
    keep_unfiltered_symbol_levels : bool
        Whether a categorical symbol column keeps its levels over every row,
        the local filter aside, with those left without rows in the legend;
        otherwise its levels are those of the rows of the local filter
        (`levels_of_filter`). A symbol cut into intervals keeps its cuts
        otherwise (``kept_cuts``).
    keep_unfiltered_axis_levels : list of str
        Categorical x and y columns whose bands are the levels over every
        row, the local filter aside, in their natural order, with those
        left without rows as empty bands; the other categorical axis
        columns have the levels of the rows of the local filter. A view of
        another filter keeps the overview's levels of these
        (`ddviz.server.derive.resized_spec`).
    color_scale : dict or None
        The color scale of a numeric color column that the page keeps under
        the lock of the axes (``#axis-freeze``): ``{"range": [lo, hi]}`` for
        a gradient, the cuts of the color (``{"breaks", "values"}``:
        `ddviz.compute.cuts`) for one cut into intervals. None for that of
        the rows of the local filter (`ddviz.compute.aggregate`).
    kept_cuts : dict of str to dict
        The cuts (``{"breaks", "values"}``) of the roles of ``binned`` but
        the color (``"symbol"``, ``"row"``, ``"col"``) that the page keeps
        under the lock of the axes; a role left out takes those of the rows
        of the local filter (`ddviz.compute.aggregate`).
    ref_stats : list of RefStat
        The statistics of the reference lines of the numeric x and y
        columns (not temporal), one item per column: each panel finds them
        over the rows it draws (`ddviz.compute.refstats`).
    range_exclude : str or None
        The flag of the selected rows (`RANGE_EXCLUDED`, among ``files``)
        whose rows of the value `RANGE_EXCLUDED_LABEL` are left out of the
        automatic ranges of the continuous axes, the color scale and the
        cuts, which are then found among the rows of the local filter but
        those (`ddviz.compute.plotscan.row_sets`); what is drawn and its
        statistics keep every row of the filter. None to leave none out.
    carried : Carried or None
        For the overview, what an open result of the same reads found
        (`ddviz.server.derive.carried`): the worker takes it in place of
        finding it again. Ignored with a view.
    """

    files: dict[str, list[str]]
    x: list[str]
    y: list[str]
    color: str | None
    row: str | None
    col: str | None
    width: int
    height: int
    hover: list[str] = field(default_factory=list)
    colors: list[str] = field(default_factory=list)
    view: View | None = None
    selection: Selection | None = None
    binned: dict[str, Binning] = field(default_factory=dict)
    gradient: bool = False
    filters: list[LocalFilter] = field(default_factory=list)
    max_levels: int = MAX_LEVELS
    max_axis_levels: int = MAX_AXIS_LEVELS
    hover_bytes: int | None = None
    wrap: bool = False
    wrap_cols: int | None = None
    categorical: list[str] = field(default_factory=list)
    points: bool = True
    box: bool = False
    smooth: Smoothing | None = None
    hist: Histogram | None = None
    bar: BarSpec | None = None
    line_width: int | None = None
    line_aggregation: str = "raw"
    symbol: str | None = None
    shape_size: int = POINT_SIZE
    shape_sizes: dict[str, int] = field(default_factory=dict)
    level_shapes: dict[str, str] = field(default_factory=dict)
    temporal: dict[str, str] = field(default_factory=dict)
    null_roles: list[str] = field(default_factory=list)
    log_x: list[str] = field(default_factory=list)
    log_y: list[str] = field(default_factory=list)
    margin_left: int = MARGIN_LEFT
    margin_bottom: int = MARGIN_BOTTOM
    keep_unfiltered_color_levels: bool = False
    keep_unfiltered_symbol_levels: bool = False
    keep_unfiltered_axis_levels: list[str] = field(default_factory=list)
    color_scale: dict | None = None
    kept_cuts: dict[str, dict] = field(default_factory=dict)
    ref_stats: list[RefStat] = field(default_factory=list)
    range_exclude: str | None = None
    carried: Carried | None = None

    def levels_of_filter(self) -> list[str]:
        """Return the roles whose levels depend on the rows of the local filter.

        Returns
        -------
        list of str
            The categorical color (`filters_color`), symbol (without
            `keep_unfiltered_symbol_levels`), row and col: their levels are
            those of the rows the filter keeps; and a numeric role that
            draws its missing rows (``null_roles``), whose missing level is
            drawn when those rows have a missing value
            (`ddviz.compute.aggregate`).
        """
        numeric = {"color"} if self.gradient else set()
        numeric |= set(self.binned)
        kept = {
            role
            for role, keep in (
                ("color", self.keep_unfiltered_color_levels),
                ("symbol", self.keep_unfiltered_symbol_levels),
            )
            if keep
        }
        roles = []
        for role in ("color", "symbol", "row", "col"):
            if getattr(self, role) is None:
                continue
            if role in numeric:
                if role in self.null_roles:
                    roles.append(role)
            elif role not in kept:
                roles.append(role)
        return roles

    def kept_level_roles(self) -> list[str]:
        """Return the categorical color and symbol roles whose levels are those of every row by the user's setting.

        Returns
        -------
        list of str
            ``"color"`` with `keep_unfiltered_color_levels` and ``"symbol"``
            with `keep_unfiltered_symbol_levels`, for a column neither a
            gradient nor cut into intervals: their levels stay those of
            every row whatever the local filter, so some may have no row
            among those it keeps.
        """
        numeric = {"color"} if self.gradient else set()
        numeric |= set(self.binned)
        return [
            role
            for role, keep in (
                ("color", self.keep_unfiltered_color_levels),
                ("symbol", self.keep_unfiltered_symbol_levels),
            )
            if keep and getattr(self, role) is not None and role not in numeric
        ]

    def filters_color(self) -> bool:
        """Return whether the color levels are found over the rows of the local filter.

        Returns
        -------
        bool
            True for a categorical color column (neither a gradient nor
            cut into intervals) without `keep_unfiltered_color_levels`: its
            levels and their limit `max_levels` are those of the rows the
            filter keeps (`ddviz.compute.aggregate`).
        """
        return (
            self.color is not None
            and not self.keep_unfiltered_color_levels
            and not self.gradient
            and "color" not in self.binned
        )

    def box_pairs(self) -> set[tuple[str, str]]:
        """Return the pairs of axis columns whose panels have box plots.

        Returns
        -------
        set of tuple of str
            Each ``(x, y)`` with a categorical x and a numeric y, when the
            spec draws box plots; none otherwise.
        """
        if not self.box:
            return set()
        categorical = set(self.categorical)
        return {
            (x, y)
            for x in self.x
            for y in self.y
            if x in categorical and y not in categorical
        }

    def bar_pairs(self) -> set[tuple[str, str]]:
        """Return the pairs of axis columns whose panels have bar charts.

        Returns
        -------
        set of tuple of str
            Each ``(x, y)`` with a categorical x (the one band too) and a
            numeric y that is neither a date, datetime nor time column nor
            on a log axis, when the spec draws bar charts; none otherwise.
        """
        if self.bar is None:
            return set()
        categorical = set(self.categorical)
        return {
            (x, y)
            for x in self.x
            for y in self.y
            if x in categorical
            and y not in categorical
            and self.temporal.get(y) not in DATE_KINDS
            and y not in self.log_y
        }

    def _numeric_pairs(self) -> set[tuple[str, str]]:
        """Return the pairs of axis columns with a numeric x and a numeric y."""
        categorical = set(self.categorical)
        return {
            (x, y)
            for x in self.x
            for y in self.y
            if x not in categorical and y not in categorical
        }

    def smooth_pairs(self) -> set[tuple[str, str]]:
        """Return the pairs of axis columns whose panels have smoothing lines.

        Returns
        -------
        set of tuple of str
            Each ``(x, y)`` with a numeric x and a numeric y, when the spec
            draws smoothing lines; none otherwise.
        """
        if self.smooth is None:
            return set()
        return self._numeric_pairs()

    def hist_pairs(self) -> set[tuple[str, str]]:
        """Return the pairs of axis columns whose panels have histograms.

        Returns
        -------
        set of tuple of str
            Every ``(x, y)`` when the spec draws histograms; none otherwise.
        """
        if self.hist is None:
            return set()
        return {(x, y) for x in self.x for y in self.y}

    def hist_only(self) -> bool:
        """Return whether the panels draw the histograms of their x columns alone, along the counts' axis (`HIST_AXIS`).

        Returns
        -------
        bool
            Whether the y column is `HIST_AXIS`.
        """
        return self.y == [HIST_AXIS]

    def line_pairs(self) -> set[tuple[str, str]]:
        """Return the pairs of axis columns whose panels join their points with lines.

        Returns
        -------
        set of tuple of str
            Each ``(x, y)`` with a numeric y, when the spec draws lines;
            none otherwise. A categorical x joins its levels' bands in their
            order.
        """
        if self.line_width is None:
            return set()
        categorical = set(self.categorical)
        return {(x, y) for x in self.x for y in self.y if y not in categorical}

    def draws_points(self, x: str, y: str) -> bool:
        """Return whether the panels of a pair draw the points of every row, not only the outliers or none.

        Parameters
        ----------
        x, y : str
            The pair's columns.

        Returns
        -------
        bool
            True with the points element, or for a pair with no box plots,
            smoothing lines, lines, histograms or bar charts.
        """
        return self.points or (x, y) not in (
            self.box_pairs()
            | self.smooth_pairs()
            | self.line_pairs()
            | self.hist_pairs()
            | self.bar_pairs()
        )

    def marker_sizes(self, symbol_levels: list) -> list[int]:
        """Return the size of the markers of each symbol level.

        Parameters
        ----------
        symbol_levels : list
            The symbol's levels drawn.

        Returns
        -------
        list of int
            The size of each level's shapes, from `shape_sizes` by the
            level's name or else `shape_size`; series ``s`` takes item
            ``s % len``. Without a symbol (or levels), the one size of the
            circles.
        """
        if self.symbol is None or not symbol_levels:
            return [self.shape_size]
        return [self.shape_sizes.get(str(v), self.shape_size) for v in symbol_levels]

    def marker_shapes(self, symbol_levels: list) -> list[str | None]:
        """Return the shape of the markers of each symbol level.

        Parameters
        ----------
        symbol_levels : list
            The symbol's levels drawn.

        Returns
        -------
        list of str or None
            The shape of each level (`ddviz.shared.shapes.SHAPES`), from
            `level_shapes` by the level's name or else the one of its place
            (`ddviz.shared.shapes.default_shape`), or the x for the missing
            level (`ddviz.shared.missing.MISSING_SHAPE`); series ``s`` takes
            item ``s % len``. Without a symbol (or levels), ``[None]``: the
            filled circles.
        """
        if self.symbol is None or not symbol_levels:
            return [None]
        return [
            self.level_shapes.get(
                str(v), MISSING_SHAPE if v == MISSING else default_shape(i)
            )
            for i, v in enumerate(symbol_levels)
        ]

    def facet_layout(
        self, levels: Mapping[str, Sequence]
    ) -> tuple[AxisGrid, GridLayout]:
        """Return the panels of the figure and their layout for its facet levels.

        The drawn result, the box selection and the check whether a result
        can stand for a task all place the panels here, so they agree on
        each panel's size.

        Parameters
        ----------
        levels : Mapping of str to Sequence
            The levels of each role; only those of ``"row"`` and ``"col"``
            are counted.

        Returns
        -------
        AxisGrid
            The panels (`ddviz.shared.layout.facet_grid`).
        GridLayout
            Their layout in the figure (`ddviz.shared.layout.grid_layout`),
            `WRAP_GAP` apart for a wrapped grid, else `GAP`.
        """
        axes = facet_grid(
            len(levels["row"]),
            len(levels["col"]),
            len(self.x),
            len(self.y),
            self.wrap,
            self.wrap_cols,
            self.width,
            self.height,
            self.margin_left,
            self.margin_bottom,
        )
        layout = grid_layout(
            self.width,
            self.height,
            axes.rows,
            axes.cols,
            WRAP_GAP if self.wrap else GAP,
            self.margin_left,
            self.margin_bottom,
        )
        return axes, layout

    def scan_files(self, columns: Iterable[str]) -> dict[str, list[str]]:
        """Return the parts of each column of a scan in `columns`, once each, for `ddviz.compute.scan.scan_columns`: a column's values as they are (`as_read`) have those of its column."""
        return {c: self.files[read_column(c)] for c in dict.fromkeys(columns)}

    def to_dict(self) -> dict:
        """Return the spec as a JSON-ready dict.

        Returns
        -------
        dict
            The fields of the spec; the view as a dict or None.
        """
        return asdict(self)

    @classmethod
    def from_dict(cls, data: dict) -> ScatterSpec:
        """Build a spec from the dict made by `to_dict`.

        Parameters
        ----------
        data : dict
            The fields of the spec.

        Returns
        -------
        ScatterSpec
            The spec.
        """
        view = data.get("view")
        selection = data.get("selection")
        smooth = data.get("smooth")
        hist = data.get("hist")
        bar = data.get("bar")
        carried = data.get("carried")
        return cls(
            **{
                **data,
                "view": _view(view) if view is not None else None,
                "selection": Selection(**selection) if selection is not None else None,
                "smooth": Smoothing(**smooth) if smooth is not None else None,
                "hist": Histogram(**hist) if hist is not None else None,
                "bar": BarSpec(**bar) if bar is not None else None,
                "carried": Carried(**{**carried, **_elements(carried)})
                if carried is not None
                else None,
                "filters": [filter_from_dict(f) for f in data.get("filters", [])],
                "binned": {
                    role: Binning(**b) for role, b in data.get("binned", {}).items()
                },
                "ref_stats": [RefStat(**r) for r in data.get("ref_stats", [])],
            }
        )


def _view(data: dict) -> View:
    """Build a view from its dict, as `ScatterSpec.to_dict` makes it."""
    return View(**{**data, **_elements(data)})


def _elements(data: dict) -> dict:
    """Return the elements of a dict of `View` or `Carried`, as `ScatterSpec.to_dict` makes it, built again."""
    return {
        "boxes": [Boxes(**b) for b in data.get("boxes", [])],
        "smooths": [Smooths(**s) for s in data.get("smooths", [])],
        "hists": [Hists(**h) for h in data.get("hists", [])],
        "bars": [Bars(**b) for b in data.get("bars", [])],
        "ref_stats": [RefStats(**r) for r in data.get("ref_stats", [])],
    }
