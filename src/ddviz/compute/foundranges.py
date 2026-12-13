"""Ranges of the axes: the positive values of the log axes, the automatic ranges, those shown with the lines of the standard deviations, and the ranges shown."""

from __future__ import annotations

from dataclasses import dataclass

import polars as pl

from ddviz.compute.axisposition import on_axis
from ddviz.compute.bands import band_range
from ddviz.compute.plotscan import fallback_ranges, range_kept, row_sets, rows_scan
from ddviz.shared.axisscale import (
    RANGE_PADDING,
    NoPositiveValuesError,
    no_positive_message,
    padded_log_range,
)
from ddviz.shared.scatter import RefStats, ScatterSpec, View


def padded(lo: float | None, hi: float | None) -> tuple[float, float]:
    """Return a data range with a margin, or a unit range around a constant.

    Parameters
    ----------
    lo, hi : float or None
        The finite minimum and maximum of a column, None for a column
        without a finite value.

    Returns
    -------
    tuple of float
        The range with `RANGE_PADDING` of its width on each side, ``(0, 1)``
        without a value.
    """
    if lo is None or hi is None:
        return (0.0, 1.0)
    if lo == hi:
        return (lo - 0.5, hi + 0.5)
    pad = (hi - lo) * RANGE_PADDING
    return (lo - pad, hi + pad)


@dataclass(frozen=True)
class LogAxes:
    """What the rows of the local filter hold for the log axes (`log_axes`).

    Attributes
    ----------
    ranges : dict
        The positive finite minimum and maximum of each column on a log axis
        among the rows of the automatic ranges (the first of
        `ddviz.compute.plotscan.row_sets`), None for a column without a
        positive value there.
    nonpositive : list of tuple of str
        The role (``"x"`` or ``"y"``) and column of each log axis with a
        finite value not positive among the rows of the filter, those left
        out of the automatic ranges included: they are the rows drawn.
    """

    ranges: dict[str, tuple[float, float] | None]
    nonpositive: list[tuple[str, str]]


def log_axes(spec: ScatterSpec) -> LogAxes:
    """Return the positive finite range of each column on a log axis, and those with a value not positive.

    Over the rows of the local filter, in one pass per column: the
    positive range among those of them the automatic ranges keep
    (`ddviz.compute.plotscan.range_kept`), the values not positive among
    all of them.

    Parameters
    ----------
    spec : ScatterSpec
        The plot, with its log axes (`ScatterSpec.log_x`, `ScatterSpec.log_y`)
        and local filter.

    Returns
    -------
    LogAxes
        The positive ranges and the axes with a value not positive; empty
        without a log axis.
    """
    columns = list(dict.fromkeys([*spec.log_x, *spec.log_y]))
    if not columns:
        return LogAxes({}, [])
    kept_columns, kept = range_kept(spec)
    queries = []
    for c in columns:
        value = pl.col(c).cast(pl.Float64)
        # Nulls in place of the others, as `ddviz.compute.plotscan.range_query` does.
        positive = pl.when(on_axis(value, True), *kept).then(value)
        queries.append(
            rows_scan(spec, [c, *kept_columns], "filter")
            .select(
                positive.min().alias("min"),
                positive.max().alias("max"),
                (value.is_finite() & (value <= 0)).any().alias("nonpositive"),
            )
        )
    found = pl.collect_all(queries, engine="streaming")
    ranges, flagged = {}, set()
    for c, f in zip(columns, found, strict=True):
        lo, hi, nonpositive = f.row(0)
        ranges[c] = None if lo is None else (lo, hi)
        if nonpositive:
            flagged.add(c)
    nonpositive = [
        (role, c)
        for role, logs in (("x", spec.log_x), ("y", spec.log_y))
        for c in logs
        if c in flagged
    ]
    return LogAxes(ranges, nonpositive)


