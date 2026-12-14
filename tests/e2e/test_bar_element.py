"""E2E: the bar charts, their menu, their hover, a log y axis and the one band (Issue #652), stacked and stacked to 100 % (Issue #653), a box and a click selecting bars alone (Issue #654), the error bars (Issue #657), the value labels (Issue #658)."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.test_app_menu import in_window
from tests.e2e.test_color_levels import tick
from tests.e2e.test_filter_cards import add_cards
from tests.e2e.test_kept_ranges import settle
from tests.e2e.test_scatter import PAINTED_PIXEL, place, watch_errors
from tests.e2e.test_selection_table import selected_rows

pytestmark = pytest.mark.e2e

PLOT = re.compile(r"/api/plot$")
SELECTION = re.compile(r"/api/selection$")
UNDO = "Undo (Ctrl+Z)"
FULL = "document.getElementById('plot')._fullLayout"

# The CSS y, in the plot, of the topmost pixel painted on the image layers'
# canvas in the first panel's column of pixels at x position `x`, or null.
TOP = """(x) => {
  const full = document.getElementById("plot")._fullLayout;
  const canvas = document.querySelector("canvas.image-layers");
  const dpr = canvas.width / full.width;
  const px = Math.round((full.xaxis._offset + full.xaxis.l2p(x)) * dpr);
  const top = Math.ceil(full.yaxis._offset * dpr);
  const height = Math.floor(full.yaxis._length * dpr);
  const { data } = canvas.getContext("2d").getImageData(px, top, 1, height);
  for (let i = 0; i < height; i++) if (data[i * 4 + 3] > 0) return (top + i) / dpr;
  return null;
}"""

# The runs of colors, top to bottom, of the pixels painted on the image
# layers' canvas in the first panel's column of pixels at x position `x`:
# each run as its color, quantized to 16 steps a channel, of 2 pixels or
# more (an edge's blended pixel is no run).
RUNS = """(x) => {
  const full = document.getElementById("plot")._fullLayout;
  const canvas = document.querySelector("canvas.image-layers");
  const dpr = canvas.width / full.width;
  const px = Math.round((full.xaxis._offset + full.xaxis.l2p(x)) * dpr);
  const top = Math.ceil(full.yaxis._offset * dpr);
  const height = Math.floor(full.yaxis._length * dpr);
  const { data } = canvas.getContext("2d").getImageData(px, top, 1, height);
  const runs = [];
  for (let i = 0; i < height; i++) {
    if (data[i * 4 + 3] === 0) continue;
    const key = [0, 1, 2].map((c) => data[i * 4 + c] >> 4).join(",");
    const last = runs[runs.length - 1];
    if (last && last.key === key) last.n += 1;
    else runs.push({ key, n: 1 });
  }
  const kept = runs.filter((run) => run.n >= 2).map((run) => run.key);
  return kept.filter((key, i) => key !== kept[i - 1]);
}"""

# The CSS pixel, in the page, of a position (x, y) on the first panel's axes.
AT = """([x, y]) => {
  const full = document.getElementById("plot")._fullLayout;
  const rect = document.getElementById("plot").getBoundingClientRect();
  return [rect.left + full.xaxis._offset + full.xaxis.l2p(x), rect.top + full.yaxis._offset + full.yaxis.l2p(y)];
}"""


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Write 300 rows of 3 levels of g: a has 200 rows about 10, b 50 about 20, c 50 about 30, so the means and the sums order the levels apart."""
    rng = np.random.default_rng(652)
    sizes = {"a": (200, 10.0), "b": (50, 20.0), "c": (50, 30.0)}
    g = [level for level, (n, _) in sizes.items() for _ in range(n)]
    y = np.concatenate([rng.normal(mean, 1.0, n) for n, mean in sizes.values()])
    frame = pl.DataFrame({"g": g, "y": y, "c": rng.choice(["u", "v"], len(g))})
    path = tmp_path / "bars.parquet"
    frame.write_parquet(path)
    return path


def icon(page: Page, name: str = "bar"):  # noqa: ANN201 - a playwright Locator
    """Return the icon of an element."""
    return page.locator(f'#elements .element[data-element="{name}"]')


