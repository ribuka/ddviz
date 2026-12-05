"""Straight lines of the smoothing lines: least squares, a fixed intercept and orthogonal regression over each line's rows, their r, ρ, R² and p, and Student's t distribution (Issue #462)."""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path
from statistics import NormalDist

import numpy as np
import polars as pl
import pytest

from ddviz.compute import regress
from ddviz.compute.aggregate import aggregate
from ddviz.compute.regress import (
    LINE_POINTS,
    Sums,
    fit_lines,
    fit_values,
    line_sums,
    p_value,
    t_cdf,
    t_quantile,
)
from ddviz.shared.scatter import Filter, ScatterSpec, Smoothing, View

N = 3000
GROUPS = ["a", "b"]
COLORS = ["r", "s"]
# x of a datetime: milliseconds since the epoch, about 2023-11.
EPOCH_MS = 1.7e12


def frame_of(x0: float, x_span: float) -> pl.DataFrame:
    """Return random rows with two Facet column levels and two colors, each pair of its own trend, x from `x0` over `x_span` with ties, and rows no panel draws."""
    rng = np.random.default_rng(462)
    g = rng.choice(GROUPS, N)
    c = rng.choice(COLORS, N)
    # Ties in x and y, for the mean ranks of Spearman's ρ.
    u = np.round(rng.uniform(0, 1, N), 2)
    slope = np.where(g == "a", 2.0, -0.5) + np.where(c == "r", 0.0, 1.5)
    y = np.round(1 + slope * u + rng.normal(0, 0.4, N), 1)
    frame = pl.DataFrame({"x": x0 + u * x_span, "y": y, "g": g, "color": c})
    # Rows no line takes: a missing x or y, a missing Facet column or color.
    nulls = pl.DataFrame(
        {
            "x": [None, x0, float("nan"), x0, x0],
            "y": [1.0, None, 2.0, float("inf"), 4.0],
            "g": ["a", "b", "a", "a", None],
            "color": ["r", "r", "s", "s", "r"],
        }
    )
    return pl.concat([frame, nulls])


def spec_of(tmp_path: Path, frame: pl.DataFrame, smoothing: Smoothing, **more: object) -> ScatterSpec:
    """Return x against y with Facet column g and Color color, smoothing lines of `smoothing` and no points."""
    path = tmp_path / "rows.parquet"
    frame.write_parquet(path, row_group_size=700)
    return ScatterSpec(
        files={c: [str(path)] for c in frame.columns},
        x=["x"],
        y=["y"],
        color="color",
        row=None,
        col="g",
        width=600,
        height=300,
        hover=["x", "y"],
        points=False,
        smooth=smoothing,
        **more,
    )


def fits_of(spec: ScatterSpec) -> dict[tuple[str, str], dict]:
    """Return the fit of each Facet column level and color of the only pair."""
    agg = aggregate(spec)
    (pair,) = agg.smooths
    assert len(pair.lines) == len(pair.fits) == 4
    return {(agg.levels["col"][col], agg.levels["color"][s]): fit for _, col, s, fit in pair.fits}


def rows_of(frame: pl.DataFrame, g: str, c: str) -> tuple[np.ndarray, np.ndarray]:
    """Return the x and y of the rows of Facet column level `g` and color `c` that a line takes."""
    rows = frame.filter(
        pl.col("x").is_finite(), pl.col("y").is_finite(), pl.col("g") == g, pl.col("color") == c
    )
    return rows["x"].to_numpy(), rows["y"].to_numpy()


def mean_ranks(v: np.ndarray) -> np.ndarray:
    """Return the ranks of `v` from 1, ties at their mean rank."""
    ranks = np.empty(len(v))
    ranks[np.argsort(v, kind="stable")] = np.arange(1, len(v) + 1)
    _, inverse, counts = np.unique(v, return_inverse=True, return_counts=True)
    return (np.bincount(inverse, weights=ranks) / counts)[inverse]


def close(found: float, expected: float) -> None:
    """Assert a relative error within 1e-9."""
    assert found == pytest.approx(expected, rel=1e-9, abs=0)


