"""E2E: the points of the image layers lie where plotly's axes put their values (Issue #588).

The server bins the values over the ranges it returns, and the page draws the
images from those ranges through plotly's axes (`drawTiles` in layers.js).
Each test draws a few points far apart and finds each one's marker on the
series canvas: its center lies within 1 CSS px of the position plotly's
axis gives the point's values. A point lies at the center of its bin
(1 bin = 1 CSS px in a result aggregated for the shown ranges), at most half
a bin away; the rest is rounding.
"""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Page

from tests.e2e.test_axis_direction import _reverse
from tests.e2e.test_axis_menu import FULL, _right_click_tick
from tests.e2e.test_kept_ranges import settle, zoom
from tests.e2e.test_scatter import FRAMES, place, watch_errors

pytestmark = pytest.mark.e2e

# The points, far enough apart on linear and log x that no marker reaches
# another: the corners of the data's range, 31.6 (the middle of log x) and
# 500 (the middle of linear x). Panel ``p`` of the facet holds A, D and E,
# ``q`` the others.
POINTS = {
    "A": (1.0, 0.0, "p"),
    "B": (1000.0, 0.0, "q"),
    "C": (1.0, 100.0, "q"),
    "D": (1000.0, 100.0, "p"),
    "E": (10**1.5, 50.0, "p"),
    "F": (500.0, 50.0, "q"),
}
# The tolerance, in CSS px.
TOLERANCE = 1.0

# The markers of `points` ([{name, x, y, xaxis, yaxis}], the axes as keys of
# plotly's layout) on the series canvas, in client coordinates: for each, the
# position plotly's axes give its values (`expected`) and the center of the
# painted pixels, weighted by alpha, in a square of `R` CSS px around it
# (`center`, null for none), with whether any painted pixel lies within 2 CSS
# px of the square's edge (`cut`: a marker cut off, or another one).
MARKERS = """(points) => {
  const R = 8;
  const full = document.getElementById("plot")._fullLayout;
  const svg = document.querySelector("#plot .main-svg").getBoundingClientRect();
  const canvas = document.querySelector("canvas.image-layers");
  const rect = canvas.getBoundingClientRect();
  const scale = canvas.width / rect.width;
  const { data } = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height);
  return points.map(({ name, x, y, xaxis, yaxis }) => {
    const xa = full[xaxis];
    const ya = full[yaxis];
    const ex = svg.left + xa._offset + xa.l2p(xa.d2l(x));
    const ey = svg.top + ya._offset + ya.l2p(ya.d2l(y));
    const i0 = Math.floor((ex - R - rect.left) * scale);
    const i1 = Math.ceil((ex + R - rect.left) * scale);
    const j0 = Math.floor((ey - R - rect.top) * scale);
    const j1 = Math.ceil((ey + R - rect.top) * scale);
    const edge = 2 * scale;
    let sum = 0, sx = 0, sy = 0, cut = false;
    for (let j = Math.max(j0, 0); j < Math.min(j1, canvas.height); j++) {
      for (let i = Math.max(i0, 0); i < Math.min(i1, canvas.width); i++) {
        const a = data[(j * canvas.width + i) * 4 + 3];
        if (a === 0) continue;
        sum += a;
        sx += a * (i + 0.5);
        sy += a * (j + 0.5);
        if (i < i0 + edge || i >= i1 - edge || j < j0 + edge || j >= j1 - edge) cut = true;
      }
    }
    const center = sum === 0
      ? null
      : { x: rect.left + sx / sum / scale, y: rect.top + sy / sum / scale };
    return { name, expected: { x: ex, y: ey }, center, cut };
  });
}"""

# The plotly axes of each facet level: the x axis under the level's label
# (``f = <level>``) and the y axis it anchors to.
FACET_AXES = """() => {
  const full = document.getElementById("plot")._fullLayout;
  const out = {};
  for (const note of full.annotations) {
    const level = /^f = (\\w+)$/.exec(note.text)?.[1];
    if (!level) continue;
    const key = Object.keys(full).find((k) => {
      if (!/^xaxis\\d*$/.test(k)) return false;
      const [lo, hi] = full[k].domain;
      return lo <= note.x && note.x <= hi;
    });
    out[level] = { xaxis: key, yaxis: full[key].anchor.replace(/^y/, "yaxis") };
  }
  return out;
}"""