def set_log_y(page: Page) -> None:
    """Toggle the log scale of y in the menu of its tick labels."""
    ticks = page.locator("#plot .ytick text")
    box = ticks.nth(ticks.count() // 2).bounding_box()
    page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2, button="right")
    with page.expect_response(PLOT):
        page.locator(".axis-menu").get_by_role("button", name="Log scale").click()
    settle(page)


@pytest.mark.parametrize("desktop", [True])
def test_the_bars_their_menu_hover_and_a_log_y(app_page: Page, scatter_path: Path) -> None:  # noqa: PLR0915
    """The icon draws the means as bars, the menu's Sum draws them again; their hover shows the statistic; a log y blocks them and undo brings them back (Issue #652)."""
    page = app_page
    # The buttons of undo, redo and the favorites are the window's (Issue #521).
    in_window(page)
    errors = watch_errors(page)
    expect(page.locator("#columns .column").filter(has_text="c")).to_be_visible()
    place(page, "g", "x")
    place(page, "y", "y")
    page.wait_for_function(PAINTED_PIXEL)
    plots: list[dict] = []
    page.on("request", lambda r: PLOT.search(r.url) and plots.append(r.post_data_json))

    # The icon plots again with the bars of the means; without the points
    # the bars alone are drawn.
    expect(icon(page)).to_be_enabled()
    with page.expect_response(PLOT) as answer:
        icon(page).click()
    settle(page)
    assert plots[-1]["bar"] == {"stat": "mean", "position": "dodge", "error": "none"}
    expect(icon(page)).to_have_attribute("title", re.compile(r"Bar chart \(Mean\)"))
    bars = answer.value.json()["meta"]["panels"][0]["bars"]
    assert [(level, n) for level, _, n, *_ in bars] == [(0, 200), (1, 50), (2, 50)]
    with page.expect_response(PLOT) as answer:
        icon(page, "points").click()
    settle(page)
    meta = answer.value.json()["meta"]
    assert meta["panels"][0]["points"] is False
    # The automatic range holds 0.
    assert page.evaluate(f"{FULL}.yaxis.range[0]") <= 0
    frame = pl.read_parquet(scatter_path)
    mean_a = frame.filter(pl.col("g") == "a")["y"].mean()
    top_mean = page.evaluate(TOP, 0)
    assert top_mean is not None
    # The bar of a, the lowest mean, is below that of c.
    assert top_mean > page.evaluate(TOP, 2)

    # Over the bar of a the label shows its mean and rows.
    page.mouse.move(*page.evaluate(AT, [0, mean_a / 2]))
    label = page.locator("#hover-label")
    expect(label).to_be_visible()
    expect(label).to_contain_text(f"Mean(y): {mean_a:#.6g}")
    expect(label).to_contain_text("Rows: 200")
    expect(label).to_contain_text("g: a")
    page.mouse.move(0, 0)

    # Sum plots again: a, of the most rows, is the highest bar now.
    icon(page).click(button="right")
    menu = page.locator(".scale-menu")
    expect(menu.locator(".scale-menu-heading")).to_have_text(["Statistic", "Bars of the series", "Error bars", "Value labels"])
    with page.expect_response(PLOT):
        menu.get_by_text("Sum", exact=True).click()
    settle(page)
    assert plots[-1]["bar"] == {"stat": "sum", "position": "dodge", "error": "none"}
    expect(icon(page)).to_have_attribute("title", re.compile(r"Bar chart \(Sum\)"))
    top_sum = page.evaluate(TOP, 0)
    assert top_sum is not None
    assert top_sum < top_mean
    assert top_sum < page.evaluate(TOP, 2)

    # A log y blocks the bars: the points are drawn instead.
    set_log_y(page)
    expect(icon(page)).to_be_disabled()
    expect(icon(page)).not_to_have_class(re.compile(r"\bon\b"))
    expect(icon(page, "points")).to_have_class(re.compile(r"\bon\b"))
    assert plots[-1]["encoding"]["elements"] == ["points"]
    assert plots[-1]["bar"] == {"stat": "sum", "position": "dodge", "error": "none"}
    assert page.evaluate(f"{FULL}.yaxis.type") == "log"
    # Linear again lets the bars be picked; the points stay.
    set_log_y(page)
    expect(icon(page)).to_be_enabled()
    expect(icon(page)).not_to_have_class(re.compile(r"\bon\b"))

    # Undo goes back to the log y, the bars blocked, then to the bars of the sums.
    page.get_by_role("button", name=UNDO).click()
    settle(page)
    page.wait_for_function(f"() => {FULL}.yaxis.type === 'log'")
    expect(icon(page)).to_be_disabled()
    page.get_by_role("button", name=UNDO).click()
    settle(page)
    page.wait_for_function(f"() => {FULL}.yaxis.type !== 'log'")
    expect(icon(page)).to_be_enabled()
    expect(icon(page)).to_have_class(re.compile(r"\bon\b"))
    expect(icon(page, "points")).not_to_have_class(re.compile(r"\bon\b"))
    expect(icon(page)).to_have_attribute("title", re.compile(r"Bar chart \(Sum\)"))
    assert errors == []


