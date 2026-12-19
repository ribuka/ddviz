"""E2E: the edges of the left and bottom margins drag to set the room of the tick labels, which cuts the labels of a categorical axis."""

from __future__ import annotations

import re
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.test_axis_tick_angle import set_angle
from tests.e2e.test_scatter import (
    SCROLL_AND_SETTLE,
    SETTLED,
    drop_at,
    place,
    wait_apart,
    wait_idle,
    watch_errors,
)
from tests.waits import nothing_happens_within

pytestmark = pytest.mark.e2e

ROWS = 600
FULL = "document.getElementById('plot')._fullLayout"
# The requests that aggregate a result.
AGGREGATING = re.compile(r"/api/(plot|view|overview)\b")
# Longer than the wait of a new size before it is aggregated (`RESIZE_SETTLE_MS`).
HOLD_MS = 500
# Long levels told apart by their first character, which a cut label keeps.
LONG = [f"{k}_long_level_" + "x" * 50 for k in range(5)]
# Twenty long levels: their bands are narrower than a label of 90° may be long.
MANY = [f"{k:02d}_long_level_" + "x" * 50 for k in range(20)]

# The tick labels of `role` shown: plotly's of a grid that fits (the text of
# each ``<role><n>tick`` group), or the strip's of one that scrolls, with
# their boxes and the box of the figure (or of the strip) they must stay in.
LABELS = r"""(role) => {
  const gd = document.getElementById("plot");
  const side = role === "x" ? "bottom" : "left";
  const strip = document.querySelector(`.sticky-labels:not([hidden]) .sticky-strip.${side}`);
  const pattern = new RegExp(`^${role}\\d*tick$`);
  const els = strip
    ? [...strip.querySelectorAll(`.tick.${role}`)]
    : [...gd.querySelectorAll("g > text")].filter((t) => pattern.test(t.parentNode.getAttribute("class")));
  const r = (strip ?? gd).getBoundingClientRect();
  const edge = strip ? r : { left: r.left, right: r.left + gd._fullLayout.width, top: r.top, bottom: r.top + gd._fullLayout.height };
  return {
    edge: { left: edge.left, right: edge.right, top: edge.top, bottom: edge.bottom, width: r.width },
    labels: els
      .map((e) => {
        const b = e.getBoundingClientRect();
        return { text: e.textContent, left: b.left, right: b.right, top: b.top, bottom: b.bottom };
      })
      .filter((l) => l.right > l.left),
  };
}"""


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Write numbers, repayments of about 94,000 to 106,000, three columns of long levels and 12 facets (overrides the shared data)."""
    path = tmp_path / "labels.parquet"
    n = list(range(ROWS))
    pl.DataFrame(
        {
            "n": n,
            "v": [(i * 37) % 101 for i in n],
            "pay": [94_000 + (i * 7919) % 12_000 for i in n],
            "name": [LONG[i % 5] for i in n],
            "other": [LONG[(i // 5) % 5] for i in n],
            "many": [MANY[i % 20] for i in n],
            "g": [f"g{i % 12:02d}" for i in n],
        }
    ).write_parquet(path)
    return path


def settle(page: Page) -> None:
    """Wait until nothing is aggregated, the status shows the result and the margins stay."""
    for _ in range(20):
        wait_idle(page)
        page.wait_for_function(SETTLED)
        before = margins(page)
        nothing_happens_within(page, 200)
        wait_idle(page)
        page.wait_for_function(SETTLED)
        if margins(page) == before:
            return
    raise AssertionError("the margins did not settle")


def margins(page: Page) -> dict:
    """Return the figure's left and bottom margins."""
    return page.evaluate(f"() => {{ const f = {FULL}; return {{ l: f.margin.l, b: f.margin.b }}; }}")


def labels(page: Page, role: str) -> dict:
    """Return the tick labels of `role` shown, with the box they must stay in."""
    return page.evaluate(LABELS, role)


def record(page: Page) -> list[str]:
    """Record the URLs of the requests that aggregate a result from now on."""
    urls: list[str] = []
    page.on(
        "request",
        lambda request: AGGREGATING.search(request.url) and urls.append(request.url),
    )
    return urls


def middle(box: dict) -> tuple[float, float]:
    """Return the middle of a box."""
    return box["x"] + box["width"] / 2, box["y"] + box["height"] / 2


