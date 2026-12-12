"""JS: fithover.js, the hover of the straight smoothing lines: the nearest line within reach and the numbers of its fit (Issue #462)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

FIT = {
    "method": "ols",
    "coef_name": "pearson",
    "n": 12345,
    "slope": 2.000123456,
    "intercept": 1.5,
    "coef": 0.987654321,
    "r2": 0.975461,
    "p": 0.000123456,
}


def texts(page: Page, cases: list[list]) -> list[list[str]]:
    """Return `fitText` of each ``[fit, name, kind]``."""
    return page.evaluate(
        """async (cases) => {
          const { fitText } = await import("/static/js/fithover.js");
          return cases.map(([fit, name, kind]) => fitText(fit, name, kind));
        }""",
        cases,
    )


def test_the_numbers_of_a_least_squares_line(js_page: Page) -> None:
    """The series, the method, the slope, the intercept, r, R², p to 3 digits and the rows with separators, from the top."""
    (found,) = texts(js_page, [[FIT, "a", None]])
    assert found == [
        "a",
        "Line (least squares)",
        "Slope: 2.00012",
        "Intercept: 1.50000",
        "r: 0.987654",
        "R²: 0.975461",
        "p: 0.000123",
        "n: 12,345",
    ]


def test_the_lines_follow_the_method_and_the_coefficient(js_page: Page) -> None:
    """A fixed intercept is in the method's name; ρ for Spearman; no series name, coefficient, R² or p where there is none; a tiny p is a floor."""
    fixed = {**FIT, "method": "ols_fixed", "intercept": 2.5, "coef_name": "spearman", "p": 1e-300}
    tls = {**FIT, "method": "tls", "coef": None, "r2": None, "p": None, "n": 2}
    zero = {**FIT, "p": 0}
    found = texts(js_page, [[fixed, "", None], [tls, "", None], [zero, "", None]])
    assert found[0][:2] == ["Line (least squares, intercept = 2.5)", "Slope: 2.00012"]
    assert found[0][3:5] == ["ρ: 0.987654", "R²: 0.975461"]
    assert found[0][5] == "p: < 1e-16"
    assert found[1] == ["Line (orthogonal regression)", "Slope: 2.00012", "Intercept: 1.50000", "n: 2"]
    assert found[2][-2] == "p: < 1e-16"


@pytest.mark.parametrize(
    ("kind", "slope"),
    [("datetime", "Slope: 0.0123000 / day"), ("date", "Slope: 0.0123000 / day"), ("time", "Slope: 0.0123000 / day"), ("duration", "Slope: 0.0123000 / s")],
)
def test_a_temporal_x_has_a_slope_per_day_or_second_and_no_intercept(js_page: Page, kind: str, slope: str) -> None:
    """The slope of a date axis's x (milliseconds) is per day, of a duration's (seconds) per second; the intercept is not shown."""
    per_ms = 0.0123 / 86_400_000 if kind != "duration" else 0.0123
    (found,) = texts(js_page, [[{**FIT, "slope": per_ms}, "a", kind]])
    assert found[1:3] == ["Line (least squares)", slope]
    assert not any(line.startswith("Intercept") for line in found)


# A panel at 10..90 CSS px with data = CSS px − 10, two horizontal straight
# lines of series 0 (data y 20) and 1 (data y 50), and returns the series
# found at each point within 20 px (`fitAt`), or null.
FIND = """async ({ points, hidden, fits }) => {
  const { fitAt } = await import("/static/js/fithover.js");
  const axis = { _offset: 10, _length: 80, l2p: (v) => v };
  const xs = [0, 40, 80];
  const panel = { smooths: [[0, xs, [20, 20, 20]], [1, xs, [50, 50, 50]]], smooth_fits: fits };
  return points.map(([x, y]) => fitAt(panel, axis, axis, x, y, 20, new Set(hidden))?.[0] ?? null);
}"""


def test_the_nearest_line_within_20_px_answers(js_page: Page) -> None:
    """The nearest line within 20 px answers, a hidden series' never; without fits (a curve) no line does."""
    fits = [[0, FIT], [1, FIT]]
    # The lines lie at CSS y 30 and 60, from CSS x 10 to 90.
    points = [[50, 30], [50, 48], [50, 60], [50, 85], [50, 12], [95, 30]]
    found = js_page.evaluate(FIND, {"points": points, "hidden": [], "fits": fits})
    assert found == [0, 1, 1, None, 0, 0]
    assert js_page.evaluate(FIND, {"points": points, "hidden": [1], "fits": fits}) == [0, 0, None, None, 0, 0]
    assert js_page.evaluate(FIND, {"points": points, "hidden": [], "fits": []}) == [None] * 6
