"""E2E: the histograms behind the points, their menu, a zoom and undo (Issue #459)."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.test_app_menu import in_window
from tests.e2e.test_axis_freeze import hold
from tests.e2e.test_kept_ranges import settle
from tests.e2e.test_scatter import PAINTED_PIXEL, place, watch_errors
from tests.waits import nothing_happens_within

pytestmark = pytest.mark.e2e

PLOT = re.compile(r"/api/plot$")
VIEW = re.compile(r"/api/view$")
UNDO = "Undo (Ctrl+Z)"

# The pixels of the image layers' canvas painted in the lower third of the
# first panel, where the bars rise from its bottom edge.
LOWER_PAINTED = """() => {
  const full = document.getElementById("plot")._fullLayout;
  const canvas = document.querySelector("canvas.image-layers");
  const dpr = canvas.width / full.width;
  const left = Math.ceil(full.xaxis._offset * dpr);
  const width = Math.floor(full.xaxis._length * dpr);
  const top = Math.ceil((full.yaxis._offset + full.yaxis._length * 2 / 3) * dpr);
  const height = Math.floor(full.yaxis._length / 3 * dpr) - 1;
  const { data } = canvas.getContext("2d").getImageData(left, top, width, height);
  let painted = 0;
  for (let i = 3; i < data.length; i += 4) if (data[i] > 0) painted++;
  return painted;
}"""


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Write sparse rows of x, y and two colors: the points leave most of the panel clear."""
    rng = np.random.default_rng(459)
    n = 300
    frame = pl.DataFrame(
        {"x": rng.normal(0, 1, n), "y": rng.normal(0, 1, n), "c": rng.choice(["a", "b"], n)}
    )
    path = tmp_path / "hist.parquet"
    frame.write_parquet(path)
    return path


def icon(page: Page):  # noqa: ANN201 - a playwright Locator
    """Return the icon of the histograms."""
    return page.locator('#elements .element[data-element="hist"]')


def open_menu(page: Page):  # noqa: ANN201 - a playwright Locator
    """Open the histograms' menu and return it."""
    icon(page).click(button="right")
    menu = page.locator(".scale-menu")
    expect(menu).to_be_visible()
    return menu


