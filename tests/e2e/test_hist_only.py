"""E2E: X alone draws the histograms of its column along the counts' axis (Issue #460), and a box selects the rows of its x range (Issue #461)."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.test_hist_element import icon, open_menu
from tests.e2e.test_kept_ranges import settle
from tests.e2e.test_scatter import PAINTED_PIXEL, place, wait_apart, watch_errors

pytestmark = pytest.mark.e2e

PLOT = re.compile(r"/api/plot$")
SELECTION = re.compile(r"/api/selection$")
FULL = "document.getElementById('plot')._fullLayout"
N = 500


@pytest.fixture
def scatter_frame() -> pl.DataFrame:
    """Return rows of x and y without a color: the histograms have one level."""
    rng = np.random.default_rng(460)
    return pl.DataFrame({"x": rng.normal(0, 1, N), "y": rng.normal(0, 1, N)})


@pytest.fixture
def scatter_path(tmp_path: Path, scatter_frame: pl.DataFrame) -> Path:
    """Write the rows of `scatter_frame`."""
    path = tmp_path / "hist_only.parquet"
    scatter_frame.write_parquet(path)
    return path


def y_zone(page: Page):  # noqa: ANN201 - a playwright Locator
    """Return the Y zone."""
    return page.locator('.zone[data-role="y"]')


def y_range(page: Page) -> list[float]:
    """Return the range of the first panel's y axis on screen."""
    return page.evaluate(f"() => {FULL}.yaxis.range")


def place_x(page: Page) -> dict:
    """Place x alone and return the meta of its result, once drawn."""
    with page.expect_response(PLOT) as answer:
        place(page, "x", "x")
    page.wait_for_function(PAINTED_PIXEL)
    return answer.value.json()["meta"]


def painted_color(page: Page) -> list[int]:
    """Return the color of a painted pixel of the image layers, as [r, g, b]: a bar is drawn at an opacity of 0.3, whose 8 bits round its color by a few levels."""
    return page.evaluate(
        """() => {
          const canvas = document.querySelector("canvas.image-layers");
          const { data } = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height);
          for (let i = 3; i < data.length; i += 4) if (data[i] > 0) return Array.from(data.slice(i - 3, i));
          return null;
        }"""
    )


def test_x_alone_draws_the_bars_and_switches_their_height_without_a_plot(app_page: Page) -> None:
    """X alone draws the bars along the counts' axis named in the Y zone; count moves the axis without a plot; a Y column draws the scatter plot again."""
    page = app_page
    errors = watch_errors(page)
    meta = place_x(page)
    assert meta["hist_only"] is True
    assert meta["rows"] == N
    color = meta["colors"][0]
    assert painted_color(page) == [pytest.approx(int(color[i : i + 2], 16), abs=6) for i in (1, 3, 5)]
    expect(y_zone(page)).to_have_text("Ratio (%)")
    expect(page.locator("#status")).to_contain_text(f"{N:,} 行")
    assert y_range(page) == pytest.approx([0, meta["hist_max"]["ratio"] * 1.05])
    expect(icon(page)).to_have_attribute("aria-pressed", "true")
    expect(page.locator('#elements .element[data-element="points"]')).to_be_disabled()

    plots: list[str] = []
    page.on("request", lambda r: PLOT.search(r.url) and plots.append(r.url))
    menu = open_menu(page)
    expect(menu.locator(".scale-menu-heading")).to_have_text(["ビンの数", "高さ"])
    menu.get_by_text("count", exact=True).click()
    page.wait_for_function(
        f"(top) => Math.abs({FULL}.yaxis.range[1] - top) < 1e-6", arg=meta["hist_max"]["count"] * 1.05
    )
    expect(y_zone(page)).to_have_text("Count")
    settle(page)
    assert plots == []
    assert y_range(page) == pytest.approx([0, meta["hist_max"]["count"] * 1.05])

    # A Y column draws the points chosen before, without the bars.
    with page.expect_response(PLOT) as answer:
        place(page, "y", "y")
    scatter = answer.value.json()["meta"]
    assert scatter["hist_only"] is False
    assert all(panel.get("hist") is None for panel in scatter["panels"])
    expect(icon(page)).to_have_attribute("aria-pressed", "false")
    expect(y_zone(page).locator(".chip-name")).to_have_text("y")
    assert errors == []


def test_the_hover_of_a_bar_shows_its_bin_its_rows_and_their_ratio(
    app_page: Page, scatter_frame: pl.DataFrame
) -> None:
    """Over the middle of the highest bar the label shows its bin, numpy's count and its percentage; above the bars, none."""
    page = app_page
    meta = place_x(page)
    hist = meta["panels"][0]["hist"]
    edges = hist["edges"]
    ((_, counts),) = hist["counts"]
    expected, _ = np.histogram(scatter_frame["x"].to_numpy(), bins=len(edges) - 1, range=(edges[0], edges[-1]))
    assert counts == expected.tolist()
    top = int(np.argmax(expected))
    ratio = expected[top] / N * 100
    # The cursor at the middle of the bar, and above every bar of its bin.
    at = """([x, y]) => {
      const full = document.getElementById("plot")._fullLayout;
      const rect = document.getElementById("plot").getBoundingClientRect();
      return [rect.left + full.xaxis._offset + full.xaxis.l2p(x), rect.top + full.yaxis._offset + full.yaxis.l2p(y)];
    }"""
    middle = (edges[top] + edges[top + 1]) / 2
    x, y = page.evaluate(at, [middle, ratio / 2])
    page.mouse.move(x, y)
    label = page.locator("#hover-label")
    expect(label).to_be_visible()
    low, high = page.evaluate("(edges) => edges.map((e) => e.toPrecision(6))", [edges[top], edges[top + 1]])
    close = "]" if top == len(edges) - 2 else ")"
    expect(label).to_have_text(f"x: [{low}, {high}{close}\nCount: {expected[top]}\nRatio: {ratio:.1f}%")
    x, y = page.evaluate(at, [middle, ratio * 1.03])
    page.mouse.move(x, y)
    expect(label).to_be_hidden()


