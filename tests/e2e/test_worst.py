"""E2E: the worst data (long names, empty levels, no rows) keeps the page in shape."""

from __future__ import annotations

import json
import re
from itertools import pairwise
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Locator, Page, Route, expect

from tests.e2e.test_color_levels import KEEP, add_filter, open_color_menu, tick
from tests.e2e.test_notice import drop
from tests.e2e.test_scatter import SETTLED, drawn_task, new_result, place

pytestmark = pytest.mark.e2e

LONG = "very_long_column_name_without_any_spaces_" * 3 + "end"
LONG_LEVEL = "level_" + "x" * 100
# Wide letters: an estimate of 7px a character drew it wider than its panel.
WIDE_LEVEL = "W" * 100 + "a"


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Write a file whose names and values are the worst the page shows (overrides the shared data)."""
    n = 60
    path = tmp_path / "worst.parquet"
    pl.DataFrame(
        {
            "x": [i + 0.5 for i in range(n)],
            "y": [float(i % 7) for i in range(n)],
            LONG: [float(i % 5) for i in range(n)],
            "g": [[LONG_LEVEL, "", "b"][i % 3] for i in range(n)],
            "w": [[WIDE_LEVEL, "b", "c"][i % 3] for i in range(n)],
        }
    ).write_parquet(path)
    return path


def overflows(locator: Locator) -> bool:
    """Whether an element's text is wider than the element (it ends in "…")."""
    return locator.evaluate("e => e.scrollWidth > e.clientWidth")


def inside(inner: Locator, outer: Locator) -> bool:
    """Whether an element lies within another's box."""
    a, b = inner.bounding_box(), outer.bounding_box()
    assert a is not None and b is not None
    return (
        a["x"] >= b["x"] - 0.5
        and a["y"] >= b["y"] - 0.5
        and a["x"] + a["width"] <= b["x"] + b["width"] + 0.5
        and a["y"] + a["height"] <= b["y"] + b["height"] + 0.5
    )


def test_long_names_end_in_an_ellipsis_inside_their_boxes(app_page: Page) -> None:
    """A long name on Y, on Facet row and in the legend stays in its box and ends in "…" (a chip's tooltip is the whole name); an empty level shows its placeholder."""
    page = app_page
    expect(page.locator("#columns .column").first).to_be_visible()
    place(page, "x", "x")
    place(page, LONG, "y")
    place(page, "g", "color")

    for role in ["y", "row"]:
        if role == "row":
            place(page, LONG, "row")
        zone = page.locator(f'.zone[data-role="{role}"]')
        chip = zone.locator(".chip")
        expect(chip).to_have_attribute("title", LONG)
        assert inside(chip, zone)
        assert inside(chip.locator(".chip-remove"), zone)
        assert chip.locator(".chip-name").evaluate("e => e.scrollHeight > e.clientHeight")

    legend = page.locator("#legend")
    title = legend.locator(".legend-title")
    expect(title).to_have_attribute("title", "g")
    names = legend.locator(".legend-name")
    expect(names).to_have_text(["(empty string)", "b", LONG_LEVEL])
    long_item = legend.locator(".legend-item").nth(2)
    expect(long_item).to_have_attribute("title", LONG_LEVEL)
    assert overflows(names.nth(2))
    assert inside(long_item, page.locator("#side"))


def test_a_long_level_without_rows_stays_on_one_line(app_page: Page) -> None:
    """A long level the filter leaves without rows, kept in the legend, ends in "…" struck through, its item as high as the others (Issue #449)."""
    page = app_page
    expect(page.locator("#columns .column").first).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "g", "color")
    add_filter(page, "g")
    tick(page, "g", ["b"])
    open_color_menu(page)
    with page.expect_response("**/api/plot") as plotted:
        page.locator(KEEP).click()
    assert plotted.value.ok
    page.wait_for_function(SETTLED)
    items = page.locator("#legend .legend-item")
    expect(items.locator(".legend-name")).to_have_text(["(empty string)", "b", LONG_LEVEL])
    long_item = items.nth(2)
    expect(long_item).to_have_class(re.compile(r"\bempty\b"))
    assert overflows(long_item.locator(".legend-name"))
    kept, marked = items.nth(1).bounding_box(), long_item.bounding_box()
    assert kept is not None and marked is not None
    assert abs(marked["height"] - kept["height"]) <= 1


