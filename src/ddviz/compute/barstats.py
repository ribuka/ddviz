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
mean, from the quantile of Student's t distribution (`t_quantile`), found
here without scipy.
"""

from __future__ import annotations

import math
from functools import lru_cache
from statistics import NormalDist

import polars as pl

from ddviz.compute.boxes import GROUP, VALUE, group_quantiles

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


# The bars of many groups of the same size share their quantile.
@lru_cache(maxsize=4096)
def t_quantile(p: float, df: float) -> float:
    """Return the quantile `p` of Student's t distribution with `df` degrees of freedom.

    Newton's method on the distribution function (`_t_cdf`, from the
    regularized incomplete beta function), started from the normal
    quantile and kept inside a bracket of the root by bisection.

    Parameters
    ----------
    p : float
        The probability, in (0, 1).
    df : float
        The degrees of freedom, above 0.

    Returns
    -------
    float
        The value `t` whose distribution function is `p`.

    Raises
    ------
    ValueError
        For `p` outside (0, 1) or `df` not above 0.
    """
    if not 0 < p < 1 or not df > 0:
        raise ValueError(f"t_quantile needs 0 < p < 1 and df > 0: p={p}, df={df}")
    if p < 0.5:
        return -t_quantile(1 - p, df)
    if p == 0.5:
        return 0.0
    lo, hi = 0.0, 1.0
    while _t_cdf(hi, df) < p:
        lo, hi = hi, hi * 2
    t = min(max(NormalDist().inv_cdf(p), lo), hi)
    for _ in range(200):
        miss = _t_cdf(t, df) - p
        if miss > 0:
            hi = t
        else:
            lo = t
        step = miss / _t_pdf(t, df)
        nxt = t - step
        if not lo < nxt < hi:
            nxt = (lo + hi) / 2
        if abs(nxt - t) <= 1e-14 * max(1.0, abs(t)):
            return nxt
        t = nxt
    return t


def _t_cdf(t: float, df: float) -> float:
    """Return the distribution function of Student's t at ``t >= 0``."""
    return 1 - 0.5 * _beta_inc(df / 2, 0.5, df / (df + t * t))


def _t_pdf(t: float, df: float) -> float:
    """Return the density of Student's t at `t`."""
    log_norm = math.lgamma((df + 1) / 2) - math.lgamma(df / 2) - 0.5 * math.log(df * math.pi)
    return math.exp(log_norm - (df + 1) / 2 * math.log1p(t * t / df))


def _beta_inc(a: float, b: float, x: float) -> float:
    """Return the regularized incomplete beta function ``I_x(a, b)``.

    Its continued fraction (`_beta_fraction`), on the side of `x` where it
    converges fast.
    """
    if x <= 0:
        return 0.0
    if x >= 1:
        return 1.0
    front = math.exp(
        math.lgamma(a + b) - math.lgamma(a) - math.lgamma(b)
        + a * math.log(x) + b * math.log1p(-x)
    )
    if x < (a + 1) / (a + b + 2):
        return front * _beta_fraction(a, b, x) / a
    return 1 - front * _beta_fraction(b, a, 1 - x) / b


def _beta_fraction(a: float, b: float, x: float) -> float:
    """Return the continued fraction of the incomplete beta function, by the modified Lentz method."""
    tiny = 1e-300

    def nonzero(v: float) -> float:
        return v if abs(v) >= tiny else tiny

    c = 1.0
    d = 1 / nonzero(1 - (a + b) * x / (a + 1))
    h = d
    for m in range(1, 10_000):
        even = m * (b - m) * x / ((a + 2 * m - 1) * (a + 2 * m))
        d = 1 / nonzero(1 + even * d)
        c = nonzero(1 + even / c)
        h *= d * c
        odd = -(a + m) * (a + b + m) * x / ((a + 2 * m) * (a + 2 * m + 1))
        d = 1 / nonzero(1 + odd * d)
        c = nonzero(1 + odd / c)
        delta = d * c
        h *= delta
        if abs(delta - 1) < 1e-15:
            break
    return h