def log_auto(spec: ScatterSpec, logs: LogAxes) -> dict[str, tuple[float, float]]:
    """Return the automatic range of each column on a log axis, as positions.

    The padded exponents of its positive values among the rows of the
    automatic ranges (`log_axes`), or among the next rows of
    `ddviz.compute.plotscan.row_sets` that hold one: those of the filter,
    then every row.

    Parameters
    ----------
    spec : ScatterSpec
        The plot.
    logs : LogAxes
        The positive ranges among the rows of the automatic ranges (`log_axes`).

    Returns
    -------
    dict
        The automatic range of each column on a log axis, in exponents.

    Raises
    ------
    NoPositiveValuesError
        When a column has no positive value among every row either.
    """
    columns = list(dict.fromkeys([*spec.log_x, *spec.log_y]))
    found = {c: logs.ranges[c] for c in columns}
    left = [c for c in columns if found[c] is None]
    found.update(fallback_ranges(spec, left, row_sets(spec)[1:], log=True))
    empty = [
        (role, c)
        for role, logged in (("x", spec.log_x), ("y", spec.log_y))
        for c in logged
        if found[c] is None
    ]
    if empty:
        raise NoPositiveValuesError(no_positive_message(empty))
    ranges = {}
    for c in columns:
        lo_hi = found[c]
        assert lo_hi is not None
        ranges[c] = padded_log_range(*lo_hi)
    return ranges


def linear_auto(
    spec: ScatterSpec, every_row: dict[str, tuple[float, float] | None] | None
) -> dict[str, tuple[float, float]]:
    """Return the automatic range of each numeric column on a linear axis.

    The padded range of its finite values among the rows of the automatic
    ranges (`ddviz.compute.plotscan.row_sets`: those of the filter but the
    rows left out), each column alone, in a pass of its own that reads it
    and the columns of the conditions; a column they leave without a value
    takes that of the rows of the filter, then that of every row
    (`every_row`, from the overview, or found again), and a column without
    any value the unit range (`padded`). Without a filter and rows left
    out, that of every row is `every_row` itself, with no pass.

    Parameters
    ----------
    spec : ScatterSpec
        The plot.
    every_row : dict or None
        The finite minimum and maximum of each column among every row, or
        None to find them when needed.

    Returns
    -------
    dict
        The automatic range of each numeric x and y column on a linear axis.
    """
    columns = [
        c
        for c in dict.fromkeys(
            [
                *(c for c in spec.x if c not in spec.log_x),
                *(c for c in spec.y if c not in spec.log_y),
            ]
        )
        if c not in spec.categorical
    ]
    found = fallback_ranges(spec, columns, row_sets(spec), every_row)
    return {c: padded(*(found[c] or (None, None))) for c in columns}


def auto_ranges(
    spec: ScatterSpec,
    log: dict[str, tuple[float, float]],
    axis_levels: dict[str, list[str]],
    every_row: dict[str, tuple[float, float] | None] | None = None,
) -> tuple[list[tuple[float, float]], list[tuple[float, float]]]:
    """Return the automatic range of each x and each y column (`Aggregation.x_auto`), given those of the log axes (`log_auto`).

    Parameters
    ----------
    spec : ScatterSpec
        The plot.
    log : dict
        The automatic range of each column on a log axis (`log_auto`).
    axis_levels : dict
        The levels of each categorical axis column.
    every_row : dict or None, optional
        The finite minimum and maximum of each column among every row
        (`linear_auto`).

    Returns
    -------
    tuple of list
        The automatic ranges of the x columns and of the y columns.
    """
    linear = linear_auto(spec, every_row)
    bands = {c: band_range(v) for c, v in axis_levels.items()}

    def auto(columns: list[str], logged: list[str]) -> list[tuple[float, float]]:
        return [
            bands[c] if c in bands else log[c] if c in logged else linear[c]
            for c in columns
        ]

    return auto(spec.x, spec.log_x), auto(spec.y, spec.log_y)


