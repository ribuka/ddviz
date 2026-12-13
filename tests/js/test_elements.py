"""JS: elements.js, the element icons, in a figure of X alone (Issue #460): the histograms alone, the elements chosen kept."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# What each placement lets the graph have, as app.js asks `ElementBar.allow`:
# a numeric X and Y, and a numeric X alone.
BOTH = {"line": True, "box": False, "smooth": True, "hist": True, "bar": False}
X_ALONE = {"line": False, "box": False, "smooth": False, "hist": True, "bar": False}


def _bar(page: Page) -> None:
    """Make an `ElementBar` of a numeric X and Y with the points and the smoothing lines chosen; `window.sent` gets what `onChange` gets, `window.menus` the right clicks that open the histograms' menu and `window.barMenus` those that open the bar charts'."""
    page.evaluate(
        """async (both) => {
          const { ElementBar } = await import("/static/js/elements.js");
          document.body.innerHTML = '<div id="elements"></div>';
          window.sent = [];
          window.menus = 0;
          window.barMenus = 0;
          const none = () => {};
          window.bar = new ElementBar(
            document.getElementById("elements"),
            (elements) => window.sent.push(elements),
            none,
            none,
            none,
            () => { window.menus += 1; },
            () => { window.barMenus += 1; },
          );
          window.bar.setHistogram({ axis: "y", bins: 10, stat: "ratio", front: "points", kind: "hist", multiple: "layer" });
          window.bar.allow(both);
          window.bar.toggle({ name: "smooth", drawn: true });
          window.sent = [];
        }""",
        BOTH,
    )


def _icons(page: Page) -> dict:
    """Return each icon's pressed state, whether it is disabled, and its title."""
    return page.evaluate(
        """() => Object.fromEntries([...document.querySelectorAll("#elements .element")].map((b) => [
          b.dataset.element,
          { on: b.getAttribute("aria-pressed") === "true", disabled: b.disabled, title: b.title },
        ]))"""
    )


def test_x_alone_draws_the_histograms_and_keeps_the_elements_chosen(js_page: Page) -> None:
    """X alone sends the histograms alone; a Y column again sends the elements chosen before, the histograms still off."""
    _bar(js_page)
    changed = js_page.evaluate("(allowed) => window.bar.allow(allowed, true)", X_ALONE)
    assert changed is True
    assert js_page.evaluate("window.sent") == [["hist"]]
    assert js_page.evaluate("window.bar.state()") == {
        "chosen": ["points", "smooth"],
        "blocked": ["box", "bar", "line", "smooth"],
        "histOnly": True,
    }
    # The same placement again sends nothing.
    assert js_page.evaluate("(allowed) => window.bar.allow(allowed, true)", X_ALONE) is False
    changed = js_page.evaluate("(allowed) => window.bar.allow(allowed)", BOTH)
    assert changed is True
    assert js_page.evaluate("window.sent") == [["hist"], ["points", "smooth"]]
    assert js_page.evaluate("window.bar.settings()") == {"chosen": ["points", "smooth"], "blocked": ["bar", "box"]}


def test_the_histograms_icon_stays_pressed_and_the_others_cannot_be_pressed(js_page: Page) -> None:
    """In a figure of X alone the histograms' icon shows pressed and cannot be turned off, but opens its menu; the others are disabled with what they need."""
    _bar(js_page)
    js_page.evaluate("(allowed) => window.bar.allow(allowed, true)", X_ALONE)
    icons = _icons(js_page)
    assert {name: icon["on"] for name, icon in icons.items()} == {
        "points": False,
        "line": False,
        "box": False,
        "smooth": False,
        "hist": True,
        "bar": False,
    }
    assert {name: icon["disabled"] for name, icon in icons.items()} == {
        "points": True,
        "line": True,
        "box": True,
        "smooth": True,
        "hist": False,
        "bar": True,
    }
    assert icons["hist"]["title"] == "Histogram (10 bins, ratio) (cannot remove: nothing else to draw). Right-click to choose the type, stacking, and height"
    assert icons["points"]["title"] == "Points (Place a column on Y to draw)"
    assert icons["smooth"]["title"] == "Smoothing line (Place numeric columns on X and Y to draw)"
    js_page.locator('[data-element="hist"]').click()
    js_page.locator('[data-element="smooth"]').click(force=True)
    assert js_page.evaluate("window.sent") == [["hist"]]
    js_page.locator('[data-element="hist"]').click(button="right")
    assert js_page.evaluate("window.menus") == 1


