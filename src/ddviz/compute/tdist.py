"""Student's t distribution: its distribution function, upper tail and quantiles.

The 95 % confidence interval of a bar of the mean (`ddviz.compute.barstats`)
and the p-value and confidence band of a straight smoothing line
(`ddviz.compute.regress`) both use it; it is written here, once, because
ddviz does not depend on scipy.

The distribution function is the regularized incomplete beta function,
found by its continued fraction (Lentz's method). log B(a, b) comes from
Stirling's series where a log Γ is large, so that the difference of two log
Γ does not lose its digits at many degrees of freedom; x and 1 − x are each
found without the other's rounding; a fraction that does not converge
raises `ArithmeticError`. A quantile is found by bisection of the
distribution function.
"""

from __future__ import annotations

import math
from functools import lru_cache

# The continued fraction of the incomplete beta function: its precision and
# the most terms it takes (Lentz's method).
_EPS = 1e-16
_TINY = 1e-300
_MAX_TERMS = 100_000
# Bisection of the t distribution's quantiles stops at this relative width.
_QUANTILE_PRECISION = 1e-12
# Stirling's series gives log Γ(a) − log Γ(a + b) from this a on.
_STIRLING_FROM = 20.0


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
    tail = t_tail(abs(t), df)
    return 1 - tail if t > 0 else tail


def t_tail(t: float, df: float) -> float:
    """Return the upper tail of Student's t distribution, to a relative precision however small.

    Parameters
    ----------
    t : float
        The value, at least 0.
    df : float
        The degrees of freedom, above 0.

    Returns
    -------
    float
        P(T > t).
    """
    tt = t * t
    # x = df / (df + t²) and 1 − x, each found without the other's rounding.
    x = df / (df + tt)
    y = tt / (df + tt)
    return 0.5 * _incomplete_beta(df / 2, 0.5, x, y)


# The bars of many groups of the same size, and the lines of the same
# degrees of freedom, share their quantile.
@lru_cache(maxsize=4096)
def t_quantile(p: float, df: float) -> float:
    """Return the quantile `p` of Student's t distribution for `df` degrees of freedom, by bisection of `t_cdf`.

    Parameters
    ----------
    p : float
        The probability, in (0, 1).
    df : float
        The degrees of freedom, above 0.

    Returns
    -------
    float
        The t of ``t_cdf(t, df) = p``, to a relative 1e-12.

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
    while t_cdf(hi, df) < p:
        lo, hi = hi, 2 * hi
    while hi - lo > _QUANTILE_PRECISION * hi:
        mid = (lo + hi) / 2
        if t_cdf(mid, df) < p:
            lo = mid
        else:
            hi = mid
    return (lo + hi) / 2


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