@pytest.fixture(params=[1, 1.5], ids=["dpr1", "dpr1.5"])
def browser_context_args(
    browser_context_args: dict, request: pytest.FixtureRequest
) -> dict:
    """Draw at a device pixel ratio of 1 and of 1.5."""
    return {**browser_context_args, "device_scale_factor": request.param}


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Write `POINTS` (overrides the shared data)."""
    path = tmp_path / "points.parquet"
    pl.DataFrame(
        {
            "x": [x for x, _, _ in POINTS.values()],
            "y": [y for _, y, _ in POINTS.values()],
            "f": [f for _, _, f in POINTS.values()],
        }
    ).write_parquet(path)
    return path


def assert_on_axes(
    page: Page, names: list[str], axes: dict[str, dict] | None = None
) -> None:
    """Check that the marker of each point of `names` lies within `TOLERANCE` of where its panel's axes put it.

    `axes` maps a facet level to its axes (`FACET_AXES`); without it, every
    point is on ``xaxis`` and ``yaxis``.
    """
    page.evaluate(FRAMES)
    points = []
    for name in names:
        x, y, level = POINTS[name]
        keys = axes[level] if axes else {"xaxis": "xaxis", "yaxis": "yaxis"}
        points.append({"name": name, "x": x, "y": y, **keys})
    for marker in page.evaluate(MARKERS, points):
        assert marker["center"] is not None, marker
        assert not marker["cut"], marker
        assert marker["center"]["x"] == pytest.approx(
            marker["expected"]["x"], abs=TOLERANCE
        ), marker
        assert marker["center"]["y"] == pytest.approx(
            marker["expected"]["y"], abs=TOLERANCE
        ), marker


def settle_view(page: Page) -> None:
    """Wait until the result of the view is drawn, not the overview's image stretched."""
    page.wait_for_function(
        "() => !document.querySelector('#plot').classList.contains('pending')"
    )
    settle(page)


def test_points_lie_on_linear_axes_reversed_and_zoomed(app_page: Page) -> None:
    """On the overview, on reversed X and Y, and after a zoom aggregated again, every point lies on plotly's axes."""
    page = app_page
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    assert_on_axes(page, list(POINTS))

    _reverse(page, "x", "X axis: x")
    page.wait_for_function(f"() => {FULL}.xaxis.range[0] > {FULL}.xaxis.range[1]")
    _reverse(page, "y", "Y axis: y")
    page.wait_for_function(f"() => {FULL}.yaxis.range[0] > {FULL}.yaxis.range[1]")
    assert_on_axes(page, list(POINTS))

    # A zoom of x by about 1.6 (descending, as the axes are reversed) to F, B and D.
    zoom(page, {"xaxis.range": [1060, 400], "yaxis.range": [110, -10]})
    settle_view(page)
    assert_on_axes(page, ["B", "D", "F"])
    assert errors == []


def test_points_lie_on_a_log_axis(app_page: Page) -> None:
    """On log X (the server splits the exponents evenly), every point lies on plotly's axes, on the overview and after a zoom."""
    page = app_page
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    _right_click_tick(page, "x")
    page.locator(".axis-menu").get_by_role("button", name="Log scale").click()
    page.wait_for_function(f"() => {FULL}.xaxis.type === 'log'")
    settle(page)
    assert_on_axes(page, list(POINTS))

    # Exponents 1.2 to 3.1 (of about -0.06 to 3.06): E, F, B and D.
    zoom(page, {"xaxis.range": [1.2, 3.1]})
    settle_view(page)
    assert_on_axes(page, ["B", "D", "E", "F"])
    assert errors == []


def test_points_lie_on_the_axes_of_their_facet_panel(app_page: Page) -> None:
    """With a facet of two panels, the points of each lie on that panel's axes."""
    page = app_page
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "f", "col")
    page.wait_for_function(f"() => {FULL}.xaxis2 !== undefined")
    axes = page.evaluate(FACET_AXES)
    assert set(axes) == {"p", "q"}
    assert axes["p"]["xaxis"] != axes["q"]["xaxis"]
    assert_on_axes(page, list(POINTS), axes)
    assert errors == []
