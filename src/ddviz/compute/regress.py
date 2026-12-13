"""Straight lines fitted to the rows of a scatter plot, with their coefficients of correlation, R² and p-values.

The rows of each line (a facet cell and series of a pair of numeric axis
columns, as the smoothing lines', `ddviz.compute.smooth`) are not binned:
each line comes from a few sums over all of its rows (`line_sums`), centered
on the line's means, so that an x of a datetime (some 1.7e12 milliseconds)
keeps its digits. The values are the rows' own, on a log axis too, and a
temporal column's numbers (`ddviz.compute.temporal`).

Three methods (`ddviz.shared.scatter.LINE_METHODS`):

- ``"ols"``: least squares, ``b = Sxy / Sxx`` and ``a = ȳ − b x̄``.
- ``"ols_fixed"``: least squares through a fixed intercept ``c`` at x = 0,
  ``b = Σx(y − c) / Σx²``; a temporal x is fitted by ``"ols"`` instead.
- ``"tls"``: orthogonal regression, the major axis of the rows.

The coefficient is Pearson's r or Spearman's ρ (r of the ranks, ties at
their mean rank); its p-value is of the t test of no correlation. Student's
t distribution (`t_cdf`, `t_quantile`) is written here because ddviz does
not depend on scipy.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from functools import lru_cache

import numpy as np
import polars as pl

from ddviz.shared.scatter import Smoothing

# Points of each line, evenly spaced along x's axis from its least to its
# greatest x.
LINE_POINTS = 128
# Rows whose ranks are found at a time (`_rank_sums`): the lines are read in
# passes of about this many rows, a line of more in a pass of its own.
# Ranking 100M rows of 5 lines in one query grew past 8.6GB; in passes the
# overview peaked at 5.5-5.9GB (`docs/spec/chart-elements.md`, "平滑線の直線の集約").
RANK_ROWS_PER_PASS = 25_000_000

CELL = "__cell"
SERIES = "__series"
_X = "__x"
_Y = "__y"
_N = "__n"
_MX = "__mx"
_MY = "__my"
_LO = "__lo"
_HI = "__hi"
_YLO = "__ylo"
_YHI = "__yhi"
_SXX = "__sxx"
_SXY = "__sxy"
_SYY = "__syy"
_RXX = "__rxx"
_RXY = "__rxy"
_RYY = "__ryy"

# The continued fraction of the incomplete beta function: its precision and
# the most terms it takes (Lentz's method).
_EPS = 1e-16
_TINY = 1e-300
_MAX_TERMS = 100_000
# Bisection of the t distribution's quantiles stops at this relative width.
_QUANTILE_PRECISION = 1e-12
# Stirling's series gives log Γ(a) − log Γ(a + b) from this a on.
_STIRLING_FROM = 20.0


@dataclass(frozen=True)
class Sums:
    """The sums over the rows of one line.

    Parameters
    ----------
    n : int
        The rows.
    x_mean, y_mean : float
        The means of x and y.
    sxx, sxy, syy : float
        Σ(x − x̄)², Σ(x − x̄)(y − ȳ) and Σ(y − ȳ)².
    x_min, x_max : float
        The least and the greatest x.
    rho : float or None
        Spearman's ρ, when asked for and defined.
    """

    n: int
    x_mean: float
    y_mean: float
    sxx: float
    sxy: float
    syy: float
    x_min: float
    x_max: float
    rho: float | None = None


def line_sums(
    frame: pl.LazyFrame,
    x: pl.Expr,
    y: pl.Expr,
    cell: pl.Expr,
    series: pl.Expr,
    ranks: bool,
) -> pl.DataFrame:
    """Return the sums of each line over its rows (`Sums`), in two passes: the means, then the sums centered on them.

    Parameters
    ----------
    frame : polars.LazyFrame
        The rows drawn by the lines, x and y on their axes.
    x, y : polars.Expr
        The rows' x and y.
    cell, series : polars.Expr
        Each row's facet cell and series.
    ranks : bool
        Whether to add the centered sums of the ranks for Spearman's ρ,
        which ranks the rows of each line (`_rank_sums`).

    Returns
    -------
    polars.DataFrame
        One row per line, by `CELL` and `SERIES`.
    """
    rows = frame.select(
        cell.alias(CELL), series.alias(SERIES), x.alias(_X), y.alias(_Y)
    )
    means = (
        rows.group_by(CELL, SERIES)
        .agg(
            pl.len().alias(_N),
            pl.col(_X).mean().alias(_MX),
            pl.col(_Y).mean().alias(_MY),
            pl.col(_X).min().alias(_LO),
            pl.col(_X).max().alias(_HI),
            pl.col(_Y).min().alias(_YLO),
            pl.col(_Y).max().alias(_YHI),
        )
        .collect(engine="streaming")
    )
    dx = pl.col(_X) - pl.col(_MX)
    dy = pl.col(_Y) - pl.col(_MY)
    centered = (
        rows.join(means.lazy().select(CELL, SERIES, _MX, _MY), on=[CELL, SERIES])
        .group_by(CELL, SERIES)
        .agg(
            (dx * dx).sum().alias(_SXX),
            (dx * dy).sum().alias(_SXY),
            (dy * dy).sum().alias(_SYY),
        )
        .collect(engine="streaming")
    )
    sums = means.join(centered, on=[CELL, SERIES])
    if ranks:
        sums = sums.join(_rank_sums(rows, means), on=[CELL, SERIES])
    return sums.sort(CELL, SERIES)


def _rank_sums(rows: pl.LazyFrame, means: pl.DataFrame) -> pl.DataFrame:
    """Return the sums of the ranks of x and y of each line (ties at their mean rank), centered on their mean (n + 1) / 2.

    The lines are read in passes of about `RANK_ROWS_PER_PASS` rows
    (`_passes`), each line ranked on its own.
    """
    found = []
    for keys in _passes(means):
        frame = rows.join(keys.lazy(), on=[CELL, SERIES]).collect(engine="streaming")
        for (cell, series), part in frame.group_by(CELL, SERIES):
            ranked = part.select(pl.col(_X).rank("average"), pl.col(_Y).rank("average"))
            middle = (part.height + 1) / 2
            rx = ranked[_X].to_numpy() - middle
            ry = ranked[_Y].to_numpy() - middle
            found.append((cell, series, float(rx @ rx), float(rx @ ry), float(ry @ ry)))
        del frame
    schema = {CELL: means.schema[CELL], SERIES: means.schema[SERIES]}
    schema |= {_RXX: pl.Float64(), _RXY: pl.Float64(), _RYY: pl.Float64()}
    return pl.DataFrame(found, schema=schema, orient="row")


def _passes(means: pl.DataFrame) -> list[pl.DataFrame]:
    """Return the lines (`CELL`, `SERIES`) of each pass of `_rank_sums`: of at most `RANK_ROWS_PER_PASS` rows, or one line of more."""
    passes, start, taken = [], 0, 0
    for i, n in enumerate(means[_N].to_list()):
        if i > start and taken + n > RANK_ROWS_PER_PASS:
            passes.append(means[start:i].select(CELL, SERIES))
            start, taken = i, 0
        taken += n
    if start < means.height:
        passes.append(means[start:].select(CELL, SERIES))
    return passes


def _sums_of(row: dict) -> Sums:
    """Return the sums of one row of `line_sums`.

    A column of one value has no spread: its centered sums are 0, though the
    rounding of its mean leaves them a little above.
    """
    rho = None
    if _RXY in row:
        rho = _correlation(row[_RXX], row[_RXY], row[_RYY])
    flat_x = row[_LO] == row[_HI]
    flat_y = row[_YLO] == row[_YHI]
    return Sums(
        n=int(row[_N]),
        x_mean=row[_MX],
        y_mean=row[_MY],
        sxx=0.0 if flat_x else row[_SXX],
        sxy=0.0 if flat_x or flat_y else row[_SXY],
        syy=0.0 if flat_y else row[_SYY],
        x_min=row[_LO],
        x_max=row[_HI],
        rho=rho,
    )


def _correlation(sxx: float, sxy: float, syy: float) -> float | None:
    """Return the correlation of centered sums, within [−1, 1]; None when x or y has no spread."""
    if not (sxx > 0 and syy > 0):
        return None
    return min(1.0, max(-1.0, sxy / math.sqrt(sxx * syy)))


@dataclass(frozen=True)
class _Line:
    """A straight line fitted to a line's rows.

    ``sse`` and ``df`` are the residual sum of squares and its degrees of
    freedom, ``r2`` the coefficient of determination (None for the
    methods without them).
    """

    slope: float
    intercept: float
    r2: float | None = None
    sse: float | None = None
    df: int | None = None


def _ols(s: Sums, r: float | None) -> _Line | None:
    """Return the least-squares line, None when x has no spread."""
    if not s.sxx > 0:
        return None
    b = s.sxy / s.sxx
    return _Line(
        slope=b,
        intercept=s.y_mean - b * s.x_mean,
        r2=None if r is None else r * r,
        sse=max(s.syy - b * s.sxy, 0.0),
        df=s.n - 2,
    )


def _ols_fixed(s: Sums, c: float) -> _Line | None:
    """Return the least-squares line through (0, c), None when every x is 0."""
    sxx0 = s.sxx + s.n * s.x_mean * s.x_mean
    if not sxx0 > 0:
        return None
    d = s.y_mean - c
    sxy_c = s.sxy + s.n * s.x_mean * d
    syy_c = s.syy + s.n * d * d
    b = sxy_c / sxx0
    sse = max(syy_c - b * sxy_c, 0.0)
    return _Line(
        slope=b,
        intercept=c,
        r2=1 - sse / s.syy if s.syy > 0 else None,
        sse=sse,
        df=s.n - 1,
    )


def _tls(s: Sums) -> _Line | None:
    """Return the orthogonal regression's line (the major axis), None when it is vertical or x has no spread."""
    if not s.sxx > 0:
        return None
    if s.sxy == 0:
        if s.sxx < s.syy:
            return None
        b = 0.0
    else:
        # (Syy − Sxx + √((Syy − Sxx)² + 4 Sxy²)) / (2 Sxy), written
        # without the cancellation of its numerator when Syy < Sxx.
        d = s.syy - s.sxx
        root = math.hypot(d, 2 * s.sxy)
        b = (d + root) / (2 * s.sxy) if d >= 0 else 2 * s.sxy / (root - d)
    return _Line(slope=b, intercept=s.y_mean - b * s.x_mean)


