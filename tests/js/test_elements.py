"""JS: elements.js, the element icons, in a figure of X alone (Issue #460): the histograms alone, the elements chosen kept."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# What each placement lets the graph have, as app.js asks `ElementBar.allow`:
# a numeric X and Y, and a numeric X alone.
BOTH = {"line": True, "box": False, "smooth": True, "hist": True}
X_ALONE = {"line": False, "box": False, "smooth": False, "hist": True}


def _bar(page: Page) -> None:
    """Make an `ElementBar` of a numeric X and Y with the points and the smoothing lines chosen; `window.sent` gets what `onChange` gets and `window.menus` the right clicks that open the histograms' menu."""
    page.evaluate(
        """async (both) => {
          const { ElementBar } = await import("/static/js/elements.js");
          document.body.innerHTML = '<div id="elements"></div>';
          window.sent = [];
          window.menus = 0;
          const none = () => {};
          window.bar = new ElementBar(
            document.getElementById("elements"),
            (elements) => window.sent.push(elements),
            none,
            none,
            none,
            () => { window.menus += 1; },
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
        "blocked": ["box", "line", "smooth"],
        "histOnly": True,
    }
    # The same placement again sends nothing.
    assert js_page.evaluate("(allowed) => window.bar.allow(allowed, true)", X_ALONE) is False
    changed = js_page.evaluate("(allowed) => window.bar.allow(allowed)", BOTH)
    assert changed is True
    assert js_page.evaluate("window.sent") == [["hist"], ["points", "smooth"]]
    assert js_page.evaluate("window.bar.settings()") == {"chosen": ["points", "smooth"], "blocked": ["box"]}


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
    }
    assert {name: icon["disabled"] for name, icon in icons.items()} == {
        "points": True,
        "line": True,
        "box": True,
        "smooth": True,
        "hist": False,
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