@pytest.mark.parametrize("desktop", [True])
def test_the_bars_their_menu_a_zoom_and_undo(app_page: Page) -> None:  # noqa: PLR0915
    """The icon adds the bars; the bins plot again with the number typed, the height draws again without a plot; a wrong number is refused; a zoom keeps the overview's bars; undo goes back."""
    page = app_page
    # The buttons of undo, redo and the favorites are the window's (Issue #521).
    in_window(page)
    errors = watch_errors(page)
    expect(page.locator("#columns .column").filter(has_text="c")).to_be_visible()
    # X alone draws the histograms alone (Issue #460); Y draws the points
    # chosen before, without the bars.
    place(page, "x", "x")
    expect(icon(page)).to_have_attribute("aria-pressed", "true")
    expect(icon(page)).to_have_attribute("title", re.compile("cannot remove: nothing else to draw"))
    place(page, "y", "y")
    expect(icon(page)).to_have_attribute("aria-pressed", "false")
    place(page, "c", "color")
    page.wait_for_function(PAINTED_PIXEL)
    before = page.evaluate(LOWER_PAINTED)
    plots: list[dict] = []
    page.on("request", lambda r: PLOT.search(r.url) and plots.append(r.post_data_json))

    # The icon plots again with the bars of x in 10 bins, under the points.
    expect(icon(page)).to_be_enabled()
    expect(icon(page)).to_have_attribute("title", re.compile(r"Histogram \(X, 10 bins, ratio\)"))
    with page.expect_response(PLOT) as answer:
        icon(page).click()
    settle(page)
    assert plots[-1]["hist"] == {"axis": "x", "bins": 10, "kind": "hist"}
    first = answer.value.json()["meta"]["panels"][0]["hist"]
    assert first["axis"] == "x"
    assert len(first["edges"]) == 11
    assert sorted(level for level, _ in first["counts"]) == [0, 1]
    assert sum(sum(counts) for _, counts in first["counts"]) == 300
    assert page.evaluate(LOWER_PAINTED) > before + 1000

    # 20 bins plot once more.
    menu = open_menu(page)
    bins = menu.get_by_label("Bins")
    bins.fill("20")
    with page.expect_response(PLOT) as answer:
        bins.press("Enter")
    settle(page)
    assert len(plots) == 2
    assert plots[-1]["hist"] == {"axis": "x", "bins": 20, "kind": "hist"}
    overview = answer.value.json()["meta"]["panels"][0]["hist"]
    assert len(overview["edges"]) == 21
    expect(icon(page)).to_have_attribute("title", re.compile(r"X, 20 bins, ratio"))

    # The height draws the bars again without a plot.
    ratio = page.evaluate(LOWER_PAINTED)
    open_menu(page).get_by_text("count", exact=True).click()
    expect(icon(page)).to_have_attribute("title", re.compile(r"X, 20 bins, count"))
    page.wait_for_function(f"(ratio) => ({LOWER_PAINTED})() !== ratio", arg=ratio)
    settle(page)
    assert len(plots) == 2

    # A wrong number shows the reason and plots nothing.
    for text in ["0", "1001", "abc"]:
        menu = open_menu(page)
        menu.get_by_label("Bins").fill(text)
        menu.get_by_role("button", name="Apply").click()
        expect(menu.locator(".scale-menu-count-error")).to_have_text(
            "Enter an integer from 2 to 1000"
        )
        page.keyboard.press("Escape")
        expect(menu).to_have_count(0)
    nothing_happens_within(page, 300)
    assert len(plots) == 2

    # A zoom keeps the overview's bars.
    with page.expect_response(VIEW) as answer:
        page.evaluate("Plotly.relayout('plot', {'xaxis.range': [-0.5, 0.5]})")
    settle(page)
    assert answer.value.json()["meta"]["panels"][0]["hist"] == overview
    assert len(plots) == 2

    # Undo goes back to the ratio, then to 10 bins.
    page.get_by_role("button", name=UNDO).click()
    expect(icon(page)).to_have_attribute("title", re.compile(r"X, 20 bins, ratio"))
    settle(page)
    page.get_by_role("button", name=UNDO).click()
    expect(icon(page)).to_have_attribute("title", re.compile(r"X, 10 bins, ratio"))
    settle(page)
    assert plots[-1]["hist"] == {"axis": "x", "bins": 10, "kind": "hist"}
    assert errors == []


@pytest.mark.parametrize("desktop", [True])
def test_a_height_picked_while_bins_are_plotted_is_a_step_of_its_own(app_page: Page) -> None:
    """A height picked before the plot of other bins ends takes a step with the bins shown; the plot then takes its own, so undo goes back one at a time."""
    page = app_page
    # The buttons of undo, redo and the favorites are the window's (Issue #521).
    in_window(page)
    errors = watch_errors(page)
    expect(page.locator("#columns .column").filter(has_text="c")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "c", "color")
    page.wait_for_function(PAINTED_PIXEL)
    with page.expect_response(PLOT):
        icon(page).click()
    settle(page)

    release = hold(page, "**/api/plot")
    bins = open_menu(page).get_by_label("Bins")
    bins.fill("20")
    with page.expect_request(PLOT):
        bins.press("Enter")
    open_menu(page).get_by_text("count", exact=True).click()
    expect(icon(page)).to_have_attribute("title", re.compile(r"X, 20 bins, count"))
    with page.expect_response(PLOT):
        release()
    settle(page)

    page.get_by_role("button", name=UNDO).click()
    expect(icon(page)).to_have_attribute("title", re.compile(r"X, 10 bins, count"))
    settle(page)
    page.get_by_role("button", name=UNDO).click()
    expect(icon(page)).to_have_attribute("title", re.compile(r"X, 10 bins, ratio"))
    settle(page)
    expect(page.get_by_role("button", name=UNDO)).to_be_enabled()
    assert errors == []


