"""E2E: X alone draws the histograms of its column along the counts' axis (Issue #460), a box selects the rows of its x range (Issue #461), and its bars are put together another way or drawn as an ECDF (Issue #476)."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.test_app_menu import in_window
from tests.e2e.test_hist_element import icon, open_menu
from tests.e2e.test_kept_ranges import settle
from tests.e2e.test_scatter import PAINTED_PIXEL, place, wait_apart, watch_errors
from tests.e2e.test_undo import UNDO
from tests.waits import nothing_happens_within

pytestmark = pytest.mark.e2e

PLOT = re.compile(r"/api/plot$")
SELECTION = re.compile(r"/api/selection$")
FULL = "document.getElementById('plot')._fullLayout"
N = 500


@pytest.fixture
def scatter_frame() -> pl.DataFrame:
    """Return rows of x and y, a color c of three levels shifted along x, and a categorical k: x alone draws the histograms of one level."""
    rng = np.random.default_rng(460)
    frame = pl.DataFrame({"x": rng.normal(0, 1, N), "y": rng.normal(0, 1, N)})
    levels = rng.choice(["a", "b", "c"], N)
    shift = pl.Series([{"a": -1.0, "b": 0.0, "c": 1.0}[v] for v in levels])
    return frame.with_columns(
        pl.Series("c", levels), (pl.col("x") + shift).alias("xc"), pl.Series("k", rng.choice(["p", "q"], N))
    )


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
    expect(page.locator("#status")).to_contain_text(f"{N:,} rows")
    assert y_range(page) == pytest.approx([0, meta["hist_max"]["ratio"] * 1.05])
    expect(icon(page)).to_have_attribute("aria-pressed", "true")
    expect(page.locator('#elements .element[data-element="points"]')).to_be_disabled()

    plots: list[str] = []
    page.on("request", lambda r: PLOT.search(r.url) and plots.append(r.url))
    menu = open_menu(page)
    expect(menu.locator(".scale-menu-heading")).to_have_text(["Plot kind", "Bars of the levels", "Number of bins", "Height"])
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
    # One level: its rows are the panel's (Issue #476).
    expect(label).to_have_text(
        f"x: [{low}, {high}{close}\nCount: {expected[top]}\nRatio: {ratio:.1f}%\nRatio (panel): {ratio:.1f}%"
    )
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
    nothing_happens_within(page, 300)
    expect(page.locator("dialog.axis-dialog")).to_be_hidden()
    wait_apart(page)
    page.mouse.click(tick["x"] + tick["width"] / 2, tick["y"] + tick["height"] / 2, button="right")
    nothing_happens_within(page, 300)
    expect(page.locator(".axis-menu")).to_have_count(0)
    # The plot's own menu opened instead; closed, it does not cover the x
    # axis's labels (it did once the activity bar moved the plot, Issue #522).
    page.keyboard.press("Escape")
    expect(page.locator(".plot-menu")).to_have_count(0)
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
    with page.expect_response(SELECTION) as answer, page.expect_response(re.compile(r"/api/table/info$")) as table:
        page.mouse.move(*start)
        page.mouse.down()
        page.mouse.move(*end, steps=5)
        page.mouse.up()
    layer = answer.value.json()
    lo, hi = layer["selection"]["x_range"]
    assert lo == pytest.approx(edges[3], abs=(edges[1] - edges[0]) / 20)
    expected = scatter_frame.filter(pl.col("x").is_between(lo, hi)).height
    assert layer["rows"] == expected > 0
    assert table.value.json()["total_rows"] == expected
    expect(page.locator("#table")).to_be_visible()
    expect(page.locator("#status")).to_contain_text(f"Selected: {expected:,} rows")
    assert page.evaluate(ALPHAS, points) == pytest.approx([OVER, DIMMED], abs=0.02)
    settle(page)
    assert selections == ["POST"]
    assert errors == []


def place_x_and_color(page: Page, x: str = "xc") -> dict:
    """Place `x` alone and then c on Color, and return the meta of the result, once drawn."""
    place_x_column = page.expect_response(PLOT)
    with place_x_column:
        place(page, x, "x")
    with page.expect_response(PLOT) as answer:
        place(page, "c", "color")
    page.wait_for_function(PAINTED_PIXEL)
    return answer.value.json()["meta"]


def wait_y_top(page: Page, top: float) -> None:
    """Wait until the first panel's y axis runs to `top`."""
    page.wait_for_function(f"(top) => Math.abs({FULL}.yaxis.range[1] - top) < 1e-6", arg=top)


def hover_at(page: Page, x: float, y: float) -> list[str]:
    """Move the cursor to the position (`x`, `y`) of the first panel and return the hover label's lines."""
    page.mouse.move(*page.evaluate(AT, [x, y]))
    label = page.locator("#hover-label")
    expect(label).to_be_visible()
    return label.inner_text().split("\n")


def edge_texts(page: Page, edges: list[float]) -> list[str]:
    """Return bin edges as the hover shows them: 6 digits."""
    return page.evaluate("(edges) => edges.map((e) => e.toPrecision(6))", edges)