def test_the_one_band_names_its_series_under_their_bars(app_page: Page) -> None:
    """Without X the bars of the color's levels stand side by side in the one band, each named under it (Issue #652)."""
    page = app_page
    errors = watch_errors(page)
    expect(page.locator("#columns .column").filter(has_text="c")).to_be_visible()
    place(page, "g", "x")
    place(page, "y", "y")
    place(page, "c", "color")
    page.wait_for_function(PAINTED_PIXEL)
    with page.expect_response(PLOT):
        icon(page).click()
    settle(page)
    with page.expect_response(PLOT) as answer:
        page.locator('.zone[data-role="x"] .chip-remove').click()
    settle(page)
    meta = answer.value.json()["meta"]
    assert meta["one_band"] is True
    assert sorted(series for _, series, *_ in meta["panels"][0]["bars"]) == [0, 1]
    expect(icon(page)).to_have_class(re.compile(r"\bon\b"))
    expect(page.locator("#plot .xtick text")).to_have_text(["u", "v"])
    assert errors == []


def test_the_bars_are_stacked_and_stacked_to_100_percent(app_page: Page) -> None:  # noqa: PLR0915
    """The menu stacks the sums of the color's levels one on another, then to 100 % with "%" ticks and a share in the hover; the points added stack them back on the values' axis (Issue #653)."""
    page = app_page
    errors = watch_errors(page)
    expect(page.locator("#columns .column").filter(has_text="c")).to_be_visible()
    place(page, "g", "x")
    place(page, "y", "y")
    place(page, "c", "color")
    page.wait_for_function(PAINTED_PIXEL)
    plots: list[dict] = []
    page.on("request", lambda r: PLOT.search(r.url) and plots.append(r.post_data_json))
    with page.expect_response(PLOT):
        icon(page).click()
    settle(page)
    with page.expect_response(PLOT):
        icon(page, "points").click()
    settle(page)

    def pick(name: str) -> None:
        icon(page).click(button="right")
        with page.expect_response(PLOT):
            page.locator(".scale-menu").get_by_text(name, exact=True).click()
        settle(page)

    # The mean cannot be stacked.
    icon(page).click(button="right")
    expect(page.locator(".scale-menu").get_by_text("Stacked", exact=True)).to_be_disabled()
    page.keyboard.press("Escape")
    pick("Sum")
    # Side by side, the middle of a level's band lies between the two bars.
    assert page.evaluate(RUNS, 0) == []
    pick("Stacked")
    assert plots[-1]["bar"] == {"stat": "sum", "position": "stack", "error": "none"}
    expect(icon(page)).to_have_attribute("title", re.compile(r"Bar chart \(Sum, Stacked\)"))
    # Stacked, the two colors lie one on the other in the middle of the band.
    runs = page.evaluate(RUNS, 0)
    assert len(runs) == 2
    assert runs[0] != runs[1]
    assert not any("%" in t for t in page.locator("#plot .ytick text").all_text_contents())

    pick("Proportion")
    assert plots[-1]["bar"] == {"stat": "sum", "position": "fill", "error": "none"}
    expect(icon(page)).to_have_attribute("title", re.compile(r"Bar chart \(Sum, Proportion\)"))
    # Every level's stack ends at 100 %.
    tops = [page.evaluate(TOP, level) for level in (0, 1, 2)]
    assert None not in tops
    assert max(tops) - min(tops) <= 1
    assert tops[0] == pytest.approx(page.evaluate(f"{FULL}.yaxis._offset + {FULL}.yaxis.l2p(100)"), abs=1)
    assert any(t.endswith("%") for t in page.locator("#plot .ytick text").all_text_contents())
    page.mouse.move(*page.evaluate(AT, [0, 5]))
    label = page.locator("#hover-label")
    expect(label).to_be_visible()
    expect(label).to_contain_text("Total: ")
    expect(label).to_contain_text(re.compile(r"Share: \d+\.\d%"))
    page.mouse.move(0, 0)

    # The points added: the figure no longer draws bar charts alone, so the
    # bars are stacked on the values' axis.
    with page.expect_response(PLOT):
        icon(page, "points").click()
    settle(page)
    assert plots[-1]["bar"] == {"stat": "sum", "position": "stack", "error": "none"}
    assert plots[-1]["encoding"]["elements"] == ["points", "bar"]
    expect(icon(page)).to_have_attribute("title", re.compile(r"Bar chart \(Sum, Stacked\)"))
    assert not any("%" in t for t in page.locator("#plot .ytick text").all_text_contents())
    icon(page).click(button="right")
    menu = page.locator(".scale-menu")
    expect(menu.locator(".scale-menu-item.checked")).to_have_text(["Sum", "Stacked", "None", "None"])
    expect(menu.get_by_text("Proportion", exact=True)).to_be_disabled()
    page.keyboard.press("Escape")
    assert errors == []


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


