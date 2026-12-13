"""The bars of a bar chart: a statistic of the y values of each group of rows.

A bar is the rows of one group, the groups of the box plots
(`ddviz.compute.boxes`: a facet cell, an x level and a series), so that a
bar lies where a box of the same rows does. Its value is their mean, sum
or median, or their number. The mean and the sum are one streaming
group_by; the median is that of the box plots (`group_quantiles`), exact
and the same value as the box's median, without sorting every row.
"""

from __future__ import annotations

import polars as pl

from ddviz.compute.boxes import GROUP, VALUE, group_quantiles


def bar_stats(frame: pl.LazyFrame, stat: str) -> dict[int, list[float]]:
    """Return the bar of each group of rows.

    Parameters
    ----------
    frame : polars.LazyFrame
        The rows drawn, with their group (`GROUP`, Int64 from 0) and a
        finite value (`VALUE`, Float64).
    stat : str
        What a bar shows (`ddviz.shared.scatter.BAR_STATS`): ``"mean"``,
        ``"median"``, ``"sum"`` or ``"count"``.

    Returns
    -------
    dict of int to list of float
        For each group with rows, ``[n, value]``: its rows and the
        statistic of their values (for ``"count"``, ``n`` again).

    Raises
    ------
    ValueError
        For another statistic.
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
    groups = (
        frame.group_by(GROUP)
        .agg(pl.len().alias("n"), *aggs[stat])
        .collect(engine="streaming")
    )
    sizes = dict(zip(groups[GROUP].to_list(), groups["n"].to_list(), strict=True))
    if stat == "count":
        return {g: [n, float(n)] for g, n in sizes.items()}
    if stat != "median":
        values = zip(groups[GROUP].to_list(), groups["value"].to_list(), strict=True)
        return {g: [sizes[g], float(v)] for g, v in values}
    if not sizes:
        return {}
    bounds = {g: (lo, hi) for g, lo, hi in groups.select(GROUP, "lo", "hi").iter_rows()}
    medians = group_quantiles(frame, sizes, bounds, [0.5])
    return {g: [sizes[g], m[0]] for g, m in medians.items()}