@pytest.mark.parametrize("desktop", [True])
def test_the_bars_are_put_together_another_way_without_a_plot(app_page: Page) -> None:
    """Stacked, the counts' axis runs to the highest stack, in ratio then ratio of the panel; filled to 100 %, 0 to 100 named Share (%) without the height; none plots again; the filled bar's hover shows its share; undo goes back (Issue #476)."""
    page = app_page
    # The buttons of undo, redo and the favorites are the window's (Issue #521).
    in_window(page)
    errors = watch_errors(page)
    meta = place_x_and_color(page)
    hist = meta["panels"][0]["hist"]
    counts = {level: np.array(rows) for level, rows in hist["counts"]}
    assert len(counts) == 3
    bins = sum(counts.values())
    plots: list[str] = []
    page.on("request", lambda r: PLOT.search(r.url) and plots.append(r.url))

    open_menu(page).get_by_text("Stacked", exact=True).click()
    wait_y_top(page, max(sum(rows / rows.sum() * 100 for rows in counts.values())) * 1.05)
    expect(y_zone(page)).to_have_text("Ratio (%)")
    expect(icon(page)).to_have_attribute("title", re.compile(r"10 bins, Stacked, ratio\)"))
    open_menu(page).get_by_text("ratio (panel)", exact=True).click()
    wait_y_top(page, bins.max() / N * 100 * 1.05)
    expect(y_zone(page)).to_have_text("Ratio of panel (%)")

    open_menu(page).get_by_text("Proportion", exact=True).click()
    wait_y_top(page, 100)
    assert y_range(page) == [0, 100]
    expect(y_zone(page)).to_have_text("Share (%)")
    expect(icon(page)).to_have_attribute("title", re.compile(r"10 bins, Proportion\)"))
    menu = open_menu(page)
    expect(menu.locator(".scale-menu-heading")).to_have_text(["Plot kind", "Bars of the levels", "Number of bins"])
    page.keyboard.press("Escape")

    # The middle of the fullest bin, half way up: some level's share.
    top = int(np.argmax(bins))
    edges = hist["edges"]
    lines = hover_at(page, (edges[top] + edges[top + 1]) / 2, 50)
    level = meta["series"].index(lines[0].removeprefix("c: "))
    rows = counts[level]
    low, high = edge_texts(page, [edges[top], edges[top + 1]])
    assert lines == [
        f"c: {meta['series'][level]}",
        f"xc: [{low}, {high}{']' if top == len(edges) - 2 else ')'}",
        f"Count: {rows[top]}",
        f"Ratio: {rows[top] / rows.sum() * 100:.1f}%",
        f"Ratio (panel): {rows[top] / N * 100:.1f}%",
        f"Share: {rows[top] / bins[top] * 100:.1f}%",
    ]
    settle(page)
    assert plots == []

    page.get_by_role("button", name=UNDO).click()
    expect(y_zone(page)).to_have_text("Ratio of panel (%)")
    expect(icon(page)).to_have_attribute("title", re.compile(r"10 bins, Stacked, ratio \(panel\)\)"))
    assert errors == []


@pytest.mark.parametrize("desktop", [True])
def test_the_ecdf_is_counted_in_1000_bins_and_hovers_its_lines(app_page: Page) -> None:
    """ECDF plots again with the kind asked for, counted in 1000 bins, without the way of putting the bars together nor the bins; the hover of a line shows the rows up to its bin; undo plots the histograms again (Issue #476)."""
    page = app_page
    # The buttons of undo, redo and the favorites are the window's (Issue #521).
    in_window(page)
    errors = watch_errors(page)
    place_x_and_color(page)
    bodies: list[dict] = []
    page.on("request", lambda r: PLOT.search(r.url) and bodies.append(r.post_data_json))
    menu = open_menu(page)
    with page.expect_response(PLOT) as answer:
        menu.get_by_text("ECDF", exact=True).click()
    settle(page)
    assert [body["hist"] for body in bodies] == [{"axis": "x", "bins": 10, "kind": "ecdf"}]
    meta = answer.value.json()["meta"]
    assert meta["hist_kind"] == "ecdf"
    hist = meta["panels"][0]["hist"]
    assert len(hist["edges"]) == 1001
    expect(y_zone(page)).to_have_text("Cumulative ratio (%)")
    wait_y_top(page, 105)
    expect(icon(page)).to_have_attribute("title", re.compile(r"ECDF, ratio\)"))
    menu = open_menu(page)
    expect(menu.locator(".scale-menu-heading")).to_have_text(["Plot kind", "Height"])
    page.keyboard.press("Escape")

    # On level a's line over bin 500, where it runs at the rows up to bin
    # 499: a lies left of b and c, whose lines run far below.
    level = meta["series"].index("a")
    rows = np.cumsum(dict(hist["counts"])[level])
    edges = hist["edges"]
    lines = hover_at(page, (edges[500] + edges[501]) / 2, rows[499] / rows[-1] * 100)
    # A bin is under a CSS pixel wide: the cursor lands on a pixel, in bin
    # 500 or one beside it, which the label names by its right edge.
    texts = edge_texts(page, edges)
    at = texts.index(lines[1].removeprefix("xc: ≤ ")) - 1
    assert abs(at - 500) <= 1
    assert lines == [
        "c: a",
        f"xc: ≤ {texts[at + 1]}",
        f"Cumulative count: {rows[at]}",
        f"Cumulative ratio: {rows[at] / rows[-1] * 100:.1f}%",
        f"Cumulative ratio of panel: {rows[at] / N * 100:.1f}%",
    ]

    with page.expect_response(PLOT) as answer:
        page.get_by_role("button", name=UNDO).click()
    settle(page)
    assert answer.value.json()["meta"]["hist_kind"] == "hist"
    assert bodies[-1]["hist"] == {"axis": "x", "bins": 10, "kind": "hist"}
    expect(y_zone(page)).to_have_text("Ratio (%)")
    assert errors == []


def test_a_categorical_x_cannot_draw_the_ecdf(app_page: Page) -> None:
    """With a categorical x alone the ECDF is shown disabled (Issue #476)."""
    page = app_page
    with page.expect_response(PLOT):
        place(page, "k", "x")
    menu = open_menu(page)
    expect(menu.get_by_text("ECDF", exact=True)).to_be_disabled()
    expect(menu.get_by_text("Histogram", exact=True)).to_be_enabled()
    page.keyboard.press("Escape")