@pytest.mark.parametrize("coef", ["pearson", "spearman"])
def test_least_squares_is_numpys(tmp_path: Path, coef: str) -> None:
    """The slope and intercept are numpy's polyfit, r and R² numpy's corrcoef, ρ corrcoef of the mean ranks."""
    frame = frame_of(0.0, 10.0)
    fits = fits_of(spec_of(tmp_path, frame, Smoothing("ols", coef=coef)))
    for g in GROUPS:
        for c in COLORS:
            x, y = rows_of(frame, g, c)
            fit = fits[g, c]
            slope, intercept = np.polyfit(x, y, 1)
            r = np.corrcoef(x, y)[0, 1]
            rho = np.corrcoef(mean_ranks(x), mean_ranks(y))[0, 1]
            assert (fit["method"], fit["coef_name"], fit["n"]) == ("ols", coef, len(x))
            close(fit["slope"], slope)
            close(fit["intercept"], intercept)
            close(fit["coef"], r if coef == "pearson" else rho)
            close(fit["r2"], r * r)
            assert fit["df"] == len(x) - 2
            residuals = y - intercept - slope * x
            close(fit["s"], math.sqrt((residuals**2).sum() / (len(x) - 2)))
            close(fit["x_mean"], x.mean())
            close(fit["sxx"], ((x - x.mean()) ** 2).sum())
            assert fit["sxx0"] is None


@pytest.mark.parametrize("per_pass", [10, 1600])
def test_the_ranks_are_found_in_passes_of_lines(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, per_pass: int
) -> None:
    """Ranked a few lines at a time (one each, or two of about 750 rows), ρ is the same."""
    monkeypatch.setattr(regress, "RANK_ROWS_PER_PASS", per_pass)
    frame = frame_of(0.0, 10.0)
    fits = fits_of(spec_of(tmp_path, frame, Smoothing("ols", coef="spearman")))
    for g in GROUPS:
        for c in COLORS:
            x, y = rows_of(frame, g, c)
            close(fits[g, c]["coef"], np.corrcoef(mean_ranks(x), mean_ranks(y))[0, 1])


def test_a_fixed_intercept_is_numpys_least_squares(tmp_path: Path) -> None:
    """Through a fixed intercept, the slope is numpy's lstsq of y − c on x alone, and R² is 1 − SSE / Syy."""
    frame = frame_of(0.0, 10.0)
    fits = fits_of(spec_of(tmp_path, frame, Smoothing("ols_fixed", intercept=2.5)))
    for g in GROUPS:
        for c in COLORS:
            x, y = rows_of(frame, g, c)
            fit = fits[g, c]
            (slope,), *_ = np.linalg.lstsq(x[:, None], y - 2.5, rcond=None)
            sse = ((y - 2.5 - slope * x) ** 2).sum()
            assert (fit["method"], fit["intercept"], fit["df"]) == ("ols_fixed", 2.5, len(x) - 1)
            close(fit["slope"], slope)
            close(fit["r2"], 1 - sse / ((y - y.mean()) ** 2).sum())
            close(fit["s"], math.sqrt(sse / (len(x) - 1)))
            close(fit["sxx0"], (x * x).sum())
            close(fit["coef"], np.corrcoef(x, y)[0, 1])


def test_orthogonal_regression_is_the_major_axis(tmp_path: Path) -> None:
    """The orthogonal regression's slope is that of the covariance matrix's largest eigenvector; it has no R² and no bands."""
    frame = frame_of(0.0, 10.0)
    fits = fits_of(spec_of(tmp_path, frame, Smoothing("tls")))
    for g in GROUPS:
        for c in COLORS:
            x, y = rows_of(frame, g, c)
            fit = fits[g, c]
            values, vectors = np.linalg.eigh(np.cov(x, y))
            vx, vy = vectors[:, np.argmax(values)]
            close(fit["slope"], vy / vx)
            close(fit["intercept"], y.mean() - vy / vx * x.mean())
            close(fit["coef"], np.corrcoef(x, y)[0, 1])
            assert [fit[k] for k in ("r2", "df", "t975", "s", "sxx0")] == [None] * 5


