"""E2E: the histograms behind the points, their menu, a zoom and undo (Issue #459)."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.test_axis_freeze import hold
from tests.e2e.test_kept_ranges import settle
from tests.e2e.test_scatter import PAINTED_PIXEL, place, watch_errors

pytestmark = pytest.mark.e2e

PLOT = re.compile(r"/api/plot$")
VIEW = re.compile(r"/api/view$")
UNDO = "元に戻す (Ctrl+Z)"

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


def test_the_bars_their_menu_a_zoom_and_undo(app_page: Page) -> None:  # noqa: PLR0915
    """The icon adds the bars; the bins plot again with the number typed, the height draws again without a plot; a wrong number is refused; a zoom keeps the overview's bars; undo goes back."""
    page = app_page
    errors = watch_errors(page)
    expect(page.locator("#columns .column").filter(has_text="c")).to_be_visible()
    # X alone draws the histograms alone (Issue #460); Y draws the points
    # chosen before, without the bars.
    place(page, "x", "x")
    expect(icon(page)).to_have_attribute("aria-pressed", "true")
    expect(icon(page)).to_have_attribute("title", re.compile("ほかに描く要素がないので外せない"))
    place(page, "y", "y")
    expect(icon(page)).to_have_attribute("aria-pressed", "false")
    place(page, "c", "color")
    page.wait_for_function(PAINTED_PIXEL)
    before = page.evaluate(LOWER_PAINTED)
    plots: list[dict] = []
    page.on("request", lambda r: PLOT.search(r.url) and plots.append(r.post_data_json))

    # The icon plots again with the bars of x in 10 bins, under the points.
    expect(icon(page)).to_be_enabled()
    expect(icon(page)).to_have_attribute("title", re.compile(r"ヒストグラム（X、10 ビン、ratio）"))
    with page.expect_response(PLOT) as answer:
        icon(page).click()
    settle(page)
    assert plots[-1]["hist"] == {"axis": "x", "bins": 10}
    first = answer.value.json()["meta"]["panels"][0]["hist"]
    assert first["axis"] == "x"
    assert len(first["edges"]) == 11
    assert sorted(level for level, _ in first["counts"]) == [0, 1]
    assert sum(sum(counts) for _, counts in first["counts"]) == 300
    assert page.evaluate(LOWER_PAINTED) > before + 1000

    # 20 bins plot once more.
    menu = open_menu(page)
    bins = menu.get_by_label("ビン")
    bins.fill("20")
    with page.expect_response(PLOT) as answer:
        bins.press("Enter")
    settle(page)
    assert len(plots) == 2
    assert plots[-1]["hist"] == {"axis": "x", "bins": 20}
    overview = answer.value.json()["meta"]["panels"][0]["hist"]
    assert len(overview["edges"]) == 21
    expect(icon(page)).to_have_attribute("title", re.compile(r"X、20 ビン、ratio"))

    # The height draws the bars again without a plot.
    ratio = page.evaluate(LOWER_PAINTED)
    open_menu(page).get_by_text("count", exact=True).click()
    expect(icon(page)).to_have_attribute("title", re.compile(r"X、20 ビン、count"))
    page.wait_for_function(f"(ratio) => ({LOWER_PAINTED})() !== ratio", arg=ratio)
    settle(page)
    assert len(plots) == 2

    # A wrong number shows the reason and plots nothing.
    for text in ["0", "1001", "abc"]:
        menu = open_menu(page)
        menu.get_by_label("ビン").fill(text)
        menu.get_by_role("button", name="Apply").click()
        expect(menu.locator(".scale-menu-count-error")).to_have_text(
            "2 以上 1000 以下の整数を入力してください"
        )
        page.keyboard.press("Escape")
        expect(menu).to_have_count(0)
    page.wait_for_timeout(300)
    assert len(plots) == 2

    # A zoom keeps the overview's bars.
    with page.expect_response(VIEW) as answer:
        page.evaluate("Plotly.relayout('plot', {'xaxis.range': [-0.5, 0.5]})")
    settle(page)
    assert answer.value.json()["meta"]["panels"][0]["hist"] == overview
    assert len(plots) == 2

    # Undo goes back to the ratio, then to 10 bins.
    page.get_by_role("button", name=UNDO).click()
    expect(icon(page)).to_have_attribute("title", re.compile(r"X、20 ビン、ratio"))
    settle(page)
    page.get_by_role("button", name=UNDO).click()
    expect(icon(page)).to_have_attribute("title", re.compile(r"X、10 ビン、ratio"))
    settle(page)
    assert plots[-1]["hist"] == {"axis": "x", "bins": 10}
    assert errors == []


def test_a_height_picked_while_bins_are_plotted_is_a_step_of_its_own(app_page: Page) -> None:
    """A height picked before the plot of other bins ends takes a step with the bins shown; the plot then takes its own, so undo goes back one at a time."""
    page = app_page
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
    bins = open_menu(page).get_by_label("ビン")
    bins.fill("20")
    with page.expect_request(PLOT):
        bins.press("Enter")
    open_menu(page).get_by_text("count", exact=True).click()
    expect(icon(page)).to_have_attribute("title", re.compile(r"X、20 ビン、count"))
    with page.expect_response(PLOT):
        release()
    settle(page)

    page.get_by_role("button", name=UNDO).click()
    expect(icon(page)).to_have_attribute("title", re.compile(r"X、10 ビン、count"))
    settle(page)
    page.get_by_role("button", name=UNDO).click()
    expect(icon(page)).to_have_attribute("title", re.compile(r"X、10 ビン、ratio"))
    settle(page)
    expect(page.get_by_role("button", name=UNDO)).to_be_enabled()
    assert errors == []
