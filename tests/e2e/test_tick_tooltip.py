"""E2E: a tick label of a categorical axis cut with "…" shows its level's whole text as a tooltip."""

from __future__ import annotations

import re
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.test_scatter import (
    SCROLL_AND_SETTLE,
    SETTLED,
    place,
    wait_apart,
    wait_idle,
    watch_errors,
)
from tests.waits import nothing_happens_within

pytestmark = pytest.mark.e2e

ROWS = 600
SHORT = "a"
# Long levels told apart by their first character, which a cut label keeps.
LONG = [f"{k}_long_level_" + "x" * 70 for k in range(1, 5)]
LEVELS = [SHORT, *LONG]

# The tick labels of `role` shown: plotly's of a grid that fits (the text of
# each ``<role><n>tick`` group), or the strip's of one that scrolls, with the
# middle of their boxes, of those whose middle is in sight (in the figure,
# or in the strip).
LABELS = r"""(role) => {
  const gd = document.getElementById("plot");
  const side = role === "x" ? "bottom" : "left";
  const strip = document.querySelector(`.sticky-labels:not([hidden]) .sticky-strip.${side}`);
  const pattern = new RegExp(`^${role}\\d*tick$`);
  const els = strip
    ? [...strip.querySelectorAll(`.tick.${role}`)]
    : [...gd.querySelectorAll("g > text")].filter((t) => pattern.test(t.parentNode.getAttribute("class")));
  const edge = (strip ?? gd).getBoundingClientRect();
  return els
    .map((e) => {
      const r = e.getBoundingClientRect();
      return { text: e.textContent, x: (r.left + r.right) / 2, y: (r.top + r.bottom) / 2, width: r.width };
    })
    .filter((l) => l.width > 0 && edge.left <= l.x && l.x <= edge.right && edge.top <= l.y && l.y <= edge.bottom);
}"""
# The middle of the first panel's plot area, in client coordinates.
PANEL_MIDDLE = """() => {
  const gd = document.getElementById("plot");
  const f = gd._fullLayout;
  const r = gd.getBoundingClientRect();
  return { x: r.left + f.xaxis._offset + f.xaxis._length / 2, y: r.top + f.yaxis._offset + f.yaxis._length / 2 };
}"""


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Write numbers, two columns of long and short levels, and 12 facets (overrides the shared data)."""
    path = tmp_path / "ticks.parquet"
    n = list(range(ROWS))
    pl.DataFrame(
        {
            "n": n,
            "v": [(i * 37) % 101 for i in n],
            "name": [LEVELS[i % 5] for i in n],
            "other": [LEVELS[(i // 5) % 5] for i in n],
            "g": [f"g{i % 12:02d}" for i in n],
        }
    ).write_parquet(path)
    return path


def settle(page: Page) -> None:
    """Wait until nothing is aggregated and the status shows the result."""
    wait_idle(page)
    page.wait_for_function(SETTLED)


def labels(page: Page, role: str) -> list[dict]:
    """Return the tick labels of `role` in sight, with the middle of each."""
    return page.evaluate(LABELS, role)


def level_of(text: str) -> str:
    """Return the level a label (whole or cut) shows."""
    return next(level for level in LEVELS if level == text or level[0] == text[0])


def cut_label(page: Page, role: str) -> dict:
    """Return a label of `role` in sight cut with "…"."""
    found = [label for label in labels(page, role) if label["text"].endswith("…")]
    assert found, labels(page, role)
    return found[len(found) // 2]


def assert_whole_on(page: Page, label: dict) -> None:
    """Move onto a cut label and check that the tooltip shows its level whole."""
    page.mouse.move(label["x"], label["y"])
    tip = page.locator("#tick-tip")
    expect(tip).to_be_visible()
    assert tip.text_content() == level_of(label["text"])
    assert tip.text_content() != label["text"]


def test_a_cut_label_of_a_grid_that_fits_shows_its_whole_text(app_page: Page) -> None:
    """On a categorical y, a cut label shows its level whole and hides off it; a whole label shows none; the menu and the dialog open as before."""
    page = app_page
    errors = watch_errors(page)
    page.set_viewport_size({"width": 1200, "height": 800})
    place(page, "n", "x")
    place(page, "name", "y")
    settle(page)
    tip = page.locator("#tick-tip")
    expect(tip).to_be_hidden()

    label = cut_label(page, "y")
    assert_whole_on(page, label)
    middle = page.evaluate(PANEL_MIDDLE)
    page.mouse.move(middle["x"], middle["y"])
    expect(tip).to_be_hidden()

    short = next(label for label in labels(page, "y") if label["text"] == SHORT)
    page.mouse.move(short["x"], short["y"])
    nothing_happens_within(page, 100)
    expect(tip).to_be_hidden()

    # A press hides the tooltip; the axis's menu opens from the label.
    assert_whole_on(page, label)
    page.mouse.click(label["x"], label["y"], button="right")
    menu = page.locator(".axis-menu")
    expect(menu.locator(".scale-menu-heading")).to_have_text("Y axis: name")
    expect(tip).to_be_hidden()
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)

    # The double click opens the dialog with the angle alone.
    page.mouse.move(middle["x"], middle["y"])
    assert_whole_on(page, label)
    wait_apart(page)
    page.mouse.dblclick(label["x"], label["y"])
    dialog = page.locator("dialog.axis-dialog")
    expect(dialog).to_be_visible()
    expect(dialog.locator("h2")).to_have_text("Y axis: name")
    expect(tip).to_be_hidden()
    controls = dialog.locator(".axis-dialog-section").locator("input, select, button")
    enabled = controls.evaluate_all(
        "(els) => els.filter((e) => !e.disabled).map((e) => e.name)"
    )
    assert enabled == ["angle"]
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_have_count(0)
    assert not errors


def test_a_cut_label_of_a_categorical_x_shows_its_whole_text(app_page: Page) -> None:
    """On a categorical x, a cut label shows its level whole and hides when the pointer leaves the plot."""
    page = app_page
    errors = watch_errors(page)
    page.set_viewport_size({"width": 1200, "height": 800})
    place(page, "name", "x")
    place(page, "v", "y")
    settle(page)
    assert_whole_on(page, cut_label(page, "x"))
    page.mouse.move(1, 1)
    expect(page.locator("#tick-tip")).to_be_hidden()
    assert not errors


def test_the_strips_of_a_scrolled_grid_show_the_whole_text(app_page: Page) -> None:
    """Scrolled, the cut labels of the left and bottom strips show their levels whole; a scroll hides the tooltip."""
    page = app_page
    errors = watch_errors(page)
    page.set_viewport_size({"width": 900, "height": 700})
    place(page, "other", "x")
    place(page, "name", "y")
    place(page, "g", "col")
    settle(page)
    expect(page.locator("#stage")).to_have_class(re.compile(r"\bscrolls\b"))
    scroller = page.locator("#scroller")
    scroller.evaluate(SCROLL_AND_SETTLE, 600)
    assert scroller.evaluate("(s) => s.scrollLeft") > 0
    for role in ["y", "x"]:
        assert_whole_on(page, cut_label(page, role))
    scroller.evaluate(SCROLL_AND_SETTLE, 300)
    expect(page.locator("#tick-tip")).to_be_hidden()
    assert not errors