def bars_alone(page: Page) -> list:
    """Place g on X, y on Y and c on Color, draw the bars of the means without the points, and return the bars of the panel."""
    expect(page.locator("#columns .column").filter(has_text="c")).to_be_visible()
    place(page, "g", "x")
    place(page, "y", "y")
    place(page, "c", "color")
    page.wait_for_function(PAINTED_PIXEL)
    with page.expect_response(PLOT):
        icon(page).click()
    settle(page)
    with page.expect_response(PLOT) as answer:
        icon(page, "points").click()
    settle(page)
    panel = answer.value.json()["meta"]["panels"][0]
    assert panel["points"] is False
    return panel["bars"]


def test_bars_alone_draw_under_a_filter_on_their_x(app_page: Page) -> None:
    """With a filter keeping level b of X, turning the points off draws the one bar of b: the rows the filter leaves out fail no plot (Issue #724)."""
    page = app_page
    errors = watch_errors(page)
    expect(page.locator("#columns .column").filter(has_text="c")).to_be_visible()
    place(page, "g", "x")
    place(page, "y", "y")
    add_cards(page, "g")
    tick(page, "g", ["b"])
    with page.expect_response(PLOT):
        icon(page).click()
    settle(page)
    with page.expect_response(PLOT) as answer:
        icon(page, "points").click()
    settle(page)
    assert answer.value.status == 200
    expect(icon(page, "points")).not_to_have_class(re.compile(r"\bon\b"))
    panel = answer.value.json()["meta"]["panels"][0]
    assert panel["points"] is False
    assert [(level, n) for level, _, n, *_ in panel["bars"]] == [(0, 50)]
    expect(page.locator("#status")).not_to_have_class(re.compile(r"\bnotice-error\b"))
    assert errors == []


def middle(bar: list) -> list[float]:
    """Return the middle of a bar of two series side by side: its slot's middle, half its value."""
    level, series, _, value, *_ = bar
    return [level - 0.2 + 0.4 * series, value / 2]


def drag_mode(page: Page, name: str, mode: str) -> None:
    """Press the drag mode `name` of the plot bar and wait until plotly takes `mode`."""
    page.locator("#plot-bar").get_by_role("button", name=name).click()
    page.wait_for_function(f"(mode) => {FULL}.dragmode === mode", arg=mode)


