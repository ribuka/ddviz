"""The bars of a bar chart: a statistic of the y values of each group of rows.

A bar is the rows of one group, the groups of the box plots
(`ddviz.compute.boxes`: a facet cell, an x level and a series), so that a
bar lies where a box of the same rows does. Its value is their mean, sum
or median, or their number. The mean and the sum are one streaming
group_by; the median is that of the box plots (`group_quantiles`), exact
and the same value as the box's median, without sorting every row.

A bar of the mean can have an error bar about it: the standard error, the
standard deviation (unbiased, ddof 1, as polars' `std` and the reference
lines of `ddviz.compute.refstats`), or the 95 % confidence interval of the
mean, from the quantile of Student's t distribution
(`ddviz.compute.tdist.t_quantile`).
"""

from __future__ import annotations

import math

import polars as pl

from ddviz.compute.boxes import GROUP, VALUE, group_quantiles
from ddviz.compute.tdist import t_quantile

# What the error bars span (`ddviz.shared.scatter.BAR_ERRORS`) but "none".
ERRORS = ("se", "sd", "ci95")
# The level of the confidence interval of "ci95": its upper quantile of t.
CI95_QUANTILE = 0.975


def bar_stats(
    frame: pl.LazyFrame, stat: str, error: str = "none"
) -> dict[int, list[float | None]]:
    """Return the bar of each group of rows.

    Parameters
    ----------
    frame : polars.LazyFrame
        The rows drawn, with their group (`GROUP`, Int64 from 0) and a
        finite value (`VALUE`, Float64).
    stat : str
        What a bar shows (`ddviz.shared.scatter.BAR_STATS`): ``"mean"``,
        ``"median"``, ``"sum"`` or ``"count"``.
    error : str
        What the error bar of a bar of the mean spans
        (`ddviz.shared.scatter.BAR_ERRORS`): ``"none"``, ``"se"``, ``"sd"``
        or ``"ci95"`` (`error_ends`).

    Returns
    -------
    dict of int to list of float or None
        For each group with rows, ``[n, value, low, high]``: its rows, the
        statistic of their values (for ``"count"``, ``n`` again) and the
        ends of its error bar, None without one (`error` ``"none"``, or a
        single row).

    Raises
    ------
    ValueError
        For another statistic or error bar, or an error bar of another
        statistic than the mean.
    """
    value = pl.col(VALUE)
    aggs = {
        "mean": [value.mean().alias("value")],
        "sum": [value.sum().alias("value")],
        # The median reads the groups' ranges, as the box plots do.
        "median": [value.min().alias("lo"), value.max().alias("hi")],
        "count": [],
    }
    if stat not in aggs:
        raise ValueError(f"unknown statistic of the bars: {stat}")
    if error != "none" and (error not in ERRORS or stat != "mean"):
        raise ValueError(f"no error bar {error!r} of the bars of the {stat}")
    spread = [value.std().alias("sd")] if error != "none" else []
    groups = (
        frame.group_by(GROUP)
        .agg(pl.len().alias("n"), *aggs[stat], *spread)
        .collect(engine="streaming")
    )
    sizes = dict(zip(groups[GROUP].to_list(), groups["n"].to_list(), strict=True))
    if stat == "count":
        return {g: [n, float(n), None, None] for g, n in sizes.items()}
    if stat != "median":
        sds = groups["sd"].to_list() if spread else [None] * groups.height
        rows = zip(groups[GROUP].to_list(), groups["value"].to_list(), sds, strict=True)
        return {
            g: [sizes[g], float(v), *error_ends(error, float(v), sd, sizes[g])]
            for g, v, sd in rows
        }
    if not sizes:
        return {}
    bounds = {g: (lo, hi) for g, lo, hi in groups.select(GROUP, "lo", "hi").iter_rows()}
    medians = group_quantiles(frame, sizes, bounds, [0.5])
    return {g: [sizes[g], m[0], None, None] for g, m in medians.items()}


def error_ends(
    error: str, mean: float, sd: float | None, n: int
) -> tuple[float | None, float | None]:
    """Return the ends of the error bar about the mean of a group, ``(low, high)``.

    Parameters
    ----------
    error : str
        What it spans (`ddviz.shared.scatter.BAR_ERRORS`): ``"none"``;
        ``"se"`` the mean ± ``sd / √n``; ``"sd"`` the mean ± ``sd``;
        ``"ci95"`` the mean ± ``t(0.975, n − 1) · sd / √n`` (`t_quantile`).
    mean : float
        The mean of the group's values.
    sd : float or None
        Their standard deviation (ddof 1); None for a single row.
    n : int
        The group's rows.

    Returns
    -------
    tuple of float or None
        The ends, or ``(None, None)`` without an error bar: for ``"none"``,
        or a single row, whose standard deviation is not found.
    """
    if error == "none" or sd is None or n < 2:
        return None, None
    half = {
        "se": lambda: sd / math.sqrt(n),
        "sd": lambda: sd,
        "ci95": lambda: t_quantile(CI95_QUANTILE, n - 1) * sd / math.sqrt(n),
    }[error]()
    return mean - half, mean + half