# The CSS pixel of the plot of a position (x, y) on the first panel's axes,
# in the page.
AT = """([x, y]) => {
  const full = document.getElementById("plot")._fullLayout;
  const rect = document.getElementById("plot").getBoundingClientRect();
  return [rect.left + full.xaxis._offset + full.xaxis.l2p(x), rect.top + full.yaxis._offset + full.yaxis.l2p(y)];
}"""

# The CSS pixel of the plot, in the page, at the middle of a bar of the first
# panel: along x at `middle` (a position), half `part` of the panel's height
# (the bar's length) up from its bottom edge.
BAR_MIDDLE = """([middle, part]) => {
  const full = document.getElementById("plot")._fullLayout;
  const rect = document.getElementById("plot").getBoundingClientRect();
  const { xaxis, yaxis } = full;
  return [
    rect.left + xaxis._offset + xaxis.l2p(middle),
    rect.top + yaxis._offset + yaxis._length * (1 - part / 2),
  ];
}"""


@pytest.mark.parametrize("desktop", [True])
def test_the_bars_in_front_show_their_hover_without_a_plot(app_page: Page, scatter_path: Path) -> None:
    """The front picks the bars without a plot; over the highest bar the label shows its rows, over a point above the bars the point's row; undo goes back to the points in front (Issue #475)."""
    page = app_page
    # The buttons of undo, redo and the favorites are the window's (Issue #521).
    in_window(page)
    errors = watch_errors(page)
    expect(page.locator("#columns .column").filter(has_text="c")).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "c", "color")
    page.wait_for_function(PAINTED_PIXEL)
    with page.expect_response(PLOT) as answer:
        icon(page).click()
    settle(page)
    hist = answer.value.json()["meta"]["panels"][0]["hist"]
    plots: list[str] = []
    page.on("request", lambda r: PLOT.search(r.url) and plots.append(r.url))

    menu = open_menu(page)
    expect(menu.locator(".scale-menu-heading")).to_have_text(["Histogram axis", "In front", "Number of bins", "Height"])
    menu.get_by_text("Histogram", exact=True).click()
    expect(icon(page)).to_have_attribute("title", re.compile(r"X, 10 bins, ratio, bars in front"))
    settle(page)
    assert plots == []

    # The highest bar of every level in ratios is a third of the panel high.
    edges = hist["edges"]
    ratios = {level: [n / sum(counts) * 100 for n in counts] for level, counts in hist["counts"]}
    bars = [(value, i) for values in ratios.values() for i, value in enumerate(values)]
    _, highest_bin = max(bars)
    x, y = page.evaluate(BAR_MIDDLE, [(edges[highest_bin] + edges[highest_bin + 1]) / 2, 1 / 3])
    page.mouse.move(x, y)
    label = page.locator("#hover-label")
    expect(label).to_be_visible()
    expect(label).to_contain_text("Count:")
    expect(label).to_contain_text("Ratio:")
    expect(label).to_contain_text(re.compile(r"^c: \w+\nx: \["))

    # The highest point lies above every bar: its row shows.
    frame = pl.read_parquet(scatter_path)
    highest = frame.row(int(frame["y"].arg_max()), named=True)
    page.mouse.move(*page.evaluate(AT, [highest["x"], highest["y"]]))
    expect(label).to_contain_text("Row:")
    expect(label).not_to_contain_text("Count:")

    # Undo goes back to the points in front (a step applied is plotted, as
    # one of another height).
    page.get_by_role("button", name=UNDO).click()
    expect(icon(page)).to_have_attribute("title", re.compile(r"X, 10 bins, ratio\)"))
    settle(page)
    open_menu(page)
    expect(page.locator(".scale-menu .scale-menu-item.checked")).to_have_text(["X", "Points", "ratio"])
    page.keyboard.press("Escape")
    assert errors == []