def test_the_counts_axis_opens_nothing(app_page: Page) -> None:
    """A double click or a right click on the counts' axis opens no dialog nor menu."""
    page = app_page
    errors = watch_errors(page)
    place_x(page)

    tick = page.locator("#plot .ytick text").nth(1).bounding_box()
    page.mouse.dblclick(tick["x"] + tick["width"] / 2, tick["y"] + tick["height"] / 2)
    page.wait_for_timeout(300)
    expect(page.locator("dialog.axis-dialog")).to_be_hidden()
    wait_apart(page)
    page.mouse.click(tick["x"] + tick["width"] / 2, tick["y"] + tick["height"] / 2, button="right")
    page.wait_for_timeout(300)
    expect(page.locator(".axis-menu")).to_have_count(0)
    # The x axis still has its menu.
    tick = page.locator("#plot .xtick text").nth(1).bounding_box()
    page.mouse.click(tick["x"] + tick["width"] / 2, tick["y"] + tick["height"] / 2, button="right")
    expect(page.locator(".axis-menu")).to_be_visible()
    page.keyboard.press("Escape")
    assert errors == []


# The page position of a position (`x`, `y`) of the first panel.
AT = """([x, y]) => {
  const full = document.getElementById("plot")._fullLayout;
  const rect = document.getElementById("plot").getBoundingClientRect();
  return [rect.left + full.xaxis._offset + full.xaxis.l2p(x), rect.top + full.yaxis._offset + full.yaxis.l2p(y)];
}"""
# The opacity of the image layers' pixel at each position [x, y] of the
# first panel.
ALPHAS = """(points) => {
  const full = document.getElementById("plot")._fullLayout;
  const canvas = document.querySelector("canvas.image-layers");
  const dpr = canvas.width / full.width;
  const { data } = canvas.getContext("2d").getImageData(0, 0, canvas.width, canvas.height);
  return points.map(([x, y]) => {
    const px = Math.floor((full.xaxis._offset + full.xaxis.l2p(x)) * dpr);
    const py = Math.floor((full.yaxis._offset + full.yaxis.l2p(y)) * dpr);
    return data[(py * canvas.width + px) * 4 + 3] / 255;
  });
}"""
DIMMED = 0.3 * 0.25
# The selected bars (0.6) over the dimmed ones.
OVER = 1 - (1 - DIMMED) * (1 - 0.6)


def test_a_box_selects_the_rows_of_its_x_range(app_page: Page, scatter_frame: pl.DataFrame) -> None:
    """A Box Select drag over bins 3 to 6 asks for the selection once; the table lists its rows, those whose x is in the box's x range; the bars outside the box fade and those inside it darken."""
    page = app_page
    errors = watch_errors(page)
    meta = place_x(page)
    edges = meta["panels"][0]["hist"]["edges"]
    ((_, counts),) = meta["panels"][0]["hist"]["counts"]
    top = meta["hist_max"]["ratio"]
    # Low in a bin inside the box and in the fullest bin outside it.
    inside = 4 if counts[4] <= counts[5] else 5
    outside = max([0, 1, 2, 7, 8, 9], key=lambda b: counts[b])
    low = min(counts[inside], counts[outside]) / N * 100 / 2
    middle = [(edges[b] + edges[b + 1]) / 2 for b in (inside, outside)]
    points = [[middle[0], low], [middle[1], low]]
    assert page.evaluate(ALPHAS, points) == pytest.approx([0.3, 0.3], abs=0.02)

    page.evaluate("Plotly.relayout('plot', {dragmode: 'select'})")
    selections: list[str] = []
    page.on("request", lambda r: SELECTION.search(r.url) and selections.append(r.method))
    start = page.evaluate(AT, [edges[3], top])
    end = page.evaluate(AT, [edges[7], top * 0.6])
    with page.expect_response(SELECTION) as answer, page.expect_response(re.compile(r"/api/table")) as table:
        page.mouse.move(*start)
        page.mouse.down()
        page.mouse.move(*end, steps=5)
        page.mouse.up()
    layer = answer.value.json()
    lo, hi = layer["selection"]["x_range"]
    assert lo == pytest.approx(edges[3], abs=(edges[1] - edges[0]) / 20)
    expected = scatter_frame.filter(pl.col("x").is_between(lo, hi)).height
    assert layer["rows"] == expected > 0
    assert table.value.json()["rows"] == expected
    expect(page.locator("#table")).to_be_visible()
    expect(page.locator("#status")).to_contain_text(f"選んだ行：{expected:,} 行")
    assert page.evaluate(ALPHAS, points) == pytest.approx([OVER, DIMMED], abs=0.02)
    settle(page)
    assert selections == ["POST"]
    assert errors == []