def fit_values(s: Sums, smoothing: Smoothing, temporal: bool) -> dict | None:
    """Return what a straight line of a line's rows is, as the page shows and draws it, or None for no line.

    Parameters
    ----------
    s : Sums
        The sums of the line's rows.
    smoothing : Smoothing
        The method (`ddviz.shared.scatter.LINE_METHODS`), the intercept of
        ``"ols_fixed"`` and the coefficient.
    temporal : bool
        Whether x is a temporal column, whose intercept is not fixed:
        ``"ols_fixed"`` fits ``"ols"``.

    Returns
    -------
    dict or None
        ``{"method", "coef_name", "n", "slope", "intercept", "coef", "r2",
        "p", "df", "t975", "x_mean", "sxx", "sxx0", "s"}``: the method
        fitted, the coefficient's name (``"pearson"`` or ``"spearman"``)
        and value, R², the p-value of no correlation, the residuals'
        degrees of freedom, the t distribution's 97.5% point at them, x̄,
        Sxx, Σx² (``"ols_fixed"`` only) and the residuals' standard
        deviation; None where not found. None without a line: fewer than 2
        rows, x without spread (every x 0 for ``"ols_fixed"``), or a
        vertical orthogonal regression.
    """
    method = "ols" if smoothing.method == "ols_fixed" and temporal else smoothing.method
    if s.n < 2:
        return None
    r = _correlation(s.sxx, s.sxy, s.syy)
    if method == "ols":
        line = _ols(s, r)
    elif method == "ols_fixed":
        line = _ols_fixed(s, smoothing.intercept)
    else:
        line = _tls(s)
    if line is None:
        return None
    coef = r if smoothing.coef == "pearson" else s.rho
    spread = None
    if line.df is not None and line.sse is not None and line.df >= 1:
        spread = math.sqrt(line.sse / line.df)
    return {
        "method": method,
        "coef_name": smoothing.coef,
        "n": s.n,
        "slope": line.slope,
        "intercept": line.intercept,
        "coef": coef,
        "r2": line.r2,
        "p": p_value(coef, s.n),
        "df": line.df,
        "t975": None if spread is None else t_quantile(0.975, line.df),
        "x_mean": s.x_mean,
        "sxx": s.sxx,
        "sxx0": s.sxx + s.n * s.x_mean * s.x_mean if method == "ols_fixed" else None,
        "s": spread,
    }