@pytest.mark.parametrize("method", ["ols", "ols_fixed", "tls"])
def test_an_x_of_milliseconds_since_the_epoch_keeps_its_digits(tmp_path: Path, method: str) -> None:
    """A datetime's x of about 1.7e12 gives the values numpy finds with x less its least value; its intercept is not fixed."""
    frame = frame_of(EPOCH_MS, 86_400_000.0)
    smoothing = Smoothing(method, intercept=2.5, coef="spearman")
    fits = fits_of(spec_of(tmp_path, frame, smoothing, temporal={"x": "datetime"}))
    for g in GROUPS:
        for c in COLORS:
            x, y = rows_of(frame, g, c)
            shifted = x - x.min()
            fit = fits[g, c]
            if method == "tls":
                values, vectors = np.linalg.eigh(np.cov(shifted, y))
                vx, vy = vectors[:, np.argmax(values)]
                slope = vy / vx
                intercept = y.mean() - slope * shifted.mean()
            else:
                slope, intercept = np.polyfit(shifted, y, 1)
                close(fit["r2"], np.corrcoef(shifted, y)[0, 1] ** 2)
            # The fixed intercept is of x = 0, the epoch: least squares instead.
            assert fit["method"] == ("tls" if method == "tls" else "ols")
            close(fit["slope"], slope)
            close(fit["intercept"] + fit["slope"] * x.min(), intercept)
            close(fit["coef"], np.corrcoef(mean_ranks(shifted), mean_ranks(y))[0, 1])
            close(fit["sxx"], ((shifted - shifted.mean()) ** 2).sum())


def test_each_line_runs_over_its_rows_at_even_steps_of_the_axis(tmp_path: Path) -> None:
    """A line's points run from its least x to its greatest at even steps of x, of log10 x on a log axis, along y = a + b x."""
    frame = frame_of(1.0, 10.0)
    for log in (False, True):
        agg = aggregate(spec_of(tmp_path, frame, Smoothing("ols"), log_x=["x"] if log else []))
        (pair,) = agg.smooths
        fit_of = {(row, col, s): fit for row, col, s, fit in pair.fits}
        for row, col, s, xs, ys in pair.lines:
            x, _ = rows_of(frame, agg.levels["col"][col], agg.levels["color"][s])
            fit = fit_of[row, col, s]
            assert len(xs) == LINE_POINTS
            assert (xs[0], xs[-1]) == pytest.approx((x.min(), x.max()))
            steps = np.diff(np.log10(xs) if log else xs)
            np.testing.assert_allclose(steps, steps[0])
            np.testing.assert_allclose(ys, fit["intercept"] + fit["slope"] * np.array(xs))


def test_a_view_keeps_the_fits_and_another_filter_fits_again(tmp_path: Path) -> None:
    """A zoom keeps the overview's lines and fits; a filter fits the rows it keeps."""
    spec = spec_of(tmp_path, frame_of(0.0, 10.0), Smoothing("ols"))
    agg = aggregate(spec)
    view = View(
        x_ranges=[[0.0, 1.0]],
        y_ranges=[list(r) for r in agg.y_ranges],
        levels=agg.all_levels,
        facets={"row": agg.levels["row"], "col": agg.levels["col"]},
        smooths=agg.smooths,
    )
    assert aggregate(replace(spec, view=view)).smooths == agg.smooths
    narrowed = aggregate(
        replace(spec, view=replace(view, facets=None, smooths=[]), filters=[Filter("x", range=[0.0, 5.0])])
    )
    (pair,) = narrowed.smooths
    assert max(x for line in pair.lines for x in line[3]) <= 5
    assert sum(fit["n"] for *_, fit in pair.fits) < sum(fit["n"] for *_, fit in agg.smooths[0].fits)


def test_the_curves_have_no_fits(tmp_path: Path) -> None:
    """The methods that bin the rows have lines and no fits."""
    agg = aggregate(spec_of(tmp_path, frame_of(0.0, 10.0), Smoothing("gcv")))
    (pair,) = agg.smooths
    assert len(pair.lines) == 4
    assert pair.fits == []


def sums(x: list[float], y: list[float], coef: str = "pearson") -> pl.DataFrame:
    """Return the sums of one line of rows (x, y)."""
    frame = pl.LazyFrame({"x": x, "y": y}, schema={"x": pl.Float64, "y": pl.Float64})
    return line_sums(frame, pl.col("x"), pl.col("y"), pl.lit(0), pl.lit(0), coef == "spearman")


