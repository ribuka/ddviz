"""E2E: the activity bar's table button opens the table of every row that passes the local filter, without a selection (Issue #545), and the table of the selected rows takes its place while there is one."""

from __future__ import annotations

import re

import polars as pl
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.test_color_levels import box
from tests.e2e.test_scatter import drop_on_filters, place
from tests.e2e.test_selection_table import expect_bar, table_headers
from tests.e2e.test_zone_look import column

pytestmark = pytest.mark.e2e

COLLAPSED = re.compile(r"\bcollapsed\b")
# The title of the table's bar for the selected rows.
SELECTED_TITLE = re.compile(r"^[\d,]+ rows? selected$")
NO_SELECTION = "No selection"
# The label of the opener of the folded table of every row, unfiltered.
EVERY_ROW = "Open the table of all rows"


def filtered_rows(rows: int) -> str:
    """Return the label of the opener of the folded table of `rows` filtered rows."""
    return f"Open the table of the filtered {rows:,} rows"


def press_table(page: Page) -> None:
    """Press the activity bar's table button."""
    page.locator(".activity-table").click()


def expect_pressed(page: Page, pressed: bool) -> None:
    """Wait until the table button shows the table open (`pressed`) or not."""
    expect(page.locator(".activity-table")).to_have_attribute("aria-pressed", str(pressed).lower())


def expect_every_row(page: Page, opener: str, rows: int) -> None:
    """Wait until the drawer shows the table of every row, its corner counting `rows`, the opener of the folded table labelled `opener` (`EVERY_ROW`, `filtered_rows`); its bar has no title, ⋮ at its left (Issue #662)."""
    table = page.locator("#table")
    # The count comes from a worker, the first of its pool started then: a
    # busy machine takes longer than the default 5 seconds.
    expect(page.locator("#table-open")).to_have_attribute("aria-label", opener, timeout=20_000)
    expect(table.locator(".dt-large-corner")).to_have_attribute("title", f"{rows} rows", timeout=20_000)
    expect(table.locator(".table-title")).to_have_text("")
    expect_bar(page)


def expect_menu_off(page: Page) -> None:
    """Open the ⋮ menu of the table's bar and check that its three items are off for want of a selection, then close it."""
    page.locator("#table .table-menu").click()
    items = page.locator(".selection-menu .scale-menu-item")
    expect(items).to_have_text(
        ["Create flag from selection…", "Exclude selection from auto range", "Include selection in auto range"]
    )
    for i in range(3):
        expect(items.nth(i)).to_be_disabled()
        expect(items.nth(i)).to_have_attribute("title", NO_SELECTION)
    page.keyboard.press("Escape")
    expect(page.locator(".selection-menu")).to_have_count(0)


def select_box(page: Page) -> None:
    """Drag a Box Select in the middle of the stage and wait until the drawer shows the selected rows."""
    page.evaluate("Plotly.relayout('plot', {dragmode: 'select'})")
    stage = page.locator("#stage").bounding_box()
    x, y = stage["x"] + stage["width"] / 2, stage["y"] + stage["height"] / 2
    with page.expect_response("**/api/selection"):
        page.mouse.move(x - 30, y - 30)
        page.mouse.down()
        page.mouse.move(x + 30, y + 30, steps=5)
        page.mouse.up()
    expect(page.locator("#table .table-title")).to_have_text(SELECTED_TITLE)


def test_the_button_opens_every_row_and_follows_the_filter(app_page: Page, scatter_frame: pl.DataFrame) -> None:
    """Before any graph, the button opens every row, the corner counting them, the ⋮ menu's items off; a condition of a filter card shows the filtered rows from the top; the button hides the table again, and is pressed only while it shows."""
    page = app_page
    expect(page.locator(".activity-table")).to_be_enabled()
    expect(page.locator(".activity-table")).to_have_attribute("title", "Open the table (all filtered rows)")
    expect_pressed(page, False)
    press_table(page)
    expect_every_row(page, EVERY_ROW, scatter_frame.height)
    expect_pressed(page, True)
    expect_menu_off(page)
    # The columns are in the data's order (those drawn in the table's width).
    headers = table_headers(page)
    assert headers == list(scatter_frame.columns)[: len(headers)]
    assert len(headers) >= 3

    drop_on_filters(page, column(page, "color"), 1)
    with page.expect_request("**/api/table/all") as registered:
        box(page, "color", "a").check()
    assert registered.value.post_data_json["filters"][0]["column"] == "color"
    rows = scatter_frame.filter(pl.col("color") == "a").height
    expect_every_row(page, filtered_rows(rows), rows)
    expect_menu_off(page)

    press_table(page)
    expect(page.locator("#table")).to_be_hidden()
    expect(page.locator("#table-open")).to_be_hidden()
    expect_pressed(page, False)


def test_a_box_takes_the_place_of_every_row_and_the_button_folds_it(app_page: Page, scatter_frame: pl.DataFrame) -> None:
    """With every row shown, a graph keeps it; a box shows the selected rows instead; the button folds and opens them; ending the selection hides the table."""
    page = app_page
    press_table(page)
    expect_every_row(page, EVERY_ROW, scatter_frame.height)
    place(page, "x", "x")
    place(page, "y", "y")
    expect_every_row(page, EVERY_ROW, scatter_frame.height)
    expect(page.locator(".activity-table")).to_have_attribute("title", "Open the table (all filtered rows)")

    select_box(page)
    expect(page.locator(".activity-table")).to_have_attribute("title", "Open the table of the selected rows")
    expect_pressed(page, True)
    press_table(page)
    expect(page.locator("#table")).to_have_class(COLLAPSED)
    expect(page.locator("#table-open")).to_be_visible()
    expect_pressed(page, False)
    press_table(page)
    expect(page.locator("#table")).to_be_visible()
    expect(page.locator("#table .table-title")).to_have_text(SELECTED_TITLE)
    expect_pressed(page, True)

    # A click beside the box ends the selection: the table hides, and does
    # not go back to every row.
    stage = page.locator("#stage").bounding_box()
    with page.expect_request(lambda r: "/api/selection" in r.url and r.method == "DELETE"):
        page.mouse.click(stage["x"] + stage["width"] / 2 - 120, stage["y"] + stage["height"] / 2)
    expect(page.locator("#table")).to_be_hidden()
    expect_pressed(page, False)
    expect(page.locator(".activity-table")).to_have_attribute("title", "Open the table (all filtered rows)")