def click(page: Page, at: list[float]) -> None:
    """Click the position `at` of the first panel, past plotly's double click of the click before."""
    page.wait_for_timeout(page.evaluate("document.getElementById('plot')._context.doubleClickDelay") + 100)
    page.mouse.click(*page.evaluate(AT, at))


def test_a_box_on_bars_alone_selects_the_rows_of_one_bar(app_page: Page) -> None:
    """A Box Select drag inside one bar selects that bar's rows, as many as it counts, and fades the other bars (Issue #654)."""
    page = app_page
    errors = watch_errors(page)
    bars = bars_alone(page)
    chosen = next(bar for bar in bars if bar[:2] == [1, 0])
    other = next(bar for bar in bars if bar[:2] == [0, 1])
    points = [middle(chosen), middle(other)]
    assert page.evaluate(ALPHAS, points) == pytest.approx([0.6, 0.6], abs=0.02)

    drag_mode(page, "Box Select", "select")
    level, _, n, value, *_ = chosen
    start = page.evaluate(AT, [level - 0.3, value * 0.6])
    end = page.evaluate(AT, [level - 0.1, value * 0.3])
    with page.expect_response(SELECTION) as answer:
        page.mouse.move(*start)
        page.mouse.down()
        page.mouse.move(*end, steps=5)
        page.mouse.up()
    assert answer.value.json()["rows"] == n
    expect(page.locator("#table")).to_be_visible()
    expect(page.locator("#table .table-title")).to_have_text(re.compile(r"\d+ rows? selected"))
    assert selected_rows(page) == n
    assert page.evaluate(ALPHAS, points) == pytest.approx([0.6, 0.15], abs=0.02)
    assert errors == []


def test_a_click_on_a_bar_selects_its_rows_and_beside_it_drops_them(app_page: Page) -> None:
    """In Box Select a click on a bar selects its rows as its box does, a click on it again keeps them, a click beside every bar drops them; in Pan a click selects nothing (Issue #654)."""
    page = app_page
    errors = watch_errors(page)
    bars = bars_alone(page)
    chosen = next(bar for bar in bars if bar[:2] == [2, 1])
    other = next(bar for bar in bars if bar[:2] == [0, 0])
    points = [middle(chosen), middle(other)]
    selections: list[str] = []
    page.on("request", lambda r: SELECTION.search(r.url) and selections.append(r.method))

    # Pan: a click on the bar selects nothing.
    click(page, middle(chosen))
    settle(page)
    assert selections == []
    expect(page.locator("#table")).to_be_hidden()

    drag_mode(page, "Box Select", "select")
    with page.expect_response(SELECTION) as answer:
        click(page, middle(chosen))
    layer = answer.value.json()
    assert layer["rows"] == chosen[2]
    level, series, _, value, *_ = chosen
    lo, hi = layer["selection"]["x_range"]
    assert [lo, hi] == pytest.approx([level - 0.2 + 0.4 * series - 0.16, level - 0.2 + 0.4 * series + 0.16])
    assert layer["selection"]["y_range"] == pytest.approx(sorted([0, value]))
    expect(page.locator("#table")).to_be_visible()
    expect(page.locator("#table .table-title")).to_have_text(re.compile(r"\d+ rows? selected"))
    assert selected_rows(page) == chosen[2]
    assert page.evaluate(ALPHAS, points) == pytest.approx([0.6, 0.15], abs=0.02)
    settle(page)
    assert selections == ["POST"]

    # The bar selected again: the selection stays.
    click(page, middle(chosen))
    settle(page)
    assert selections == ["POST"]
    expect(page.locator("#table")).to_be_visible()
    assert page.evaluate(ALPHAS, points) == pytest.approx([0.6, 0.15], abs=0.02)

    # Between the bands, beside every bar: the selection drops.
    with page.expect_request(lambda r: SELECTION.search(r.url) and r.method == "DELETE"):
        click(page, [0.5, chosen[3] / 2])
    expect(page.locator("#table")).to_be_hidden()
    assert page.evaluate(ALPHAS, points) == pytest.approx([0.6, 0.6], abs=0.02)
    assert errors == []


