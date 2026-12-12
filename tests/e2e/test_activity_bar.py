"""E2E: the activity bar opens and folds the left pane, takes a column on its filter button with no count of the cards, its table button opens the table (Issue #545), and the window's title bar folds the right column (Issue #522)."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.test_app_menu import in_window
from tests.e2e.test_color_levels import card
from tests.e2e.test_scatter import AGGREGATING, drop_on_filters, place, wait_idle
from tests.e2e.test_zone_look import column

pytestmark = pytest.mark.e2e

COLLAPSED = re.compile(r"\bcollapsed\b")
MAXIMIZED = re.compile(r"\bmaximized\b")


def left_state(page: Page) -> tuple[bool, bool, str | None, str | None]:
    """Return whether `#left` is folded, whether `#filters` is maximized, and whether the columns and filter buttons are pressed."""
    return page.evaluate(
        """() => [
          document.getElementById("left").classList.contains("collapsed"),
          document.getElementById("filters").classList.contains("maximized"),
          document.querySelector(".activity-columns").getAttribute("aria-pressed"),
          document.querySelector(".activity-filters").getAttribute("aria-pressed"),
        ]"""
    )


# The three states of the left pane as `left_state` reads them.
COLUMNS = [False, False, "true", "false"]
FILTERS = [False, True, "false", "true"]
CLOSED = [True, False, "false", "false"]
# Folded from ②: the filter pane keeps its state.
CLOSED_MAXIMIZED = [True, True, "false", "false"]


def press(page: Page, button: str) -> None:
    """Press the bar's `button` ("columns" or "filters")."""
    page.locator(f".activity-{button}").click()


def test_the_filter_button_goes_through_filters_closed_and_filters(app_page: Page) -> None:
    """From ①, filters makes ② (the filter pane maximized), then ③ (folded, the filter pane kept maximized), then ② again."""
    page = app_page
    expect(page.locator("#columns .column").first).to_be_visible()
    assert left_state(page) == COLUMNS
    seen = []
    for _ in range(3):
        press(page, "filters")
        seen.append(left_state(page))
    assert seen == [FILTERS, CLOSED_MAXIMIZED, FILTERS]
    expect(page.locator("#left")).to_be_visible()
    expect(page.locator("#columns")).to_be_hidden()


def test_the_columns_button_folds_and_opens_the_left_pane(app_page: Page) -> None:
    """From ①, columns makes ③ (the pane gone), then ① again with the column list and the filter pane open."""
    page = app_page
    expect(page.locator("#columns .column").first).to_be_visible()
    press(page, "columns")
    assert left_state(page) == CLOSED
    expect(page.locator("#left")).to_be_hidden()
    press(page, "columns")
    assert left_state(page) == COLUMNS
    expect(page.locator("#columns")).to_be_visible()
    expect(page.locator("#filters")).not_to_have_class(COLLAPSED)


def test_the_bar_follows_the_filter_panes_own_buttons(app_page: Page) -> None:
    """▲ from ① maximizes the filter pane and the bar marks filters; ▼ back marks columns again."""
    page = app_page
    expect(page.locator("#columns .column").first).to_be_visible()
    page.locator(".filter-up").click()
    expect(page.locator("#filters")).to_have_class(MAXIMIZED)
    assert left_state(page) == FILTERS
    page.locator(".filter-down").click()
    assert left_state(page) == COLUMNS


# The text of the filter button and of the bar, and the children of the button.
BAR_TEXT = """() => ({
  button: document.querySelector(".activity-filters").innerText,
  children: [...document.querySelector(".activity-filters").children].map((e) => e.tagName),
  bar: document.getElementById("activity").innerText,
})"""

# The text of the filter pane's head besides its buttons (⋮ ▲ ▼).
HEAD_TEXT = """() => [...document.querySelector(".filter-head").childNodes]
  .filter((n) => !(n instanceof HTMLButtonElement))
  .map((n) => n.textContent)
  .join("")
  .trim()"""


def test_neither_the_head_nor_the_bar_shows_the_filter(app_page: Page) -> None:
    """With 0, 1 or 2 cards, with a condition or not, the filter button is its icon alone, with no count; folded with a condition, the filter pane's head and the closed bar show no words (Issue #676)."""
    page = app_page
    expect(page.locator("#columns .column").first).to_be_visible()
    expect(page.locator(".filter-summary")).to_have_count(0)
    expect(page.locator(".activity-summary")).to_have_count(0)
    expect(page.locator(".activity-badge")).to_have_count(0)
    alone = {"button": "", "children": ["svg"], "bar": ""}
    assert page.evaluate(BAR_TEXT) == alone
    drop_on_filters(page, column(page, "x"), 1)
    assert page.evaluate(BAR_TEXT) == alone
    inputs = card(page, "x").locator(".filter-range input")
    for field, value in ((inputs.first, "-1"), (inputs.last, "1")):
        field.fill(value)
        field.press("Enter")
    expect(inputs.first).to_have_value("-1")
    expect(inputs.last).to_have_value("1")
    assert page.evaluate(BAR_TEXT) == alone
    drop_on_filters(page, column(page, "y"), 2)
    assert page.evaluate(BAR_TEXT) == alone

    page.locator(".filter-down").click()
    expect(page.locator("#filters")).to_have_class(COLLAPSED)
    assert page.evaluate(HEAD_TEXT) == ""
    press(page, "columns")
    assert left_state(page) == CLOSED
    assert page.evaluate(BAR_TEXT) == alone