def test_a_state_restored_tells_whether_x_is_alone(js_page: Page) -> None:
    """`restore` of a figure of X alone draws the histograms alone; the drawing settings' state (without `histOnly`) is of another graph."""
    _bar(js_page)
    elements = js_page.evaluate(
        """() => {
          window.bar.restore({ chosen: ["points"], blocked: ["box", "line", "smooth"], histOnly: true });
          const alone = window.bar.elements();
          window.bar.restore({ chosen: ["points"], blocked: ["box", "line", "smooth"] });
          return [alone, window.bar.elements()];
        }"""
    )
    assert elements == [["hist"], ["points"]]
    assert js_page.evaluate("window.sent") == []


def test_y_alone_cannot_have_the_histograms(js_page: Page) -> None:
    """Without an X column, the histograms' icon cannot be pressed and tells it needs one."""
    _bar(js_page)
    js_page.evaluate("() => window.bar.allow({ line: false, box: true, smooth: false, hist: false })")
    icon = _icons(js_page)["hist"]
    assert icon["disabled"] is True
    assert icon["title"] == "Histogram (Y, 10 bins, ratio) (Place a column on X to draw)"


# A categorical X and a numeric Y on a linear axis, then on a log one.
BANDS = {"line": True, "box": True, "smooth": False, "hist": True, "bar": True}
BANDS_LOG = {**BANDS, "bar": False}


def test_the_bar_charts_icon_names_its_statistic_and_opens_its_menu(js_page: Page) -> None:
    """The bar charts' icon is the last, named with its statistic, and opens its menu at a right click while it can be pressed (Issue #652)."""
    _bar(js_page)
    assert list(_icons(js_page)) == ["points", "line", "box", "smooth", "hist", "bar"]
    js_page.evaluate("() => window.bar.setBar({ stat: 'median', position: 'dodge', error: 'none' })")
    icon = _icons(js_page)["bar"]
    assert icon["disabled"] is True
    assert icon["title"] == (
        "Bar chart (Median) (Place a categorical column or nothing on X and a numeric or duration column on Y,"
        " on a linear axis, to draw)"
    )
    js_page.locator('[data-element="bar"]').dispatch_event("contextmenu")
    assert js_page.evaluate("window.barMenus") == 0
    js_page.evaluate("(allowed) => { window.bar.allow(allowed); window.sent = []; }", BANDS)
    js_page.locator('[data-element="bar"]').click()
    assert js_page.evaluate("window.sent") == [["points", "bar"]]
    assert _icons(js_page)["bar"]["title"] == "Bar chart (Median): click to remove. Right-click to choose the statistic, the bars of the series, and the error bars"
    js_page.locator('[data-element="bar"]').click(button="right")
    assert js_page.evaluate("window.barMenus") == 1


@pytest.mark.parametrize(
    ("bar", "text"),
    [
        ({"stat": "sum", "position": "dodge", "error": "none"}, "Sum"),
        ({"stat": "sum", "position": "stack", "error": "none"}, "Sum, Stacked"),
        ({"stat": "count", "position": "fill", "error": "none"}, "Count, Proportion"),
        ({"stat": "mean", "position": "dodge", "error": "ci95"}, "Mean, 95% confidence interval"),
        ({"stat": "mean", "position": "dodge", "error": "se"}, "Mean, Standard error"),
    ],
)
def test_the_bar_charts_icon_names_the_placement_of_stacked_bars(js_page: Page, bar: dict, text: str) -> None:
    """The bar charts' icon adds the placement of stacked bars (Issue #653) and the error bars (Issue #657) to the statistic, not that of bars side by side nor no error bars."""
    _bar(js_page)
    js_page.evaluate("([allowed, bar]) => { window.bar.allow(allowed); window.bar.setBar(bar); }", [BANDS, bar])
    assert _icons(js_page)["bar"]["title"] == (
        f"Bar chart ({text}): click to add. Right-click to choose the statistic, the bars of the series, and the error bars"
    )


def test_a_log_y_turns_the_bars_off_and_a_linear_one_lets_them_be_pressed(js_page: Page) -> None:
    """A Y on a log axis blocks the bar charts and turns them off, the points on when nothing else is left; a linear Y lets them be pressed again, still off (Issue #652)."""
    _bar(js_page)
    js_page.evaluate(
        """(allowed) => {
          window.bar.allow(allowed);
          window.bar.restore({ chosen: ["bar"], blocked: [] });
          window.sent = [];
        }""",
        BANDS,
    )
    assert js_page.evaluate("(allowed) => window.bar.allow(allowed)", BANDS_LOG) is True
    state = js_page.evaluate("window.bar.state()")
    assert "bar" in state["blocked"]
    assert state["chosen"] == ["points"]
    assert js_page.evaluate("window.sent") == [["points"]]
    assert _icons(js_page)["bar"]["disabled"] is True
    assert js_page.evaluate("(allowed) => window.bar.allow(allowed)", BANDS) is False
    icon = _icons(js_page)["bar"]
    assert (icon["disabled"], icon["on"]) == (False, False)