def drag_edge(page: Page, side: str, dx: float, dy: float, urls: list[str] | None = None) -> None:
    """Drag the edge of the `side` margin by (dx, dy) from its middle; with `urls`, check that the drag asks for nothing before the release."""
    edge = page.locator(f".margin-handle.{side}")
    expect(edge).to_be_visible()
    x, y = middle(edge.bounding_box())
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=10)
    expect(page.locator(f".margin-guide.{side}")).to_be_visible()
    if urls is not None:
        nothing_happens_within(page, HOLD_MS)
        assert urls == []
    page.mouse.up()
    expect(page.locator(".margin-guide")).to_be_hidden()


def longest(found: dict) -> int:
    """Return the length of the longest label text."""
    return max(len(label["text"]) for label in found["labels"])


def level_of(text: str) -> str:
    """Return the level a label (whole or cut) shows."""
    return next(level for level in LONG if level == text or level[0] == text[0])


def test_the_left_edge_widens_the_y_labels_and_stays(app_page: Page) -> None:
    """Dragged 200 pixels right, the left margin is 250 with longer y labels, aggregated once on release; a cut label shows its whole text; a zoom and a new X keep the margin."""
    page = app_page
    errors = watch_errors(page)
    page.set_viewport_size({"width": 1200, "height": 900})
    place(page, "n", "x")
    place(page, "name", "y")
    settle(page)
    assert margins(page)["l"] == 50
    before = labels(page, "y")
    urls = record(page)

    drag_edge(page, "left", 200, 0, urls)
    page.wait_for_function(f"() => Math.abs({FULL}.margin.l - 250) <= 1")
    settle(page)
    assert len(urls) == 1, urls
    shown = labels(page, "y")
    assert longest(shown) > longest(before)
    for label in shown["labels"]:
        assert label["left"] >= shown["edge"]["left"] + 2 - 0.5, label
        assert label["right"] - label["left"] <= 250 - 6 + 1, label

    # A label still cut shows its level whole (#494).
    cut = next(label for label in shown["labels"] if label["text"].endswith("…"))
    page.mouse.move((cut["left"] + cut["right"]) / 2, (cut["top"] + cut["bottom"]) / 2)
    tip = page.locator("#tick-tip")
    expect(tip).to_be_visible()
    assert tip.text_content() == level_of(cut["text"])

    # A zoom keeps the margin set by hand.
    page.evaluate("Plotly.relayout('plot', {'xaxis.range': [100, 300]})")
    settle(page)
    assert abs(margins(page)["l"] - 250) <= 1
    # So does a new X column.
    place(page, "v", "x")
    settle(page)
    assert abs(margins(page)["l"] - 250) <= 1
    assert not errors


def test_a_margin_set_during_a_zoom_stays_back_at_the_overview(app_page: Page) -> None:
    """The left margin dragged to 250 during a zoom stays 250 when Reset axes goes back to the overview drawn at 50."""
    page = app_page
    errors = watch_errors(page)
    page.set_viewport_size({"width": 1200, "height": 900})
    place(page, "n", "x")
    place(page, "name", "y")
    settle(page)
    page.evaluate("Plotly.relayout('plot', {'xaxis.range': [100, 300]})")
    settle(page)
    assert margins(page)["l"] == 50
    drag_edge(page, "left", 200, 0)
    page.wait_for_function(f"() => Math.abs({FULL}.margin.l - 250) <= 1")
    settle(page)
    page.evaluate("Plotly.relayout('plot', {'xaxis.autorange': true, 'yaxis.autorange': true})")
    settle(page)
    assert abs(margins(page)["l"] - 250) <= 1
    shown = labels(page, "y")
    assert max(label["right"] - label["left"] for label in shown["labels"]) > 44 + 1
    assert not errors