def drag_to(page: Page, source: Locator, target: Locator) -> str:
    """Drag `source` onto `target` with the mouse, and return the target's outline style read on the way, over the plot area."""
    start = source.bounding_box()
    page.mouse.move(start["x"] + start["width"] / 2, start["y"] + start["height"] / 2)
    page.mouse.down()
    stage = page.locator("#stage").bounding_box()
    page.mouse.move(stage["x"] + stage["width"] / 2, stage["y"] + stage["height"] / 2, steps=5)
    expect(page.locator("html")).to_have_class(re.compile(r"\bcolumn-drag\b"))
    style = target.evaluate("e => getComputedStyle(e).outlineStyle")
    end = target.bounding_box()
    page.mouse.move(end["x"] + end["width"] / 2, end["y"] + end["height"] / 2, steps=5)
    page.mouse.up()
    return style


def test_a_column_dropped_on_the_filter_button_gets_a_card(app_page: Page) -> None:
    """While a column is dragged the filter button has a dashed outline; dropped on it, the column gets a card, once; the closed pane stays closed."""
    page = app_page
    expect(page.locator("#columns .column").first).to_be_visible()
    button = page.locator(".activity-filters")
    assert drag_to(page, column(page, "color"), button) == "dashed"
    expect(page.locator(".filter-card")).to_have_count(1)
    expect(page.locator(".filter-card-body").filter(has_text="Counting…")).to_have_count(0)
    drag_to(page, column(page, "color"), button)
    expect(page.locator(".filter-card")).to_have_count(1)
    assert left_state(page) == COLUMNS

    # The list is hidden while closed: drag a placed chip instead.
    place(page, "x", "x")
    press(page, "columns")
    drag_to(page, page.locator('.zone[data-role="x"] .chip'), button)
    expect(page.locator(".filter-card")).to_have_count(2)
    assert left_state(page) == CLOSED


def test_the_table_button_opens_the_table_and_leaves_the_left_pane(app_page: Page) -> None:
    """The table button opens the table of every row and hides it again, pressed meanwhile, and the left pane keeps its state (Issue #545)."""
    page = app_page
    button = page.locator(".activity-table")
    expect(button).to_be_enabled()
    expect(button).to_have_attribute("title", "Open the table (all filtered rows)")
    assert left_state(page) == COLUMNS
    button.click()
    expect(page.locator("#table")).to_be_visible()
    expect(button).to_have_attribute("aria-pressed", "true")
    assert left_state(page) == COLUMNS
    button.click()
    expect(page.locator("#table")).to_be_hidden()
    expect(button).to_have_attribute("aria-pressed", "false")
    assert left_state(page) == COLUMNS


def test_a_browser_has_no_right_column_button(app_page: Page) -> None:
    """Outside the window there is no title bar, so the right column does not fold."""
    expect(app_page.locator("#columns .column").first).to_be_visible()
    expect(app_page.locator(".titlebar-side")).to_have_count(0)


@pytest.mark.parametrize("desktop", [True])
def test_the_window_folds_the_right_column_into_a_strip(app_page: Page) -> None:
    """The title bar's button folds the right column to 30px, the plot area grows and aggregates again, the plot bar's buttons stand in a column and work; pressed again, all comes back."""
    page = app_page
    in_window(page)
    place(page, "x", "x")
    place(page, "y", "y")
    button = page.locator("#titlebar .titlebar-side")
    expect(button).to_have_attribute("title", "Fold the right pane")
    side = page.locator("#side")
    plot_width = page.locator("#plot").bounding_box()["width"]
    side_width = side.bounding_box()["width"]

    with page.expect_request(lambda r: any(path in r.url for path in AGGREGATING)):
        button.click()
    wait_idle(page)
    expect(button).to_have_attribute("title", "Open the right pane")
    assert side.bounding_box()["width"] == pytest.approx(30, abs=0.5)
    assert page.locator("#plot").bounding_box()["width"] > plot_width + 100
    expect(page.locator("#legend")).to_be_hidden()
    zoom, pan = page.locator(".plot-bar-button[data-mode=zoom]"), page.locator(".plot-bar-button[data-mode=pan]")
    assert zoom.bounding_box()["y"] < pan.bounding_box()["y"]
    pan.click()
    assert page.evaluate("document.getElementById('plot')._fullLayout.dragmode") == "pan"
    zoom.click()
    assert page.evaluate("document.getElementById('plot')._fullLayout.dragmode") == "zoom"
    expect(zoom).to_have_attribute("aria-pressed", "true")

    button.click()
    wait_idle(page)
    expect(button).to_have_attribute("title", "Fold the right pane")
    assert side.bounding_box()["width"] == pytest.approx(side_width, abs=0.5)
    assert page.locator("#plot").bounding_box()["width"] == pytest.approx(plot_width, abs=1)
    expect(page.locator("#legend")).to_be_visible()
