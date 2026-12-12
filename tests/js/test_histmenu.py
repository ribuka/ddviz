"""JS: histmenu.js, the menu of the histograms behind the points: the axis, the front (Issue #475), the number of bins and the height (Issue #459), and the kind and the way of putting the bars together of a figure of X alone (Issue #476)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect

from tests.js.test_keys import press_conversion_enters, press_plain_enter

pytestmark = pytest.mark.js

DEFAULT = {"axis": "x", "bins": 10, "stat": "ratio", "front": "points", "kind": "hist", "multiple": "layer"}


def test_the_number_of_bins_takes_whole_numbers_from_2_to_1000(js_page: Page) -> None:
    """2, 10 and 1000 are taken, with blanks and leading zeros; 0, 1, 1001, fractions, signs, exponents and letters are refused."""
    good = {"2": 2, "10": 10, "1000": 1000, " 020 ": 20}
    wrong = ["", "0", "1", "1001", "10.5", "10.0", "+3", "1e1", "abc", "１０"]
    found = js_page.evaluate(
        """async (texts) => {
          const { parseHistBins } = await import("/static/js/histmenu.js");
          return texts.map(parseHistBins);
        }""",
        [*good, *wrong],
    )
    assert found == list(good.values()) + [None] * len(wrong)


def test_the_text_of_the_settings(js_page: Page) -> None:
    """The icon's title shows the axis, the bins and the height, and ", bars in front" with the bars in front (Issue #475)."""
    settings = [
        ({**DEFAULT}, False),
        ({**DEFAULT, "front": "hist"}, False),
        ({**DEFAULT, "axis": "y", "bins": 25, "stat": "count"}, False),
        ({**DEFAULT, "stat": "ratio_panel", "multiple": "stack", "kind": "ecdf"}, False),
        ({**DEFAULT, "axis": "y", "bins": 25, "stat": "count", "front": "hist"}, True),
        ({**DEFAULT, "stat": "ratio_panel", "multiple": "stack"}, True),
        ({**DEFAULT, "stat": "count", "multiple": "dodge"}, True),
        ({**DEFAULT, "stat": "count", "kind": "ecdf", "multiple": "stack"}, True),
        ({**DEFAULT, "multiple": "fill"}, True),
    ]
    texts = js_page.evaluate(
        """async (settings) => {
          const { histogramText } = await import("/static/js/histmenu.js");
          return settings.map(([histogram, histOnly]) => histogramText(histogram, histOnly));
        }""",
        settings,
    )
    # A figure of X alone counts X and draws no point whatever is set: no
    # axis (Issue #460) and no front; it shows the way its bars are put
    # together but layered, no height for bars filled to 100 %, and no bins
    # for its ECDF (Issue #476), which the scatter plot's bars ignore.
    assert texts == [
        "X, 10 bins, ratio",
        "X, 10 bins, ratio, bars in front",
        "Y, 25 bins, count",
        "X, 10 bins, ratio (panel)",
        "25 bins, count",
        "10 bins, Stacked, ratio (panel)",
        "10 bins, Side by side, count",
        "ECDF, count",
        "10 bins, Proportion",
    ]


def _open(page: Page, histogram: dict, hist_only: bool = False, numeric_x: bool = True) -> None:
    """Open the menu with `histogram` (of a figure of X alone with `hist_only`, of a numeric x column with `numeric_x`); `window.picked` gets each histogram passed to `onPick`."""
    page.evaluate(
        """async ([histogram, histOnly, numericX]) => {
          const { openHistMenu } = await import("/static/js/histmenu.js");
          window.picked = [];
          openHistMenu({ clientX: 10, clientY: 10 }, histogram, (h) => window.picked.push(h), histOnly, numericX);
        }""",
        [histogram, hist_only, numeric_x],
    )


def test_a_figure_of_x_alone_has_no_axis_to_pick(js_page: Page) -> None:
    """The menu of a figure of X alone has the kind, the way of putting the bars together (Issue #476), the bins and the height, without the axis (Issue #460) and the front (Issue #475)."""
    _open(js_page, {**DEFAULT, "axis": "y"}, hist_only=True)
    menu = js_page.locator(".scale-menu")
    expect(menu.locator(".scale-menu-heading")).to_have_text(["Plot kind", "Bars of the levels", "Number of bins", "Height"])
    expect(menu.locator(".scale-menu-item.checked")).to_have_text(["Histogram", "Layered", "ratio"])
    expect(menu.locator(".scale-menu-item")).to_have_text(
        ["Histogram", "ECDF", "Layered", "Stacked", "Side by side", "Proportion", "ratio", "ratio (panel)", "count"]
    )
    menu.get_by_text("count", exact=True).click()
    assert js_page.evaluate("window.picked") == [{**DEFAULT, "axis": "y", "stat": "count"}]


def test_a_figure_of_x_alone_picks_the_kind_and_the_way_of_putting_the_bars(js_page: Page) -> None:
    """The kind and the way of putting the bars together are picked with the other settings kept (Issue #476)."""
    picked = []
    for item in ("Stacked", "ECDF", "ratio (panel)"):
        _open(js_page, DEFAULT, hist_only=True)
        js_page.locator(".scale-menu").get_by_text(item, exact=True).click()
        picked += js_page.evaluate("window.picked")
    assert picked == [
        {**DEFAULT, "multiple": "stack"},
        {**DEFAULT, "kind": "ecdf"},
        {**DEFAULT, "stat": "ratio_panel"},
    ]