@pytest.mark.parametrize("method", ["ols", "ols_fixed", "tls"])
def test_one_row_and_one_x_draw_no_line(method: str) -> None:
    """One row draws no line, nor rows of one x (for a fixed intercept, rows all at x = 0)."""
    smoothing = Smoothing(method, intercept=1.0)
    assert fit_lines(sums([2.0], [3.0]), smoothing, False, False) == ([], [])
    one_x = [0.0, 0.0, 0.0] if method == "ols_fixed" else [2.0, 2.0, 2.0]
    assert fit_lines(sums(one_x, [1.0, 2.0, 4.0]), smoothing, False, False) == ([], [])


def test_columns_of_one_value_have_no_spread() -> None:
    """Columns of one value that is no exact double (whose means round) have no spread: no line nor r of one x; a flat line without r of one y; a fixed intercept still fits one x not 0 (review of PR #468)."""
    x, y = [0.1] * 1000, [0.3] * 1000
    for method in ("ols", "tls"):
        assert fit_lines(sums(x, y), Smoothing(method), False, False) == ([], [])
    ((_, _, fixed),) = fit_lines(sums(x, y, "spearman"), Smoothing("ols_fixed", intercept=0.2, coef="spearman"), False, False)[1]
    assert fixed["slope"] == pytest.approx(1.0)
    assert (fixed["coef"], fixed["r2"], fixed["p"]) == (None, None, None)
    spread = [0.1 * i for i in range(1000)]
    ((_, _, flat),) = fit_lines(sums(spread, y), Smoothing("ols"), False, False)[1]
    assert (flat["slope"], flat["coef"], flat["r2"], flat["p"]) == (0.0, None, None, None)
    assert flat["intercept"] == pytest.approx(0.3)


def test_orthogonal_regression_without_covariance() -> None:
    """Without covariance the orthogonal regression is flat when x spreads at least as much as y, and vertical (no line) otherwise."""
    tls = Smoothing("tls")
    x = [-1.0, 1.0, -1.0, 1.0]
    (_, _, _, ys), = fit_lines(sums(x, [-1.0, -1.0, 1.0, 1.0]), tls, False, False)[0]
    assert set(ys) == {0.0}
    (_, _, _, ys), = fit_lines(sums(x, [-0.5, -0.5, 0.5, 0.5]), tls, False, False)[0]
    assert set(ys) == {0.0}
    assert fit_lines(sums(x, [-2.0, -2.0, 2.0, 2.0]), tls, False, False) == ([], [])


def test_a_fixed_intercept_of_a_temporal_x_is_least_squares() -> None:
    """For a temporal x the fixed intercept is dropped: the values of least squares, recorded as such."""
    found = sums([1.0, 2.0, 3.0, 5.0], [2.0, 2.5, 4.5, 5.0])
    ((_, _, ols),) = fit_lines(found, Smoothing("ols"), True, False)[1]
    ((_, _, fixed),) = fit_lines(found, Smoothing("ols_fixed", intercept=9.0), True, False)[1]
    assert fixed == ols
    assert fixed["method"] == "ols"


def test_two_rows_have_no_p_and_no_bands() -> None:
    """Two rows make a line with r but no p, no residual degrees of freedom and so no bands."""
    s = Sums(n=2, x_mean=1.5, y_mean=2.0, sxx=0.5, sxy=0.5, syy=0.5, x_min=1.0, x_max=2.0)
    fit = fit_values(s, Smoothing("ols"), False)
    assert (fit["coef"], fit["p"], fit["df"], fit["t975"], fit["s"]) == (pytest.approx(1.0), None, 0, None, None)


@pytest.mark.parametrize("n", [3, 4])
def test_p_is_the_t_test_of_no_correlation(n: int) -> None:
    """The p-value of r is the two-sided t test on n − 2 degrees of freedom: the closed forms of 1 and 2; 0 at |r| = 1."""
    for r in (-0.9, -0.3, 0.05, 0.6, 0.99):
        t = abs(r) * math.sqrt((n - 2) / (1 - r * r))
        if n == 3:
            expected = 1 - 2 * math.atan(t) / math.pi
        else:
            expected = 1 - t / math.sqrt(2 + t * t)
        assert p_value(r, n) == pytest.approx(expected, rel=1e-12)
    assert p_value(1.0, n) == p_value(-1.0, n) == 0.0
    assert p_value(0.5, 2) is None
    assert p_value(None, n) is None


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
