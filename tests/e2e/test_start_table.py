"""E2E: Load starts on the table of every row, maximized over the whole builder, and closing it goes on to the graph (Issue #629)."""

from __future__ import annotations

import re

import polars as pl
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import close_start_table
from tests.e2e.test_all_rows_table import (
    EVERY_ROW,
    expect_every_row,
    expect_pressed,
    filtered_rows,
    press_table,
    select_box,
)
from tests.e2e.test_color_levels import box
from tests.e2e.test_scatter import drop_on_filters, wait_idle
from tests.e2e.test_undo import x_and_y
from tests.e2e.test_zone_look import column

pytestmark = pytest.mark.e2e

MAXIMIZED = re.compile(r"\bmaximized\b")
# What the maximized table covers, and what stays in sight beside it.
COVERED = [
    '.zone[data-role="color"]',
    '.zone[data-role="symbol"]',
    '.zone[data-role="col"]',
    '.zone[data-role="wrap"]',
    '.zone[data-role="y"]',
    "#stage",
    '.zone[data-role="row"]',
    '.zone[data-role="x"]',
    "#axis-freeze",
    "#side",
]
IN_SIGHT = ["#left", "#activity", "#statusbar"]
# For each selector, whether the element on top at the middle of its box is
# inside the table.
UNDER_TABLE = """(selectors) => selectors.map((selector) => {
  const box = document.querySelector(selector).getBoundingClientRect();
  const top = document.elementFromPoint(box.left + box.width / 2, box.top + box.height / 2);
  return [selector, top.closest("#table") !== null];
})"""


def expect_over_the_builder(page: Page) -> None:
    """Check that the maximized table's box is the builder's, that it covers the zones, the plot area, the corner button and `#side`, and that the left pane, the activity bar and the status bar stay in sight."""
    table = page.locator("#table")
    expect(table).to_have_class(MAXIMIZED)
    shown = table.bounding_box()
    builder = page.locator("#builder").bounding_box()
    assert shown is not None
    assert builder is not None
    for key in ("x", "y", "width", "height"):
        assert shown[key] == pytest.approx(builder[key], abs=0.5), key
    under = page.evaluate(UNDER_TABLE, COVERED + IN_SIGHT)
    assert under == [[selector, selector in COVERED] for selector in COVERED + IN_SIGHT]


def test_load_starts_on_every_row_over_the_builder(loaded_page: Page, scatter_frame: pl.DataFrame) -> None:
    """Loaded, the page shows the table of every row maximized over the whole builder with the bar's button pressed; the filter pane still takes a column, and the table follows its condition."""
    page = loaded_page
    expect_every_row(page, EVERY_ROW, scatter_frame.height)
    expect_pressed(page, True)
    expect_over_the_builder(page)

    drop_on_filters(page, column(page, "color"), 1)
    box(page, "color", "a").check()
    rows = scatter_frame.filter(pl.col("color") == "a").height
    expect_every_row(page, filtered_rows(rows), rows)
    expect_over_the_builder(page)


def test_closing_the_table_goes_on_to_the_graph(loaded_page: Page) -> None:
    """The bar's button hides the table of Load; columns dropped on X and Y then draw the graph."""
    page = loaded_page
    close_start_table(page)
    expect_pressed(page, False)
    with page.expect_request("**/api/plot"):
        x_and_y(page)
    wait_idle(page)
    expect(page.locator("#empty")).to_be_hidden()


def test_a_maximized_selection_covers_the_builder(app_page: Page) -> None:
    """The table of the selected rows, maximized with ▲, covers the whole builder too; ▼ brings it back over the plot area's bottom."""
    page = app_page
    x_and_y(page)
    select_box(page)
    page.locator("#table .table-up").click()
    expect_over_the_builder(page)
    page.locator("#table .table-down").click()
    stage = page.locator("#stage").bounding_box()
    shown = page.locator("#table").bounding_box()
    assert stage is not None
    assert shown is not None
    assert shown["x"] == pytest.approx(stage["x"], abs=0.5)
    assert shown["width"] == pytest.approx(stage["width"], abs=0.5)
    assert shown["y"] + shown["height"] == pytest.approx(stage["y"] + stage["height"], abs=0.5)
    assert shown["height"] < stage["height"]


def test_a_maximized_table_of_every_row_opened_again_covers_the_builder(app_page: Page) -> None:
    """The bar's button opens the table of every row at its height again, over the plot area only; ▲ maximizes it over the whole builder."""
    page = app_page
    press_table(page)
    table = page.locator("#table")
    expect(table).to_be_visible()
    expect(table).not_to_have_class(MAXIMIZED)
    assert page.evaluate(UNDER_TABLE, ["#side"]) == [["#side", False]]
    table.locator(".table-up").click()
    expect_over_the_builder(page)


def test_the_footer_counts_every_row_whatever_the_filter_and_the_selection(
    loaded_page: Page, scatter_frame: pl.DataFrame
) -> None:
    """Loaded, the footer shows the rows of the whole data left of the memory; a condition of a filter and a selection leave it as it is (Issue #662)."""
    page = loaded_page
    total = page.locator("#total-rows")
    every_row = f"{scatter_frame.height:,} rows in all"
    expect(total).to_have_text(every_row)
    shown = total.bounding_box()
    memory = page.locator("#memory").bounding_box()
    assert shown is not None
    assert memory is not None
    assert shown["x"] + shown["width"] <= memory["x"]

    drop_on_filters(page, column(page, "color"), 1)
    box(page, "color", "a").check()
    rows = scatter_frame.filter(pl.col("color") == "a").height
    expect_every_row(page, filtered_rows(rows), rows)
    expect(total).to_have_text(every_row)

    close_start_table(page)
    x_and_y(page)
    wait_idle(page)
    select_box(page)
    expect(total).to_have_text(every_row)
