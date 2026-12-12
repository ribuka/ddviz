"""JS: smoothmenu.js, the menu of the smoothing lines: the straight lines' coefficient, band and intercept, shown only for them (Issue #462)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect

from tests.js.test_keys import press_conversion_enters, press_plain_enter

pytestmark = pytest.mark.js

LINE = {"intercept": 0, "coef": "pearson", "band": "none"}
OLS = {"method": "ols", **LINE}


def test_the_text_of_the_settings(js_page: Page) -> None:
    """The icon's title shows the method, and for a straight line its coefficient and the band of least squares when there is one."""
    texts = js_page.evaluate(
        """async (line) => {
          const { smoothingText } = await import("/static/js/smoothmenu.js");
          return [
            { method: "gcv", ...line },
            { method: "csaps", p: null, ...line },
            { method: "lowess", frac: 2 / 3, ...line },
            { method: "ols", ...line, band: "prediction" },
            { method: "ols_fixed", ...line, intercept: 2.5, coef: "spearman" },
            { method: "tls", ...line, band: "confidence" },
          ].map(smoothingText);
        }""",
        LINE,
    )
    assert texts == [
        "GCV smoothing spline",
        "csaps, p = auto",
        "lowess, frac = 2/3",
        "Line (least squares), Pearson r, Prediction band 95%",
        "Line (least squares, intercept = 2.5), Spearman ρ",
        "Line (orthogonal regression), Pearson r",
    ]


def test_the_request_takes_only_the_methods_own_settings(js_page: Page) -> None:
    """The request's `smooth` has the method and its own settings: never the band, the intercept only through a fixed one."""
    found = js_page.evaluate(
        """async (line) => {
          const { smoothRequest } = await import("/static/js/smoothmenu.js");
          const band = { ...line, band: "prediction", intercept: 3 };
          return [
            { method: "gcv", ...band },
            { method: "csaps", p: 0.9, ...band },
            { method: "lowess", frac: 0.3, ...band },
            { method: "ols", ...band },
            { method: "ols_fixed", ...band, coef: "spearman" },
            { method: "tls", ...band },
          ].map(smoothRequest);
        }""",
        LINE,
    )
    assert found == [
        {"method": "gcv"},
        {"method": "csaps", "p": 0.9},
        {"method": "lowess", "frac": 0.3},
        {"method": "ols", "coef": "pearson"},
        {"method": "ols_fixed", "intercept": 3, "coef": "spearman"},
        {"method": "tls", "coef": "pearson"},
    ]


def test_the_intercept_takes_finite_numbers(js_page: Page) -> None:
    """The intercept is any finite number the axis dialog reads; blanks, letters and an infinite one are refused."""
    good = {"0": 0, " -2.5 ": -2.5, "1e3": 1000}
    wrong = ["", "abc", "1e400", "Infinity", "1,5"]
    found = js_page.evaluate(
        """async (texts) => {
          const { parseIntercept } = await import("/static/js/smoothmenu.js");
          return texts.map(parseIntercept);
        }""",
        [*good, *wrong],
    )
    assert found == list(good.values()) + [None] * len(wrong)


def _open(page: Page, smoothing: dict) -> None:
    """Open the menu with `smoothing`; `window.picked` gets each smoothing passed to `onPick`."""
    page.evaluate(
        """async (smoothing) => {
          const { openSmoothMenu } = await import("/static/js/smoothmenu.js");
          window.picked = [];
          openSmoothMenu({ clientX: 10, clientY: 10 }, smoothing, (s) => window.picked.push(s));
        }""",
        smoothing,
    )


@pytest.mark.parametrize(
    ("method", "headings"),
    [
        ("gcv", []),
        ("lowess", []),
        ("ols", ["Correlation coefficient", "Band"]),
        ("ols_fixed", ["Correlation coefficient", "Band", "Intercept"]),
        ("tls", ["Correlation coefficient"]),
    ],
)
def test_the_sections_of_a_straight_line_show_only_for_it(js_page: Page, method: str, headings: list[str]) -> None:
    """The coefficient shows for the straight lines, the band for least squares, the intercept for a fixed one; the other methods' items stay."""
    _open(js_page, {"method": method, "p": None, "frac": 2 / 3, **LINE})
    menu = js_page.locator(".scale-menu")
    expect(menu.locator(".scale-menu-heading")).to_have_text(
        ["Smoothing method", "csaps p (x scaled to 0–1)", "lowess frac (share of rows used)", *headings]
    )
    if headings:
        expect(menu.locator(".scale-menu-item.checked")).to_have_text(
            [{"ols": "Line (least squares)", "ols_fixed": "Line (least squares, fixed intercept)", "tls": "Line (orthogonal regression)"}[method], "Pearson r"]
            + (["None"] if "Band" in headings else [])
        )


def test_a_method_keeps_the_line_settings_and_the_items_pick_them(js_page: Page) -> None:
    """Another method keeps the coefficient, band and intercept; the coefficient and the band are picked with the rest kept."""
    settings = {**LINE, "coef": "spearman", "band": "confidence", "intercept": 4}
    # The checked band picks nothing.
    _open(js_page, {"method": "ols", **settings})
    js_page.locator(".scale-menu").get_by_text("Confidence band 95%", exact=True).click()
    assert js_page.evaluate("window.picked") == []
    # Each `_open` starts a new list: gather the picks one by one.
    picks = []
    for text, method in [("Line (least squares, fixed intercept)", "gcv"), ("Pearson r", "ols"), ("Prediction band 95%", "ols")]:
        _open(js_page, {"method": method, **settings})
        js_page.locator(".scale-menu").get_by_text(text, exact=True).click()
        picks += js_page.evaluate("window.picked")
    assert picks == [
        {"method": "ols_fixed", **settings},
        {"method": "ols", **settings, "coef": "pearson"},
        {"method": "ols", **settings, "band": "prediction"},
    ]


def test_the_intercept_is_applied_by_enter_or_the_button(js_page: Page) -> None:
    """Enter (not the one of a conversion) or Apply picks the intercept typed; the same one picks nothing."""
    smoothing = {"method": "ols_fixed", **LINE}
    _open(js_page, smoothing)
    field = js_page.get_by_label("Intercept", exact=True)
    expect(field).to_have_value("0")
    field.fill("-2.5")
    press_conversion_enters(field)
    assert js_page.evaluate("window.picked") == []
    press_plain_enter(field)
    expect(js_page.locator(".scale-menu")).to_have_count(0)
    assert js_page.evaluate("window.picked") == [{**smoothing, "intercept": -2.5}]
    _open(js_page, smoothing)
    js_page.get_by_role("button", name="Apply").click()
    expect(js_page.locator(".scale-menu")).to_have_count(0)
    assert js_page.evaluate("window.picked") == []


@pytest.mark.parametrize("text", ["", "abc", "1e400"])
def test_a_wrong_intercept_shows_the_reason_and_picks_nothing(js_page: Page, text: str) -> None:
    """A text that is no finite number keeps the menu open with the reason beside the field; Escape then drops the draft."""
    _open(js_page, {"method": "ols_fixed", **LINE})
    js_page.get_by_label("Intercept", exact=True).fill(text)
    js_page.get_by_role("button", name="Apply").click()
    expect(js_page.locator(".scale-menu-count-error")).to_have_text("Enter a number")
    js_page.keyboard.press("Escape")
    expect(js_page.locator(".scale-menu")).to_have_count(0)
    assert js_page.evaluate("window.picked") == []
