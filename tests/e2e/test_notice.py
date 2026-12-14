"""E2E: an error in the status bar has its icon and a toast at the top right."""

from __future__ import annotations

import json

import pytest
from playwright.sync_api import Locator, Page, Route, expect

from tests.e2e.test_scatter import place

pytestmark = pytest.mark.e2e


def fail(route: Route) -> None:
    """Answer a plot request as a failed task does (FastAPI's error body)."""
    route.fulfill(
        status=500,
        content_type="application/json",
        body=json.dumps({"detail": "集約に失敗した"}),
    )


def drop(page: Page, column: str, role: str) -> None:
    """Drag a column onto a role's zone, without waiting for the chip: a failed plot takes it back."""
    source = page.locator("#columns .column").filter(
        has=page.get_by_text(column, exact=True)
    )
    source.drag_to(page.locator(f'.zone[data-role="{role}"]'))


def test_an_error_shows_its_icon_and_a_toast(app_page: Page) -> None:
    """A failed plot marks the status as an error and opens a toast, and takes its drop back; the next plot clears the mark."""
    page = app_page
    page.route("**/api/plot", fail)
    # X alone draws its histograms (Issue #460): its plot is the first.
    drop(page, "x", "x")

    status = page.locator("#status")
    expect(status).to_have_text("Error: 集約に失敗した")
    expect(status).to_have_class("notice-error")
    # The first plot failed: back to the graph before the drop, without a figure.
    expect(page.locator('.zone[data-role="x"] .chip')).to_have_count(0)
    expect(page.locator("#empty")).to_be_visible()
    icon = status.evaluate("e => getComputedStyle(e, '::before').content")
    assert "!" in icon

    toast = page.locator("#toasts .toast")
    expect(toast).to_have_count(1)  # the same error again replaces its toast
    expect(toast).to_have_text("Error: 集約に失敗した×")
    expect(toast).to_have_attribute("role", "alert")
    box = toast.bounding_box()
    viewport = page.viewport_size
    assert box is not None and viewport is not None
    assert box["y"] < 50
    assert box["x"] + box["width"] > viewport["width"] - 50

    toast.get_by_role("button", name="Close").click()
    expect(toast).to_have_count(0)

    page.unroute("**/api/plot")
    place(page, "x", "x")
    expect(status).not_to_have_class("notice-error")
    expect(page.locator("#toasts .toast")).to_have_count(0)


def show_error(page: Page) -> None:
    """Fail a plot so that an error toast opens."""
    page.route("**/api/plot", fail)
    drop(page, "x", "x")
    expect(page.locator("#toasts .toast")).to_have_count(1)


def test_a_toast_waits_while_hovered(app_page: Page) -> None:
    """The toast's 10 s stop while the pointer is on it, and go on with the time left."""
    page = app_page
    page.clock.install()
    show_error(page)
    toast = page.locator("#toasts .toast")

    toast.hover()
    page.clock.run_for(15000)
    expect(toast).to_have_count(1)

    page.mouse.move(5, 300)
    page.clock.run_for(5000)
    expect(toast).to_have_count(1)
    page.clock.run_for(6000)
    expect(toast).to_have_count(0)


# Takes what the page writes to the clipboard as text into `window.copied`
# (the OS's clipboard is not read: tests may run side by side).
CAPTURE = """() => {
  window.copied = [];
  navigator.clipboard.writeText = async (text) => {
    window.copied.push(text);
  };
}"""


def opacity(locator: Locator) -> float:
    """Return the computed opacity of an element."""
    return float(locator.evaluate("e => getComputedStyle(e).opacity"))


