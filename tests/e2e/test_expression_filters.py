"""E2E: the cards of filters by expressions (Issue #633): `Add expression filter…` of the ⋮ menu of the filter pane's head (Issue #676) makes one that filters the graph and the table of every row; the file of the drawing settings, a favorite and undo/redo keep it."""

from __future__ import annotations

import re
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Locator, Page, Response, expect

from ddviz.server.settings_store import SettingsStore
from tests.e2e.test_all_rows_table import expect_every_row, filtered_rows, press_table
from tests.e2e.test_app_menu import in_window
from tests.e2e.test_draw_file import drawn_file, opened_with
from tests.e2e.test_favorites import close_menu, rows, save
from tests.e2e.test_favorites import open_menu as open_favorites
from tests.e2e.test_scatter import place, wait_idle, watch_errors
from tests.e2e.test_undo import REDO, UNDO

pytestmark = pytest.mark.e2e

ROWS = 20
# The rows whose n is above 15, or whose cat is "a" (the odd rows of n).
EXPR = '(pl.col("n") > 15) | (pl.col("cat") == "a")'
# Another expression, of the rows whose n is below its y.
OTHER = 'pl.col("n") < pl.col("y")'


@pytest.fixture
def scatter_frame() -> pl.DataFrame:
    """Return ``n`` the numbers 1 to 20, ``y`` 10 on every row, and ``cat`` "a" and "b" in turn."""
    return pl.DataFrame({"n": list(range(1, ROWS + 1)), "y": [10.0] * ROWS, "cat": ["a", "b"] * (ROWS // 2)})


@pytest.fixture
def scatter_path(tmp_path: Path, scatter_frame: pl.DataFrame) -> Path:
    """Write `scatter_frame`."""
    path = tmp_path / "expressions.parquet"
    scatter_frame.write_parquet(path)
    return path


def drawn(response: Response) -> bool:
    """Whether a response is of a plot or of the overview drawn again with the filter (`applyFilters` of app.js)."""
    return response.url.endswith(("/api/plot", "/api/overview"))


def kept(frame: pl.DataFrame, condition: pl.Expr) -> int:
    """Return the rows of `frame` polars' filter keeps by `condition`."""
    return frame.filter(condition).height


def cards(page: Page) -> Locator:
    """Return the cards of expressions of the filter pane."""
    return page.locator(".filter-expression-card")


def write_expression(page: Page, opener: Locator, expr: str, button: str) -> None:
    """Open the dialog by `opener`, write `expr`, and press `button` once it is checked; wait for the graph drawn again."""
    opener.click()
    dialog = page.locator("#filter-expression")
    expect(dialog).to_be_visible()
    field = dialog.locator(".flag-expression-text")
    field.fill(expr)
    expect(dialog.locator(".flag-expression-ok")).to_be_visible()
    create = dialog.locator(".flag-create")
    expect(create).to_have_text(button)
    with page.expect_response(drawn):
        create.click()
    expect(dialog).to_be_hidden()
    wait_idle(page)


def open_add_expression(page: Page) -> Locator:
    """Open the ⋮ menu of the filter pane's head, and return its first item, `Add expression filter…` (the window's menu has `Apply filters to all tabs` after it, Issue #765)."""
    page.locator(".filter-menu").click()
    item = page.locator(".filter-actions .scale-menu-item").first
    expect(item).to_have_text("Add expression filter…")
    return item


def add_expression(page: Page, expr: str) -> None:
    """Add a card of `expr` by `Add expression filter…` of the ⋮ menu."""
    write_expression(page, open_add_expression(page), expr, "Add")
    expect(cards(page).last.locator(".filter-expression")).to_have_text(expr)


def edit_expression(page: Page, expr: str) -> None:
    """Edit the first card of an expression to `expr` by its ✎ button."""
    write_expression(page, cards(page).first.locator(".filter-card-edit"), expr, "Apply")
    expect(cards(page).first.locator(".filter-expression")).to_have_text(expr)


def expect_rows(page: Page, count: int, filtered: bool = True) -> None:
    """Wait until the status bar counts `count` rows drawn, after the filter or not."""
    expect(page.locator("#status")).to_have_text(f"{count:,} row{'' if count == 1 else 's'}" + (" (filtered)" if filtered else ""))


def step(page: Page, label: str) -> list[dict]:
    """Click undo or redo (`label`), and return the conditions of the filter it draws with, once drawn."""
    with page.expect_response(drawn) as response:
        page.get_by_role("button", name=label).click()
    wait_idle(page)
    return response.value.request.post_data_json["filters"]


def draw(page: Page) -> None:
    """Draw n against y."""
    expect(page.locator("#columns .column").first).to_be_visible()
    place(page, "n", "x")
    place(page, "y", "y")


def test_a_card_of_an_expression_filters_the_graph_and_the_table(app_page: Page, scatter_frame: pl.DataFrame) -> None:
    """The card counts the rows of the expression in the status bar and in the table of every row; a non-Boolean expression is refused in the dialog; edited, the card's new expression does."""
    page = app_page
    errors = watch_errors(page)
    draw(page)
    expect_rows(page, ROWS, filtered=False)
    open_add_expression(page).click()
    expect(page.locator(".filter-actions")).to_have_count(0)
    dialog = page.locator("#filter-expression")
    dialog.locator(".flag-expression-text").fill('pl.col("n") + 1')
    expect(dialog.locator(".flag-expression-problem")).to_have_text(
        "The result of the expression is not Boolean (Int64). Write an expression that gives true or false"
    )
    expect(dialog.locator(".flag-create")).to_be_disabled()
    dialog.locator(".flag-cancel").click()

    add_expression(page, EXPR)
    rows_kept = kept(scatter_frame, (pl.col("n") > 15) | (pl.col("cat") == "a"))
    assert 0 < rows_kept < ROWS
    expect_rows(page, rows_kept)
    press_table(page)
    expect_every_row(page, filtered_rows(rows_kept), rows_kept)

    edit_expression(page, OTHER)
    rows_kept = kept(scatter_frame, pl.col("n") < pl.col("y"))
    expect_rows(page, rows_kept)
    expect_every_row(page, filtered_rows(rows_kept), rows_kept)
    expect(cards(page)).to_have_count(1)
    assert errors == []


def test_the_menu_of_the_head_makes_a_card_from_a_folded_pane(app_page: Page, scatter_frame: pl.DataFrame) -> None:
    """⋮ stands in the filter pane's head just before ▲ and opens a menu; the pane's body has no button of its own; from the folded pane the item makes a card that opens the pane and filters the graph (Issue #676)."""
    page = app_page
    draw(page)
    expect_rows(page, ROWS, filtered=False)
    expect(page.locator(".filter-add-expression")).to_have_count(0)
    menu = page.locator(".filter-head .filter-menu")
    expect(menu).to_have_attribute("aria-haspopup", "menu")
    expect(menu).to_have_attribute("aria-label", "Filter actions")
    assert menu.evaluate("e => e.nextElementSibling.classList.contains('filter-up')")
    page.locator(".filter-down").click()
    filters = page.locator("#filters")
    expect(filters).to_have_class(re.compile(r"\bcollapsed\b"))
    add_expression(page, EXPR)
    expect(filters).not_to_have_class(re.compile(r"\b(collapsed|maximized)\b"))
    expect_rows(page, kept(scatter_frame, (pl.col("n") > 15) | (pl.col("cat") == "a")))


@pytest.mark.parametrize("desktop", [True])
def test_undo_and_redo_keep_the_card(page: Page, app_page: Page, scatter_frame: pl.DataFrame) -> None:
    """Undo takes the card's edit back, then the card; redo puts them back, each with the rows of its expression."""
    in_window(page)
    draw(page)
    add_expression(page, EXPR)
    edit_expression(page, OTHER)
    first = kept(scatter_frame, (pl.col("n") > 15) | (pl.col("cat") == "a"))
    second = kept(scatter_frame, pl.col("n") < pl.col("y"))
    assert step(page, UNDO) == [{"expr": EXPR}]
    expect(cards(page).locator(".filter-expression")).to_have_text([EXPR])
    expect_rows(page, first)
    assert step(page, UNDO) == []
    expect(cards(page)).to_have_count(0)
    expect_rows(page, ROWS, filtered=False)
    assert step(page, REDO) == [{"expr": EXPR}]
    assert step(page, REDO) == [{"expr": OTHER}]
    expect(cards(page).locator(".filter-expression")).to_have_text([OTHER])
    expect_rows(page, second)


def test_the_file_of_the_drawing_settings_keeps_the_card(
    page: Page,
    app_page: Page,
    tmp_path: Path,
    scatter_path: Path,
    settings_store: SettingsStore,
    scatter_frame: pl.DataFrame,
) -> None:
    """The file keeps the card with its expression and the columns it reads; opened, the card is there and the graph has the rows of its expression."""
    draw(app_page)
    add_expression(app_page, EXPR)
    content = drawn_file(app_page)
    [card] = content["settings"]["filters"]
    assert (card["expr"], card["columns"]) == (EXPR, ["n", "cat"])
    assert content["columns"] == {"cat": "categorical", "n": "numeric", "y": "numeric"}
    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        with page.expect_response("**/api/plot"):
            page.goto(url)
        wait_idle(page)
        expect(cards(page).locator(".filter-expression")).to_have_text([EXPR])
        expect_rows(page, kept(scatter_frame, (pl.col("n") > 15) | (pl.col("cat") == "a")))


@pytest.mark.parametrize("desktop", [True])
def test_a_favorite_keeps_the_card(page: Page, app_page: Page, scatter_frame: pl.DataFrame) -> None:
    """A favorite saved with the card brings it back, with the rows of its expression, after the card was removed."""
    in_window(page)
    draw(page)
    add_expression(page, EXPR)
    save(page)
    close_menu(page)
    with page.expect_response(drawn):
        cards(page).first.locator(".filter-card-remove").click()
    wait_idle(page)
    expect(cards(page)).to_have_count(0)
    expect_rows(page, ROWS, filtered=False)
    open_favorites(page)
    with page.expect_response(drawn):
        rows(page).first.click()
    wait_idle(page)
    expect(cards(page).locator(".filter-expression")).to_have_text([EXPR])
    expect_rows(page, kept(scatter_frame, (pl.col("n") > 15) | (pl.col("cat") == "a")))