def test_the_left_edge_stops_at_numeric_labels_and_a_double_click_resets_it(
    app_page: Page,
) -> None:
    """Beside a numeric Y the left margin drags no narrower than its labels need; a double click on the edge measures it again: 50 for the categorical Y alone, its labels cut to 44 pixels."""
    page = app_page
    errors = watch_errors(page)
    page.set_viewport_size({"width": 1200, "height": 900})
    place(page, "n", "x")
    place(page, "pay", "y")
    settle(page)
    numeric = margins(page)["l"]
    zone = page.locator('.zone[data-role="y"]').bounding_box()
    drop_at(page, "name", "y", zone["width"] / 2, zone["height"] * 0.95)
    settle(page)
    assert margins(page)["l"] == numeric

    drag_edge(page, "left", 200, 0)
    page.wait_for_function(f"() => {FULL}.margin.l > {numeric} + 100")
    settle(page)
    drag_edge(page, "left", -400, 0)
    page.wait_for_function(f"() => {FULL}.margin.l === {numeric}")
    settle(page)
    shown = labels(page, "y")
    for label in shown["labels"]:
        if re.fullmatch(r"[\d,.k]+", label["text"]):
            assert label["left"] >= shown["edge"]["left"] + 2 - 0.5, label

    edge = page.locator(".margin-handle.left")
    wait_apart(page)
    edge.dblclick()
    page.locator('.zone[data-role="y"] .chip-remove').first.click()
    page.wait_for_function(f"() => {FULL}.margin.l === 50")
    settle(page)
    shown = labels(page, "y")
    assert shown["labels"]
    for label in shown["labels"]:
        assert label["right"] - label["left"] <= 44 + 1, label
    assert not errors


def test_the_bottom_edge_lengthens_x_labels_at_90(app_page: Page) -> None:
    """Long levels on X at 90°, below a bottom margin dragged to 250 pixels, are longer than at 90° alone and end inside the figure."""
    page = app_page
    errors = watch_errors(page)
    page.set_viewport_size({"width": 1200, "height": 900})
    place(page, "many", "x")
    place(page, "v", "y")
    settle(page)
    set_angle(page, "x", "90")
    page.wait_for_function("() => document.getElementById('plot').layout.xaxis.tickangle === 90")
    settle(page)
    before = labels(page, "x")
    bottom = margins(page)["b"]

    drag_edge(page, "bottom", 0, -(250 - bottom))
    page.wait_for_function(f"() => Math.abs({FULL}.margin.b - 250) <= 1")
    settle(page)
    shown = labels(page, "x")
    assert longest(shown) > longest(before)
    for label in shown["labels"]:
        assert label["bottom"] <= shown["edge"]["bottom"] - 2 + 0.5, label
    assert not errors


def test_the_left_edge_of_a_scrolled_grid_widens_its_strip(app_page: Page) -> None:
    """Scrolled, the left edge lies on the strip's inner edge; dragged, the strip is as wide as the new margin with longer labels inside it."""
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
    strip = page.locator(".sticky-strip.left")
    edge = page.locator(".margin-handle.left").bounding_box()
    assert abs(edge["x"] + edge["width"] / 2 - (strip.bounding_box()["x"] + strip.bounding_box()["width"])) <= 1
    before = labels(page, "y")

    drag_edge(page, "left", 150, 0)
    page.wait_for_function(f"() => {FULL}.margin.l >= 195")
    settle(page)
    shown = labels(page, "y")
    left = margins(page)["l"]
    assert abs(strip.bounding_box()["width"] - left) <= 1
    assert longest(shown) > longest(before)
    for label in shown["labels"]:
        assert label["left"] >= shown["edge"]["left"] - 0.5, label
        assert label["right"] <= shown["edge"]["right"] + 0.5, label
    assert not errors


def test_the_margins_off_the_edges_keep_the_menu_and_the_dialog(app_page: Page) -> None:
    """Away from the edges, a right click on the left margin opens the axis menu, and a double click on a categorical x label the dialog of the angle alone."""
    page = app_page
    errors = watch_errors(page)
    page.set_viewport_size({"width": 1200, "height": 900})
    place(page, "name", "x")
    place(page, "v", "y")
    settle(page)
    edge = page.locator(".margin-handle.left").bounding_box()
    x, y = middle(edge)
    page.mouse.click(x - 25, y, button="right")
    menu = page.locator(".axis-menu")
    expect(menu.locator(".scale-menu-heading")).to_have_text("Y axis: v")
    page.keyboard.press("Escape")
    expect(menu).to_have_count(0)

    found = labels(page, "x")["labels"]
    label = found[len(found) // 2]
    wait_apart(page)
    page.mouse.dblclick((label["left"] + label["right"]) / 2, (label["top"] + label["bottom"]) / 2)
    dialog = page.locator("dialog.axis-dialog")
    expect(dialog.locator("h2")).to_have_text("X axis: name")
    enabled = (
        dialog.locator(".axis-dialog-section")
        .locator("input, select, button")
        .evaluate_all("(els) => els.filter((e) => !e.disabled).map((e) => e.name)")
    )
    assert enabled == ["angle"]
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_have_count(0)
    assert not errors