def test_a_filter_that_leaves_no_rows_is_told(app_page: Page) -> None:
    """A filter that leaves no rows says so over the empty plot (huge numbers on a card: `tests/js/test_filters.py`)."""
    page = app_page
    columns = page.locator("#columns .column")
    expect(columns.first).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    no_rows = page.locator("#no-rows")
    expect(no_rows).to_be_hidden()

    filters = page.locator("#filters")
    columns.filter(has=page.get_by_text("x", exact=True)).drag_to(filters)
    card = page.locator(".filter-card").first
    expect(card.locator(".filter-range input")).to_have_count(2)
    status = page.locator("#status")
    task = drawn_task(page)
    lo, hi = card.locator(".filter-range input").all()
    lo.fill("1")
    hi.fill("1.1")
    hi.press("Enter")
    new_result(page, task)
    page.wait_for_function(SETTLED)
    expect(status).to_have_text(re.compile(r"^0 rows"))
    expect(no_rows).to_have_text("No rows match the filter")
    expect(no_rows).to_be_visible()

    card.get_by_role("button", name="Full range").click()
    expect(no_rows).to_be_hidden()


def test_a_long_error_keeps_the_status_bar_on_one_line(app_page: Page) -> None:
    """An error with a long path ends in "…" in the status bar, which stays one line high; the toast wraps it whole."""
    page = app_page
    path = "C:\\" + "\\".join(["とても長いフォルダの名前"] * 20) + "\\data.parquet"

    def fail(route: Route) -> None:
        route.fulfill(
            status=500,
            content_type="application/json",
            body=json.dumps({"detail": f"読めない: {path}"}),
        )

    bar = page.locator("#statusbar")
    expect(page.locator("#columns .column").first).to_be_visible()
    height = bar.bounding_box()["height"]
    page.route("**/api/plot", fail)
    drop(page, "x", "x")
    status = page.locator("#status")
    expect(status).to_have_class("notice-error")
    expect(status).to_have_attribute("title", f"Error: 読めない: {path}")
    assert overflows(status)
    # One line: a font for the Japanese text may make it a few pixels taller
    # (2px on the CI runner); a second line would add a line of 12px text.
    assert bar.bounding_box()["height"] < height + 10
    assert inside(bar.locator("summary"), page.locator("body"))
    toast = page.locator("#toasts .toast")
    expect(toast).to_contain_text(path)
    # The toast comes in from the right: measure it where it stops.
    page.wait_for_function("() => document.querySelector('#toasts .toast').getAnimations().length === 0")
    viewport = page.viewport_size
    box = toast.bounding_box()
    assert viewport is not None and box is not None
    assert box["x"] >= 0 and box["x"] + box["width"] <= viewport["width"]


def test_cut_facet_labels_stay_over_their_panels(app_page: Page) -> None:
    """A facet label of wide letters is cut to its panel; on a grid that scrolls, its strip label has the whole text as a tooltip."""
    page = app_page
    expect(page.locator("#columns .column").first).to_be_visible()
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "w", "col")
    labels = page.locator("#plot .annotation-text")
    expect(labels).to_have_count(3)
    texts = labels.evaluate_all("els => els.map((e) => e.textContent)")
    # Natural order puts the W level last.
    assert texts[:2] == ["w = b", "w = c"]
    # Too long to keep "w = " too: the level alone, cut.
    assert texts[2].startswith("WW") and texts[2].endswith("…")
    boxes = [box for box in (b.bounding_box() for b in labels.all()) if box]
    for left, right in pairwise(boxes):
        assert left["x"] + left["width"] <= right["x"]

    task = drawn_task(page)
    page.set_viewport_size({"width": 700, "height": 500})
    new_result(page, task)
    page.wait_for_function(SETTLED)
    cut = page.locator(".sticky-strip .facet.col").filter(has_text="WW")
    expect(cut).to_have_attribute("title", f"w = {WIDE_LEVEL}")
    assert cut.evaluate("e => getComputedStyle(e).pointerEvents") == "auto"