def test_a_click_on_a_bar_after_a_box_drops_plotlys_box(app_page: Page) -> None:
    """After a Box Select drag over one bar, a click on another bar selects that bar's rows, fades the first and drops plotly's box of the drag (Issue #654)."""
    page = app_page
    errors = watch_errors(page)
    bars = bars_alone(page)
    first = next(bar for bar in bars if bar[:2] == [0, 0])
    second = next(bar for bar in bars if bar[:2] == [2, 1])
    points = [middle(first), middle(second)]
    drag_mode(page, "Box Select", "select")
    level, _, n, value, *_ = first
    with page.expect_response(SELECTION):
        page.mouse.move(*page.evaluate(AT, [level - 0.3, value * 0.6]))
        page.mouse.down()
        page.mouse.move(*page.evaluate(AT, [level - 0.1, value * 0.3]), steps=5)
        page.mouse.up()
    expect(page.locator("#table .table-title")).to_have_text(re.compile(r"\d+ rows? selected"))
    assert selected_rows(page) == n
    assert page.evaluate("document.getElementById('plot').layout.selections.length") == 1

    selections: list[str] = []
    page.on("request", lambda r: SELECTION.search(r.url) and selections.append(r.method))
    with page.expect_response(lambda r: SELECTION.search(r.url) and r.request.method == "POST") as answer:
        click(page, middle(second))
    assert answer.value.json()["rows"] == second[2]
    page.wait_for_function("() => !document.getElementById('plot').layout.selections?.length")
    expect(page.locator("#table .table-title")).to_have_text(re.compile(rf"^{second[2]} rows? selected"))
    settle(page)
    assert page.evaluate(ALPHAS, points) == pytest.approx([0.15, 0.6], abs=0.02)
    expect(page.locator("#table")).to_be_visible()
    # plotly's dropped box does not drop the selection.
    assert selections == ["POST"]
    assert errors == []


# The [r, g, b, a] of the most opaque of the image layers' canvas pixels at
# a position [x, y] of the first panel's axes: in the column `TOP` reads
# and the columns either side of it (a line 1.5 px wide may cover one
# column of them whole, not that one).
PIXEL = """([x, y]) => {
  const full = document.getElementById("plot")._fullLayout;
  const canvas = document.querySelector("canvas.image-layers");
  const dpr = canvas.width / full.width;
  const px = Math.round((full.xaxis._offset + full.xaxis.l2p(x)) * dpr);
  const py = Math.floor((full.yaxis._offset + full.yaxis.l2p(y)) * dpr);
  const { data } = canvas.getContext("2d").getImageData(px - 1, py, 3, 1);
  const pixels = [0, 1, 2].map((i) => Array.from(data.slice(i * 4, i * 4 + 4)));
  return pixels.reduce((a, b) => (b[3] > a[3] ? b : a));
}"""


