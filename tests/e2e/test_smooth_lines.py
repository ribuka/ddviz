"""E2E: smoothing lines carry a white edge and lie over every marker (Issue #88); a straight line's menu, request, band and hover (Issue #462)."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Page, Route, expect

from tests.e2e.test_kept_ranges import settle
from tests.e2e.test_scatter import PAINTED_PIXEL, SETTLED, place, watch_errors
from tests.waits import nothing_happens_within

pytestmark = pytest.mark.e2e


@pytest.fixture
def browser_context_args(browser_context_args: dict) -> dict:
    """Draw at a device pixel ratio of 2, so that a 1 CSS px edge holds whole pixels."""
    return {**browser_context_args, "device_scale_factor": 2}


@pytest.fixture
def rows() -> pl.DataFrame:
    """Return dense rows of one color level around a flat trend: the points fill the line's surroundings in its own color."""
    rng = np.random.default_rng(0)
    n = 20000
    return pl.DataFrame(
        {"x": rng.uniform(0, 1, n), "y": rng.normal(0, 0.3, n), "c": ["a"] * n}
    )


@pytest.fixture
def scatter_path(tmp_path: Path, rows: pl.DataFrame) -> Path:
    """Write `rows`."""
    path = tmp_path / "rows.parquet"
    rows.write_parquet(path)
    return path


def linear_rows() -> pl.DataFrame:
    """Return 2,000 rows along y = 2x + 1 with a little noise, of two colors, and a datetime t a day apart per unit of x."""
    rng = np.random.default_rng(462)
    n = 2000
    x = rng.uniform(0, 10, n)
    # 2026-01-01 and on, a day per unit of x.
    days = pl.Series((1_767_225_600_000 + x * 86_400_000).astype(np.int64))
    return pl.DataFrame(
        {
            "x": x,
            "y": 2 * x + 1 + rng.normal(0, 0.1, n),
            "c": rng.choice(["a", "b"], n),
            "t": pl.from_epoch(days, time_unit="ms"),
        }
    )


# Returns the runs of the image layers' pixels down the middle column of the
# first panel: [kind, length, [r, g, b, a] of the run's middle pixel], where
# kind is "none" (transparent), "white" (opaque white) or "color".
COLUMN = """() => {
  const full = document.getElementById("plot")._fullLayout;
  const canvas = document.querySelector("canvas.image-layers");
  const dpr = canvas.width / full.width;
  const x = Math.round((full.xaxis._offset + full.xaxis._length / 2) * dpr);
  const top = Math.ceil(full.yaxis._offset * dpr);
  const height = Math.floor(full.yaxis._length * dpr);
  const { data } = canvas.getContext("2d").getImageData(x, top, 1, height);
  const kind = (i) => {
    const [r, g, b, a] = data.slice(i * 4, i * 4 + 4);
    if (a === 0) return "none";
    return a === 255 && r >= 240 && g >= 240 && b >= 240 ? "white" : "color";
  };
  const runs = [];
  for (let i = 0; i < height; i++) {
    const k = kind(i);
    if (runs.length && runs[runs.length - 1][0] === k) runs[runs.length - 1][1]++;
    else runs.push([k, 1, i]);
  }
  return runs.map(([k, n, start]) => {
    const m = start + Math.floor(n / 2);
    return [k, n, Array.from(data.slice(m * 4, m * 4 + 4))];
  });
}"""


def wait_line(page: Page, rgb: tuple[int, int, int]) -> None:
    """Wait until the middle column shows a line of color `rgb` between white edges."""
    page.wait_for_function(
        f"""() => {{
          const runs = ({COLUMN})();
          return runs.some((run, i) => i > 0 && i < runs.length - 1
            && run[0] === "color" && run[1] >= 3 && run[1] <= 6
            && runs[i - 1][0] === "white" && runs[i + 1][0] === "white"
            && run[2][3] === 255 && Math.abs(run[2][0] - {rgb[0]}) <= 2
            && Math.abs(run[2][1] - {rgb[1]}) <= 2 && Math.abs(run[2][2] - {rgb[2]}) <= 2);
        }}"""
    )