def test_the_copy_button_copies_the_whole_error(app_page: Page) -> None:
    """The copy button sits at the top right of the error's toast, left of its close button, faint until hovered; a click writes the toast's whole text and shows a ✓ (Issue #725)."""
    page = app_page
    page.evaluate(CAPTURE)
    show_error(page)
    toast = page.locator("#toasts .toast")
    copy = toast.get_by_role("button", name="Copy")
    close = toast.get_by_role("button", name="Close")
    expect(copy).to_be_visible()
    box, copy_box, close_box = toast.bounding_box(), copy.bounding_box(), close.bounding_box()
    assert box is not None and copy_box is not None and close_box is not None
    assert copy_box["x"] + copy_box["width"] <= close_box["x"]
    assert close_box["x"] - (copy_box["x"] + copy_box["width"]) < 16
    assert copy_box["y"] - box["y"] < 16
    assert copy_box["x"] > box["x"] + box["width"] / 2

    page.mouse.move(5, 300)
    faint = opacity(copy)
    copy.hover()
    assert opacity(copy) > faint

    copy.click()
    expect(copy.locator(".toast-copy-mark")).to_have_text("✓")
    assert page.evaluate("() => window.copied") == ["Error: 集約に失敗した"]
    expect(toast).to_have_count(1)


MOVES = """async () => {
  const { Toasts } = await import("/static/js/notice.js");
  const toasts = new Toasts(document.getElementById("toasts"));
  toasts.show("a");
  const toast = document.querySelector("#toasts .toast");
  const transitions = () => toast.getAnimations().map(a => a.transitionProperty).sort();
  const entering = transitions();
  for (const animation of toast.getAnimations()) animation.finish();
  toast.querySelector(".toast-close").click();
  return [entering, transitions()];
}"""


def test_a_toast_moves_only_without_reduced_motion(app_page: Page) -> None:
    """Toasts slide in and out, but only fade when the OS turns animation effects off."""
    page = app_page
    for motion, expected in [
        ("no-preference", ["opacity", "transform"]),
        ("reduce", ["opacity"]),
    ]:
        page.emulate_media(reduced_motion=motion)  # type: ignore[arg-type]
        entering, leaving = page.evaluate(MOVES)
        assert entering == expected, motion
        assert leaving == expected, motion
        expect(page.locator("#toasts .toast")).to_have_count(0)


# Shows the desktop window's toast of a save alone, lets it come in, and returns
# the gaps of the toast to the page's right edge and to what is above it: the
# title bar's bottom in the window, the page's top in a browser.
GAPS = """() => {
  document.getElementById("toasts").replaceChildren();
  window.ddvizSaved({ saved: "a.csv" });
  const toast = document.querySelector("#toasts .toast");
  for (const animation of toast.getAnimations()) animation.finish();
  const box = toast.getBoundingClientRect();
  const bar = document.getElementById("titlebar");
  const above = bar && getComputedStyle(bar).display !== "none" ? bar.getBoundingClientRect().bottom : 0;
  return [document.documentElement.clientWidth - box.right, box.top - above];
}"""


def test_a_toast_is_12_px_from_the_top_right_in_a_browser(app_page: Page) -> None:
    """In a browser (`--port`), the toast is 12 CSS px from the page's top and right."""
    page = app_page
    expect(page.locator("#titlebar")).to_have_count(0)
    right, top = page.evaluate(GAPS)
    assert right == pytest.approx(12, abs=0.5)
    assert top == pytest.approx(12, abs=0.5)
    expect(page.locator("#toasts .toast")).to_have_text("Saved to Downloads (a.csv)×")


@pytest.mark.parametrize("desktop", [True])
def test_a_toast_is_12_px_below_the_title_bar_in_the_window(app_page: Page) -> None:
    """In the window, the toast is 12 CSS px below the title bar, also when the row's height changes (maximized, another scale)."""
    page = app_page
    bar = page.locator("#titlebar")
    expect(bar).to_be_visible()
    for row in [30, 45, 22]:
        page.evaluate(
            "(row) => { window.ddvizCaption = [138, row]; window.ddvizCaptionChanged(); }", row
        )
        assert bar.evaluate("e => e.getBoundingClientRect().height") == pytest.approx(row)
        right, top = page.evaluate(GAPS)
        assert right == pytest.approx(12, abs=0.5), row
        assert top == pytest.approx(12, abs=0.5), row