def line_points(
    slope: float, intercept: float, lo: float, hi: float, log: bool
) -> tuple[list[float], list[float]]:
    """Return `LINE_POINTS` points of a straight line from x `lo` to `hi`, evenly spaced along x's axis (at log10 on a log axis)."""
    if log:
        xs = np.logspace(math.log10(lo), math.log10(hi), LINE_POINTS)
    else:
        xs = np.linspace(lo, hi, LINE_POINTS)
    return xs.tolist(), (intercept + slope * xs).tolist()


def fit_lines(
    sums: pl.DataFrame, smoothing: Smoothing, temporal: bool, log: bool
) -> tuple[list[tuple[int, int, list, list]], list[tuple[int, int, dict]]]:
    """Return the straight line of each facet cell and series that has one, and what was fitted.

    Parameters
    ----------
    sums : polars.DataFrame
        What `line_sums` returns.
    smoothing : Smoothing
        The method and its settings.
    temporal : bool
        Whether x is a temporal column (`fit_values`).
    log : bool
        Whether x is on a log axis (`line_points`).

    Returns
    -------
    tuple of list
        ``(cell, series, xs, ys)`` per line and ``(cell, series, fit)``
        per line (`fit_values`), in the order of the cells and the series.
    """
    lines, fits = [], []
    for row in sums.iter_rows(named=True):
        s = _sums_of(row)
        fit = fit_values(s, smoothing, temporal)
        if fit is None:
            continue
        cell, series = int(row[CELL]), int(row[SERIES])
        xs, ys = line_points(fit["slope"], fit["intercept"], s.x_min, s.x_max, log)
        lines.append((cell, series, xs, ys))
        fits.append((cell, series, fit))
    return lines, fits