def test_the_line_shows_its_white_edge_over_dense_points_and_a_selection(
    app_page: Page,
) -> None:
    """Over dense points of its own color the line keeps a white edge, before and after a box selection's layer comes, and follows a picked color."""
    page = app_page
    expect(page.locator("#columns .column").filter(has_text="y")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "c", "color")
    page.wait_for_function(PAINTED_PIXEL)
    # Without the line no pixel is white: the points are blue, the rest clear.
    assert all(kind != "white" for kind, _, _ in page.evaluate(COLUMN))
    page.locator('#elements .element[data-element="smooth"]').click()
    page.wait_for_function(SETTLED)
    wait_line(page, (31, 119, 180))

    # The selected rows are drawn again at full opacity: first in the box,
    # until the server answers, then from the selection's layer.
    held: list[Route] = []
    page.route("**/api/selection", lambda route: held.append(route))
    page.evaluate(
        "() => { window.decoded = 0; const make = window.createImageBitmap;"
        " window.createImageBitmap = (...a) => make(...a).then((b) => { window.decoded++; return b; }); }"
    )
    full = page.evaluate(
        """() => {
          const gd = document.getElementById("plot");
          const { xaxis, yaxis } = gd._fullLayout;
          const rect = gd.getBoundingClientRect();
          return { x: rect.left + xaxis._offset + xaxis._length / 2,
                   y: rect.top + yaxis._offset + yaxis._length / 2 };
        }"""
    )
    page.evaluate("Plotly.relayout('plot', {dragmode: 'select'})")
    page.mouse.move(full["x"] - 60, full["y"] - 80)
    page.mouse.down()
    with page.expect_request("**/api/selection"):
        page.mouse.move(full["x"] + 60, full["y"] + 80, steps=5)
        page.mouse.up()
    wait_line(page, (31, 119, 180))
    assert len(held) == 1
    assert page.evaluate("window.decoded") == 0
    held[0].continue_()
    page.unroute("**/api/selection")
    page.wait_for_function("() => window.decoded > 0")
    wait_line(page, (31, 119, 180))

    # A picked color moves the line to it, still between white edges.
    marker = page.locator("#legend .legend-marker").first
    marker.click(button="right")
    page.locator(".shape-menu").get_by_text("Color", exact=True).hover()
    page.locator('.color-panel .color-cell[title="#000000"]').click()
    wait_line(page, (0, 0, 0))

    # A zoom and a smaller window keep the edge (the overview's line is reused).
    page.evaluate("Plotly.relayout('plot', {'xaxis.range': [0.3, 0.7]})")
    page.wait_for_function(SETTLED)
    wait_line(page, (0, 0, 0))
    size = page.viewport_size
    page.set_viewport_size(
        {"width": size["width"] - 200, "height": size["height"] - 100}
    )
    wait_line(page, (0, 0, 0))


PLOT = re.compile(r"/api/plot$")


def smooth_icon(page: Page):  # noqa: ANN201 - a playwright Locator
    """Return the icon of the smoothing lines."""
    return page.locator('#elements .element[data-element="smooth"]')


def open_smooth_menu(page: Page):  # noqa: ANN201 - a playwright Locator
    """Open the smoothing lines' menu and return it."""
    smooth_icon(page).click(button="right")
    menu = page.locator(".scale-menu")
    expect(menu).to_be_visible()
    return menu


# The opaque or translucent pixels of the image layers' canvas in the first
# panel.
PANEL_PAINTED = """() => {
  const full = document.getElementById("plot")._fullLayout;
  const canvas = document.querySelector("canvas.image-layers");
  const dpr = canvas.width / full.width;
  const left = Math.ceil(full.xaxis._offset * dpr);
  const top = Math.ceil(full.yaxis._offset * dpr);
  const width = Math.floor(full.xaxis._length * dpr);
  const height = Math.floor(full.yaxis._length * dpr);
  const { data } = canvas.getContext("2d").getImageData(left, top, width, height);
  let painted = 0;
  for (let i = 3; i < data.length; i += 4) if (data[i] > 0) painted++;
  return painted;
}"""


def hover_line(page: Page, line: list) -> str:
    """Move the cursor 5 CSS px above the middle point of `line` (``[series, xs, ys]`` of the first panel) and return the hover label's text."""
    _, xs, ys = line
    at = page.evaluate(
        """([x, y]) => {
          const gd = document.getElementById("plot");
          const { xaxis, yaxis } = gd._fullLayout;
          const rect = gd.getBoundingClientRect();
          return { x: rect.left + xaxis._offset + xaxis.l2p(x),
                   y: rect.top + yaxis._offset + yaxis.l2p(y) - 5 };
        }""",
        [xs[64], ys[64]],
    )
    page.mouse.move(at["x"], at["y"])
    label = page.locator("#hover-label")
    expect(label).to_be_visible()
    expect(label).to_contain_text("Slope")
    return label.inner_text()