def test_an_ecdf_has_no_way_of_putting_bars_nor_bins(js_page: Page) -> None:
    """The ECDF of a numeric x shows the kind and the height alone, whatever way of putting the bars is kept (Issue #476)."""
    _open(js_page, {**DEFAULT, "kind": "ecdf", "multiple": "fill"}, hist_only=True)
    menu = js_page.locator(".scale-menu")
    expect(menu.locator(".scale-menu-heading")).to_have_text(["Plot kind", "Height"])
    expect(menu.locator(".scale-menu-item.checked")).to_have_text(["ECDF", "ratio"])


def test_bars_filled_to_100_have_no_height(js_page: Page) -> None:
    """Bars filled to 100 % show no height in a figure of X alone; the scatter plot's bars, layered whatever is set, show it (Issue #476)."""
    _open(js_page, {**DEFAULT, "multiple": "fill"}, hist_only=True)
    expect(js_page.locator(".scale-menu .scale-menu-heading")).to_have_text(["Plot kind", "Bars of the levels", "Number of bins"])
    js_page.keyboard.press("Escape")
    _open(js_page, {**DEFAULT, "multiple": "fill", "kind": "ecdf"})
    headings = ["Histogram axis", "In front", "Number of bins", "Height"]
    expect(js_page.locator(".scale-menu .scale-menu-heading")).to_have_text(headings)


def test_a_categorical_x_cannot_pick_the_ecdf(js_page: Page) -> None:
    """With a categorical x the ECDF is shown disabled; kept from a numeric x, it is checked, but the histograms are drawn and their settings shown (Issue #476)."""
    _open(js_page, DEFAULT, hist_only=True, numeric_x=False)
    menu = js_page.locator(".scale-menu")
    expect(menu.get_by_text("ECDF", exact=True)).to_be_disabled()
    js_page.keyboard.press("Escape")
    _open(js_page, {**DEFAULT, "kind": "ecdf"}, hist_only=True, numeric_x=False)
    menu = js_page.locator(".scale-menu")
    expect(menu.locator(".scale-menu-heading")).to_have_text(["Plot kind", "Bars of the levels", "Number of bins", "Height"])
    expect(menu.locator(".scale-menu-item.checked")).to_have_text(["ECDF", "Layered", "ratio"])


def test_the_items_check_the_settings_and_pick_another(js_page: Page) -> None:
    """The axis, the front and the height drawn are checked; another is picked with the other settings kept, the same one picks nothing."""
    _open(js_page, DEFAULT)
    menu = js_page.locator(".scale-menu")
    expect(menu.locator(".scale-menu-heading")).to_have_text(["Histogram axis", "In front", "Number of bins", "Height"])
    expect(menu.locator(".scale-menu-item.checked")).to_have_text(["X", "Points", "ratio"])
    expect(menu.get_by_label("Bins")).to_have_value("10")
    menu.get_by_text("count", exact=True).click()
    expect(menu).to_have_count(0)
    _open(js_page, DEFAULT)
    js_page.locator(".scale-menu").get_by_text("ratio", exact=True).click()
    assert js_page.evaluate("window.picked") == []
    _open(js_page, DEFAULT)
    js_page.locator(".scale-menu").get_by_text("Y", exact=True).click()
    assert js_page.evaluate("window.picked") == [{**DEFAULT, "axis": "y"}]


def test_the_front_picks_the_bars_or_the_points(js_page: Page) -> None:
    """The front's items pick the bars or the points with the other settings kept; the one drawn picks nothing (Issue #475)."""
    _open(js_page, DEFAULT)
    js_page.locator(".scale-menu").get_by_text("Points", exact=True).click()
    assert js_page.evaluate("window.picked") == []
    _open(js_page, DEFAULT)
    js_page.locator(".scale-menu").get_by_text("Histogram", exact=True).click()
    front = {**DEFAULT, "front": "hist"}
    assert js_page.evaluate("window.picked") == [front]
    _open(js_page, front)
    menu = js_page.locator(".scale-menu")
    expect(menu.locator(".scale-menu-item.checked")).to_have_text(["X", "Histogram", "ratio"])
    menu.get_by_text("Points", exact=True).click()
    assert js_page.evaluate("window.picked") == [DEFAULT]


def test_the_number_of_bins_is_applied_by_enter_or_the_button(js_page: Page) -> None:
    """Enter (not the one of a conversion) or Apply picks the number typed; the same number picks nothing."""
    _open(js_page, DEFAULT)
    bins = js_page.get_by_label("Bins")
    bins.fill("20")
    press_conversion_enters(bins)
    assert js_page.evaluate("window.picked") == []
    press_plain_enter(bins)
    expect(js_page.locator(".scale-menu")).to_have_count(0)
    assert js_page.evaluate("window.picked") == [{**DEFAULT, "bins": 20}]
    _open(js_page, DEFAULT)
    js_page.get_by_role("button", name="Apply").click()
    assert js_page.evaluate("window.picked") == []


@pytest.mark.parametrize("text", ["0", "1001", "abc"])
def test_a_wrong_number_shows_the_reason_and_picks_nothing(js_page: Page, text: str) -> None:
    """A wrong number keeps the menu open with the reason beside the field; Escape then drops the draft."""
    _open(js_page, DEFAULT)
    bins = js_page.get_by_label("Bins")
    bins.fill(text)
    js_page.get_by_role("button", name="Apply").click()
    expect(js_page.locator(".scale-menu-count-error")).to_have_text("Enter an integer from 2 to 1000")
    assert js_page.evaluate("window.picked") == []
    js_page.keyboard.press("Escape")
    expect(js_page.locator(".scale-menu")).to_have_count(0)
    assert js_page.evaluate("window.picked") == []