def test_the_error_bars_of_the_standard_deviation_stand_over_the_bars(app_page: Page, scatter_path: Path) -> None:
    """The menu's Standard deviation plots again with the error bars: in the column of a bar's middle, a line of the bar's color runs above the bar's top, up to the mean plus the standard deviation (Issue #657)."""
    page = app_page
    errors = watch_errors(page)
    expect(page.locator("#columns .column").filter(has_text="c")).to_be_visible()
    place(page, "g", "x")
    place(page, "y", "y")
    page.wait_for_function(PAINTED_PIXEL)
    plots: list[dict] = []
    page.on("request", lambda r: PLOT.search(r.url) and plots.append(r.post_data_json))
    with page.expect_response(PLOT):
        icon(page).click()
    settle(page)
    with page.expect_response(PLOT):
        icon(page, "points").click()
    settle(page)
    frame = pl.read_parquet(scatter_path).filter(pl.col("g") == "a")
    mean, sd = frame["y"].mean(), frame["y"].std()
    bar_top = page.evaluate(TOP, 0)
    assert bar_top == pytest.approx(page.evaluate(AT, [0, mean])[1] - page.evaluate("document.getElementById('plot').getBoundingClientRect().top"), abs=1.5)

    icon(page).click(button="right")
    with page.expect_response(PLOT) as answer:
        page.locator(".scale-menu").get_by_text("Standard deviation", exact=True).click()
    settle(page)
    assert plots[-1]["bar"] == {"stat": "mean", "position": "dodge", "error": "sd"}
    expect(icon(page)).to_have_attribute("title", re.compile(r"Bar chart \(Mean, Standard deviation\)"))
    meta = answer.value.json()["meta"]
    assert meta["bar_error"] == "sd"
    low, high = meta["panels"][0]["bars"][0][4:]
    assert [low, high] == pytest.approx([mean - sd, mean + sd], rel=1e-9)
    # The line reaches the mean plus the standard deviation, above the bar.
    top = page.evaluate(TOP, 0)
    plot_top = page.evaluate("document.getElementById('plot').getBoundingClientRect().top")
    assert top == pytest.approx(page.evaluate(AT, [0, high])[1] - plot_top, abs=1.5)
    assert top < bar_top - 5
    # Its pixels above the bar are of the bar's color, more opaque than the
    # bar's 0.6: a line 1.5 px wide covers 3/4 of a pixel or more.
    line = page.evaluate(PIXEL, [0, (mean + high) / 2])
    bar = page.evaluate(PIXEL, [0, mean / 2])
    assert line[:3] == pytest.approx(bar[:3], abs=4)
    assert line[3] >= 0.75 * 255 - 2
    assert bar[3] == pytest.approx(0.6 * 255, abs=2)
    assert errors == []


# The [r, g, b] of the image layers' canvas pixels at least half opaque in
# the rectangle of CSS px `[x0, y0, x1, y1]` of the plot.
OPAQUE = """([x0, y0, x1, y1]) => {
  const full = document.getElementById("plot")._fullLayout;
  const canvas = document.querySelector("canvas.image-layers");
  const dpr = canvas.width / full.width;
  const [left, top] = [Math.round(x0 * dpr), Math.round(y0 * dpr)];
  const [width, height] = [Math.round((x1 - x0) * dpr), Math.round((y1 - y0) * dpr)];
  const { data } = canvas.getContext("2d").getImageData(left, top, width, height);
  const found = [];
  for (let i = 0; i < width * height; i++) if (data[i * 4 + 3] >= 128) found.push(Array.from(data.slice(i * 4, i * 4 + 3)));
  return found;
}"""


def test_the_value_labels_are_written_above_the_bars_without_plotting_again(app_page: Page, scatter_path: Path) -> None:
    """The menu's Show writes the value labels at once, with no plot request: above the top of a bar, pixels of the tick labels' color appear where none were (Issue #658)."""
    page = app_page
    errors = watch_errors(page)
    expect(page.locator("#columns .column").filter(has_text="c")).to_be_visible()
    place(page, "g", "x")
    place(page, "y", "y")
    page.wait_for_function(PAINTED_PIXEL)
    plots: list[dict] = []
    page.on("request", lambda r: PLOT.search(r.url) and plots.append(r.post_data_json))
    with page.expect_response(PLOT):
        icon(page).click()
    settle(page)
    with page.expect_response(PLOT):
        icon(page, "points").click()
    settle(page)
    bar_top = page.evaluate(TOP, 0)
    middle = page.evaluate(f"{FULL}.xaxis._offset + {FULL}.xaxis.l2p(0)")
    # The 20 CSS px above the bar of a, across its middle.
    above = [middle - 20, bar_top - 21, middle + 20, bar_top - 1]
    assert page.evaluate(OPAQUE, above) == []
    sent = len(plots)

    icon(page).click(button="right")
    page.locator(".scale-menu").get_by_text("Show", exact=True).click()
    page.wait_for_function(f"(above) => ({OPAQUE})(above).length > 0", arg=above)
    settle(page)
    assert len(plots) == sent
    # The text is of the tick labels' color, the figure's font color #444.
    assert page.evaluate(f"{FULL}.font.color") == "#444"
    assert any(pixel == pytest.approx([0x44] * 3, abs=24) for pixel in page.evaluate(OPAQUE, above))
    assert errors == []