@pytest.mark.parametrize("rows", [linear_rows()])
def test_a_straight_line_its_menu_band_and_hover(app_page: Page) -> None:
    """Least squares plots with the coefficient in the request; its menu shows the coefficient and the band, which draws again without a plot; the hover near the line shows its numbers; another method hides the sections."""
    page = app_page
    errors = watch_errors(page)
    expect(page.locator("#columns .column").filter(has_text="t")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "c", "color")
    page.wait_for_function(PAINTED_PIXEL)
    plots: list[dict] = []
    page.on("request", lambda r: PLOT.search(r.url) and plots.append(r.post_data_json))
    with page.expect_response(PLOT):
        smooth_icon(page).click()
    settle(page)
    assert plots[-1]["smooth"] == {"method": "gcv"}

    menu = open_smooth_menu(page)
    with page.expect_response(PLOT) as answer:
        menu.get_by_text("Line (least squares)", exact=True).click()
    settle(page)
    assert plots[-1]["smooth"] == {"method": "ols", "coef": "pearson"}
    panel = answer.value.json()["meta"]["panels"][0]
    assert sorted(s for s, _ in panel["smooth_fits"]) == [0, 1]
    expect(smooth_icon(page)).to_have_attribute("title", re.compile(r"Line \(least squares\), Pearson r"))

    menu = open_smooth_menu(page)
    expect(menu.locator(".scale-menu-heading")).to_contain_text(["Correlation coefficient", "Band"])
    expect(menu.locator(".scale-menu-item.checked")).to_have_text(["Line (least squares)", "Pearson r", "None"])

    # The band draws again without a plot.
    before = page.evaluate(PANEL_PAINTED)
    menu.get_by_text("Prediction band 95%", exact=True).click()
    expect(smooth_icon(page)).to_have_attribute("title", re.compile(r"Line \(least squares\), Pearson r, Prediction band 95%"))
    page.wait_for_function(f"(before) => ({PANEL_PAINTED})() > before", arg=before)
    nothing_happens_within(page, 300)
    assert len(plots) == 2

    # Near the line, its numbers.
    text = hover_line(page, panel["smooths"][0])
    lines = text.split("\n")
    assert lines[1] == "Line (least squares)"
    slope = float(re.fullmatch(r"Slope: (\S+)", lines[2]).group(1))
    assert slope == pytest.approx(2, abs=0.01)
    assert lines[3].startswith("Intercept: ")
    assert re.fullmatch(r"r: 0\.99\d+", lines[4])
    assert re.fullmatch(r"R²: 0\.99\d+", lines[5])
    assert lines[6] == "p: < 1e-16"
    assert re.fullmatch(r"n: \d{1},?\d{3}", lines[7])

    # Another method hides the sections of a straight line.
    with page.expect_response(PLOT):
        open_smooth_menu(page).get_by_text("GCV smoothing spline", exact=True).click()
    settle(page)
    assert plots[-1]["smooth"] == {"method": "gcv"}
    menu = open_smooth_menu(page)
    expect(menu.locator(".scale-menu-heading")).not_to_contain_text(["Correlation coefficient"])
    expect(menu.locator(".scale-menu-heading")).not_to_contain_text(["Band"])
    page.keyboard.press("Escape")
    assert errors == []


@pytest.mark.parametrize("rows", [linear_rows()])
def test_a_straight_line_of_a_datetime_x_has_a_slope_per_day(app_page: Page) -> None:
    """A datetime x's line has its slope per day and no intercept in the hover."""
    page = app_page
    expect(page.locator("#columns .column").filter(has_text="t")).to_be_visible()
    place(page, "t", "x")
    place(page, "y", "y")
    page.wait_for_function(PAINTED_PIXEL)
    with page.expect_response(PLOT):
        smooth_icon(page).click()
    settle(page)
    with page.expect_response(PLOT) as answer:
        open_smooth_menu(page).get_by_text("Line (least squares)", exact=True).click()
    settle(page)
    panel = answer.value.json()["meta"]["panels"][0]
    lines = hover_line(page, panel["smooths"][0]).split("\n")
    assert lines[0] == "Line (least squares)"
    slope = re.fullmatch(r"Slope: (\S+) / day", lines[1])
    assert float(slope.group(1)) == pytest.approx(2, abs=0.01)
    assert not any(line.startswith("Intercept") for line in lines)
