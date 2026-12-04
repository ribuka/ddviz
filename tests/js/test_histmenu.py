"""JS: histmenu.js, the menu of the histograms behind the points: the axis, the front (Issue #475), the number of bins and the height (Issue #459)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect

from tests.js.test_keys import press_conversion_enters, press_plain_enter

pytestmark = pytest.mark.js

DEFAULT = {"axis": "x", "bins": 10, "stat": "ratio", "front": "points"}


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
    """The icon's title shows the axis, the bins and the height, and "前面" with the bars in front (Issue #475)."""
    texts = js_page.evaluate(
        """async () => {
          const { histogramText } = await import("/static/js/histmenu.js");
          return [
            histogramText({ axis: "x", bins: 10, stat: "ratio", front: "points" }),
            histogramText({ axis: "x", bins: 10, stat: "ratio", front: "hist" }),
            histogramText({ axis: "y", bins: 25, stat: "count", front: "points" }),
            histogramText({ axis: "y", bins: 25, stat: "count", front: "hist" }, true),
          ];
        }"""
    )
    # A figure of X alone counts X and draws no point whatever is set: no
    # axis (Issue #460) and no front.
    assert texts == ["X、10 ビン、ratio", "X、10 ビン、ratio、前面", "Y、25 ビン、count", "25 ビン、count"]


def _open(page: Page, histogram: dict, hist_only: bool = False) -> None:
    """Open the menu with `histogram` (of a figure of X alone with `hist_only`); `window.picked` gets each histogram passed to `onPick`."""
    page.evaluate(
        """async ([histogram, histOnly]) => {
          const { openHistMenu } = await import("/static/js/histmenu.js");
          window.picked = [];
          openHistMenu({ clientX: 10, clientY: 10 }, histogram, (h) => window.picked.push(h), histOnly);
        }""",
        [histogram, hist_only],
    )


def test_a_figure_of_x_alone_has_no_axis_to_pick(js_page: Page) -> None:
    """The menu of a figure of X alone has the bins and the height, without the axis (Issue #460) and the front (Issue #475)."""
    _open(js_page, {**DEFAULT, "axis": "y"}, hist_only=True)
    menu = js_page.locator(".scale-menu")
    expect(menu.locator(".scale-menu-heading")).to_have_text(["ビンの数", "高さ"])
    expect(menu.locator(".scale-menu-item.checked")).to_have_text(["ratio"])
    menu.get_by_text("count", exact=True).click()
    assert js_page.evaluate("window.picked") == [{**DEFAULT, "axis": "y", "stat": "count"}]


def test_the_items_check_the_settings_and_pick_another(js_page: Page) -> None:
    """The axis, the front and the height drawn are checked; another is picked with the other settings kept, the same one picks nothing."""
    _open(js_page, DEFAULT)
    menu = js_page.locator(".scale-menu")
    expect(menu.locator(".scale-menu-heading")).to_have_text(["ヒストグラムの軸", "前面", "ビンの数", "高さ"])
    expect(menu.locator(".scale-menu-item.checked")).to_have_text(["X", "点", "ratio"])
    expect(menu.get_by_label("ビン")).to_have_value("10")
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
    js_page.locator(".scale-menu").get_by_text("点", exact=True).click()
    assert js_page.evaluate("window.picked") == []
    _open(js_page, DEFAULT)
    js_page.locator(".scale-menu").get_by_text("ヒストグラム", exact=True).click()
    front = {**DEFAULT, "front": "hist"}
    assert js_page.evaluate("window.picked") == [front]
    _open(js_page, front)
    menu = js_page.locator(".scale-menu")
    expect(menu.locator(".scale-menu-item.checked")).to_have_text(["X", "ヒストグラム", "ratio"])
    menu.get_by_text("点", exact=True).click()
    assert js_page.evaluate("window.picked") == [DEFAULT]


def test_the_number_of_bins_is_applied_by_enter_or_the_button(js_page: Page) -> None:
    """Enter (not the one of a conversion) or Apply picks the number typed; the same number picks nothing."""
    _open(js_page, DEFAULT)
    bins = js_page.get_by_label("ビン")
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
    bins = js_page.get_by_label("ビン")
    bins.fill(text)
    js_page.get_by_role("button", name="Apply").click()
    expect(js_page.locator(".scale-menu-count-error")).to_have_text("2 以上 1000 以下の整数を入力してください")
    assert js_page.evaluate("window.picked") == []
    js_page.keyboard.press("Escape")
    expect(js_page.locator(".scale-menu")).to_have_count(0)
    assert js_page.evaluate("window.picked") == []