def with_bands(
    columns: list[str], auto: list[list[float]], axis_levels: dict[str, list[str]]
) -> list[tuple[float, float]]:
    """Return the automatic ranges `auto` of `columns`, a categorical one spanning the bands of its levels (`axis_levels`).

    Parameters
    ----------
    columns : list of str
        The x or the y columns.
    auto : list of list of float
        The automatic range of each column, as a view carries it.
    axis_levels : dict
        The levels of each categorical axis column.

    Returns
    -------
    list of tuple of float
        The automatic range of each column.
    """
    return [
        band_range(axis_levels[c]) if c in axis_levels else (r[0], r[1])
        for c, r in zip(columns, auto, strict=True)
    ]


def view_ranges(
    columns: list[str],
    given: list[list[float] | None],
    auto: list[tuple[float, float]],
    view: View,
    axis_levels: dict[str, list[str]],
) -> list[tuple[float, float]]:
    """Return the ranges a view draws its `columns` over: those `given`, or else the automatic ones `auto`.

    A categorical column whose range is given as a position among levels
    (`View.range_levels`) other than those it draws (`axis_levels`) takes
    its automatic range, the bands of the levels drawn: the range would
    show other levels.

    Parameters
    ----------
    columns : list of str
        The x or the y columns.
    given : list
        The range the view gives each column, None for one without.
    auto : list of tuple of float
        The automatic range of each column.
    view : View
        The view.
    axis_levels : dict
        The levels of each categorical axis column drawn.

    Returns
    -------
    list of tuple of float
        The range each column is drawn over.
    """

    def stale(c: str) -> bool:
        return c in view.range_levels and view.range_levels[c] != axis_levels.get(c)

    return [
        a if r is None or stale(c) else (r[0], r[1])
        for c, r, a in zip(columns, given, auto, strict=True)
    ]


def widened(
    auto: tuple[float, float], low: float, high: float
) -> tuple[float, float]:
    """Return an automatic range widened to hold the span from `low` to `high`.

    A side the span passes takes the farthest end of the two with a margin
    of `RANGE_PADDING` of the width of both together; a side it does not
    pass stays where `auto` is.

    Parameters
    ----------
    auto : tuple of float
        The automatic range of the data (`auto_ranges`).
    low, high : float
        The lowest and highest place to hold.

    Returns
    -------
    tuple of float
        The range, `auto` itself when the span lies within it.
    """
    a, b = auto
    lo, hi = min(a, low), max(b, high)
    pad = (hi - lo) * RANGE_PADDING
    return (lo - pad if low < a else a, hi + pad if high > b else b)


def shown_auto(
    columns: list[str],
    role: str,
    auto: list[tuple[float, float]],
    ref_stats: list[RefStats],
    sigma: dict[str, float],
) -> list[tuple[float, float]]:
    """Return the automatic range shown of each x or each y column: the automatic range of the data holding the lines of the mean plus or minus n standard deviations.

    A column with an n (`sigma`) spans the mean minus and plus n standard
    deviations of each panel of its axis with a deviation (`widened`); a
    column without, or without such a panel, its automatic range.

    Parameters
    ----------
    columns : list of str
        The x or the y columns.
    role : str
        ``"x"`` or ``"y"``: the role of `columns`.
    auto : list of tuple of float
        The automatic range of the data of each column (`auto_ranges`).
    ref_stats : list of RefStats
        The statistics of the reference lines of each pair and role
        (`ddviz.compute.aggregate.Aggregation.ref_stats`).
    sigma : dict of str to float
        The largest n of the lines and the bands of each column of `role`
        that holds them (`ddviz.shared.scatter.RefStat.sigma`): a numeric
        column on a linear axis.

    Returns
    -------
    list of tuple of float
        The automatic range shown of each column.
    """
    shown = []
    for column, a in zip(columns, auto, strict=True):
        k = sigma.get(column, 0.0)
        ends = [
            (mean - k * std, mean + k * std)
            for r in ref_stats
            if r.role == role and getattr(r, role) == column
            for _, _, _, mean, std, _ in r.stats
            if mean is not None and std is not None
        ]
        if k <= 0 or not ends:
            shown.append(a)
            continue
        shown.append(widened(a, min(e[0] for e in ends), max(e[1] for e in ends)))
    return shown
