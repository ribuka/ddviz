"""Student's t distribution: its distribution function and quantiles, shared by the bars' confidence intervals and the straight lines' p-values and bands (Issue #717)."""

from __future__ import annotations

import math
from statistics import NormalDist

import pytest

from ddviz.compute.tdist import t_cdf, t_quantile


def test_the_distribution_function_is_the_closed_forms() -> None:
    """For 1 and 2 degrees of freedom the distribution function is Cauchy's and its closed form, to 1e-12."""
    for t in (-1e4, -30.0, -5.0, -2.0, -0.5, 0.0, 0.3, 1.0, 2.0, 5.0, 12.7, 1e3):
        assert abs(t_cdf(t, 1) - (0.5 + math.atan(t) / math.pi)) <= 1e-12
        assert abs(t_cdf(t, 2) - (0.5 + t / (2 * math.sqrt(2 + t * t)))) <= 1e-12


def test_a_million_degrees_of_freedom_are_nearly_normal() -> None:
    """At 10⁶ degrees of freedom, the distribution function is the normal one less its first term in 1/ν, to 1e-12, and the quantile the normal one plus it."""
    nu = 1e6
    normal = NormalDist()
    for t in (-4.0, -2.0, -1.0, -0.3, 0.0, 0.5, 1.5, 2.0, 3.0, 4.0):
        expected = normal.cdf(t) - normal.pdf(t) * (t**3 + t) / (4 * nu)
        assert abs(t_cdf(t, nu) - expected) <= 1e-12
    for q in (0.6, 0.9, 0.975, 0.999):
        z = normal.inv_cdf(q)
        assert t_quantile(q, nu) == pytest.approx(z + (z**3 + z) / (4 * nu), rel=1e-10)


@pytest.mark.parametrize(
    ("df", "expected"),
    [(1, 12.7062047361747), (2, 4.30265272974946), (10, 2.22813885198627)],
)
def test_the_975_points_are_the_tables(df: int, expected: float) -> None:
    """The 97.5% points are the known values, to a relative 1e-10, and the 2.5% points their negatives."""
    assert t_quantile(0.975, df) == pytest.approx(expected, rel=1e-10)
    assert t_quantile(0.025, df) == pytest.approx(-expected, rel=1e-10)


@pytest.mark.parametrize(
    ("df", "quantile"),
    [
        (1, 12.7062),
        (2, 4.3027),
        (5, 2.5706),
        (10, 2.2281),
        (30, 2.0423),
        (100, 1.9840),
        (1000, 1.9623),
    ],
)
def test_t_quantile_is_that_of_the_table_of_t(df: int, quantile: float) -> None:
    """The 97.5 % point of Student's t is that of a table of t, to its 4 decimals (Issue #657)."""
    assert abs(t_quantile(0.975, df) - quantile) <= 1e-4


def test_t_quantile_is_symmetric_about_0() -> None:
    """The lower quantiles are the upper ones negated, and the median is 0."""
    assert t_quantile(0.025, 4) == pytest.approx(-t_quantile(0.975, 4), rel=1e-12)
    assert t_quantile(0.5, 3) == 0.0


@pytest.mark.parametrize(("p", "df"), [(0.0, 3), (1.0, 3), (0.975, 0), (0.975, -1)])
def test_t_quantile_refuses_a_probability_or_freedom_out_of_range(p: float, df: float) -> None:
    """A probability outside (0, 1) or degrees of freedom not above 0 have no quantile."""
    with pytest.raises(ValueError, match="t_quantile"):
        t_quantile(p, df)