def p_value(coef: float | None, n: int) -> float | None:
    """Return the two-sided p-value of the t test of no correlation, for a coefficient of `n` rows.

    ``t = c √((n − 2) / (1 − c²))`` on n − 2 degrees of freedom (for
    Spearman's ρ, the same t approximation); 0 for ``|c| = 1``, None with
    fewer than 3 rows or no coefficient.
    """
    if coef is None or n < 3:
        return None
    if abs(coef) >= 1:
        return 0.0
    t = abs(coef) * math.sqrt((n - 2) / (1 - coef * coef))
    return min(1.0, 2 * _t_tail(t, n - 2))


def t_cdf(t: float, df: float) -> float:
    """Return Student's t distribution function at `t` for `df` degrees of freedom.

    Parameters
    ----------
    t : float
        The value.
    df : float
        The degrees of freedom, above 0.

    Returns
    -------
    float
        P(T ≤ t).
    """
    tail = _t_tail(abs(t), df)
    return 1 - tail if t > 0 else tail


@lru_cache(maxsize=4096)
def t_quantile(q: float, df: float) -> float:
    """Return the `q` quantile of Student's t distribution for `df` degrees of freedom, by bisection of `t_cdf`.

    Parameters
    ----------
    q : float
        The probability, within (0, 1).
    df : float
        The degrees of freedom, above 0.

    Returns
    -------
    float
        The t of ``t_cdf(t, df) = q``, to a relative 1e-12.
    """
    if q < 0.5:
        return -t_quantile(1 - q, df)
    if q == 0.5:
        return 0.0
    lo, hi = 0.0, 1.0
    while t_cdf(hi, df) < q:
        lo, hi = hi, 2 * hi
    while hi - lo > _QUANTILE_PRECISION * hi:
        mid = (lo + hi) / 2
        if t_cdf(mid, df) < q:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


def _t_tail(t: float, df: float) -> float:
    """Return P(T > t) for t ≥ 0, to a relative precision however small."""
    tt = t * t
    # x = df / (df + t²) and 1 − x, each found without the other's rounding.
    x = df / (df + tt)
    y = tt / (df + tt)
    return 0.5 * _incomplete_beta(df / 2, 0.5, x, y)


def _incomplete_beta(a: float, b: float, x: float, y: float) -> float:
    """Return the regularized incomplete beta function I_x(a, b), given y = 1 − x.

    By its continued fraction (Lentz's method) where it converges fast, and
    by ``1 − I_y(b, a)`` elsewhere.
    """
    if x <= 0:
        return 0.0
    if y <= 0:
        return 1.0
    log_x = math.log(x) if x < 0.5 else math.log1p(-y)
    log_y = math.log(y) if y < 0.5 else math.log1p(-x)
    front = math.exp(a * log_x + b * log_y - _log_beta(a, b))
    if x < (a + 1) / (a + b + 2):
        return front * _beta_fraction(a, b, x) / a
    return 1 - front * _beta_fraction(b, a, y) / b


def _log_beta(a: float, b: float) -> float:
    """Return log B(a, b), without the cancellation of two large log Γ when one of a, b is large."""
    a, b = max(a, b), min(a, b)
    if a < _STIRLING_FROM:
        return math.lgamma(a) + math.lgamma(b) - math.lgamma(a + b)
    # log Γ(a) − log Γ(a + b) by Stirling's series:
    # (a − ½) log a − (a + b − ½) log(a + b) + b + ω(a) − ω(a + b).
    diff = (
        -(a - 0.5) * math.log1p(b / a)
        - b * math.log(a + b)
        + b
        + _stirling(a)
        - _stirling(a + b)
    )
    return math.lgamma(b) + diff


def _stirling(z: float) -> float:
    """Return the correction ω(z) = log Γ(z) − (z − ½) log z + z − ½ log 2π, by its series (z ≥ 20)."""
    z2 = z * z
    return (
        1 / 12 - (1 / 360 - (1 / 1260 - (1 / 1680 - 1 / (1188 * z2)) / z2) / z2) / z2
    ) / z


def _beta_fraction(a: float, b: float, x: float) -> float:
    """Return the continued fraction of I_x(a, b) (Numerical Recipes' ``betacf``), by Lentz's method."""
    qab, qap, qam = a + b, a + 1, a - 1
    c = 1.0
    d = _nonzero(1 - qab * x / qap)
    d = 1 / d
    h = d
    for m in range(1, _MAX_TERMS):
        m2 = 2 * m
        aa = m * (b - m) * x / ((qam + m2) * (a + m2))
        d = 1 / _nonzero(1 + aa * d)
        c = _nonzero(1 + aa / c)
        h *= d * c
        aa = -(a + m) * (qab + m) * x / ((a + m2) * (qap + m2))
        d = 1 / _nonzero(1 + aa * d)
        c = _nonzero(1 + aa / c)
        step = d * c
        h *= step
        if abs(step - 1) < _EPS:
            return h
    raise ArithmeticError(f"the incomplete beta's fraction did not converge: {a}, {b}, {x}")


def _nonzero(value: float) -> float:
    """Return `value`, or a tiny number in place of 0 (Lentz's method)."""
    return value if abs(value) >= _TINY else _TINY
