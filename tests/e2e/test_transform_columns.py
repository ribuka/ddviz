"""E2E: the columns transformed (Issue #632): `Transform column…` of the column menu replaces a column's values for the graph, the filter, the table and the save; `Restore column` takes them back; the file of the drawing settings and a favorite make them again."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Locator, Page, expect

from ddviz.server.settings_store import SettingsStore
from tests.e2e.test_app_menu import in_window
from tests.e2e.test_axis_freeze import card, set_range, whole_range
from tests.e2e.test_column_menu import item, open_menu
from tests.e2e.test_draw_file import drawn_file, opened_with
from tests.e2e.test_expression_flags import create
from tests.e2e.test_favorites import close_menu, rows, save
from tests.e2e.test_favorites import open_menu as open_favorites
from tests.e2e.test_scatter import (
    box_select,
    drop_on_filters,
    place,
    wait_idle,
    watch_errors,
)
from tests.e2e.test_selection_table import table_cells
from tests.e2e.test_undo import chip_names

pytestmark = pytest.mark.e2e

ROWS = 20
EXPR = 'pl.col("n") * 1000'
# The largest value the X axis of `n` shows.
X_TOP = "() => document.getElementById('plot')._fullLayout.xaxis.range[1]"


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Write ``n`` the numbers 1 to 20, ``y`` alike and ``cat`` two levels."""
    path = tmp_path / "transform.parquet"
    numbers = list(range(1, ROWS + 1))
    pl.DataFrame({"n": numbers, "y": [float(v) for v in numbers], "cat": ["a", "b"] * (ROWS // 2)}).write_parquet(path)
    return path


def listed(page: Page, name: str) -> Locator:
    """Return the item of the column `name` in the column list."""
    return page.locator("#columns .column").filter(has=page.get_by_text(name, exact=True))


def transform(page: Page, column: str, expr: str) -> None:
    """Transform `column` by `expr` from its menu: the dialog opens on the column itself, checked; Apply closes it, and the column is marked."""
    open_menu(page, column)
    item(page, "Transform column…").click()
    dialog = page.locator("#transform")
    expect(dialog).to_be_visible()
    expect(dialog.locator(".join-title")).to_have_text(f'Transform "{column}"')
    field = dialog.locator(".flag-expression-text")
    expect(field).to_have_value(f'pl.col("{column}")')
    expect(dialog.locator(".flag-expression-ok")).to_be_visible()
    field.fill(expr)
    expect(dialog.locator(".flag-expression-ok")).to_be_visible()
    dialog.locator(".flag-create").click()
    expect(dialog).to_be_hidden()
    expect(page.locator("#toasts .toast").filter(has_text=f"Transformed column: {column}")).to_have_count(1)
    expect(listed(page, column).locator(".transformed")).to_have_attribute("title", f"Transform: {expr}")


def restore(page: Page, column: str) -> None:
    """Restore `column` from its menu, and wait for the graph drawn again."""
    open_menu(page, column)
    with page.expect_response("**/api/plot"):
        item(page, "Restore column").click()
    wait_idle(page)


def test_the_values_transformed_draw_filter_show_and_save(app_page: Page) -> None:
    """A column transformed draws its axis, filters and shows in the table with its new values, and the plot's data saves them; restored, it draws its own values again."""
    page = app_page
    errors = watch_errors(page)
    expect(listed(page, "n")).to_be_visible()
    open_menu(page, "n")
    expect(item(page, "Restore column")).to_be_disabled()
    expect(item(page, "Restore column")).to_have_attribute("title", "Transformed columns only")
    page.keyboard.press("Escape")
    transform(page, "n", EXPR)

    place(page, "n", "x")
    place(page, "y", "y")
    assert page.evaluate(X_TOP) > 15_000
    drop_on_filters(page, listed(page, "n"), 1)
    inputs = card(page, "n").locator(".filter-range input")
    assert [float(v.input_value().replace(",", "")) for v in inputs.all()] == [1000, 20_000]
    set_range(page, "n", "1000", "5000")
    expect(page.locator("#status")).to_contain_text("(filtered)")

    button = page.locator('#plot-bar [title^="Save data"]')
    button.click()
    menu = page.locator(".data-menu")
    menu.get_by_role("radio", name="All filtered rows").click()
    menu.get_by_role("radio", name="All columns").click()
    with page.expect_download() as info:
        menu.get_by_role("button", name="Parquet").click()
    saved = pl.read_parquet(info.value.path())
    assert saved["n"].to_list() == [1000, 2000, 3000, 4000, 5000]

    box_select(page)
    page.locator("#table-open").click()
    cells = table_cells(page, "n")
    assert cells
    assert all(int(c.replace(",", "")) % 1000 == 0 for c in cells), cells

    restore(page, "n")
    expect(listed(page, "n").locator(".transformed")).to_have_count(0)
    expect(page.locator("#toasts .toast").filter(has_text="Restored column: n")).to_have_count(1)
    assert page.evaluate(X_TOP) < 100
    assert errors == []


def test_a_range_of_the_values_before_is_dropped(app_page: Page) -> None:
    """A column filtered to a range, transformed, gets its card's whole range of the new values, and the plot sends no range of the values before."""
    page = app_page
    expect(listed(page, "n")).to_be_visible()
    place(page, "n", "x")
    place(page, "y", "y")
    drop_on_filters(page, listed(page, "n"), 1)
    set_range(page, "n", "1", "5")
    sent: list[dict] = []
    page.on("request", lambda r: sent.append(r.post_data_json) if r.url.endswith("/api/plot") else None)
    with page.expect_response("**/api/plot"):
        transform(page, "n", EXPR)
    wait_idle(page)
    inputs = card(page, "n").locator(".filter-range input")
    expect(inputs.first).to_have_value("1000")
    assert [float(v.input_value().replace(",", "")) for v in inputs.all()] == [1000, 20_000]
    assert sent
    assert all("range" not in f for f in sent[-1]["filters"] if f["column"] == "n"), sent[-1]["filters"]
    assert page.evaluate(X_TOP) > 15_000


def test_restore_is_refused_while_a_flag_reads_the_column(app_page: Page) -> None:
    """While a flag by expression reads a column transformed, `Restore column` is refused with the reason in the status bar."""
    page = app_page
    expect(listed(page, "n")).to_be_visible()
    transform(page, "n", EXPR)
    create(page, "big", 'pl.col("n") > 5000')
    expect(listed(page, "big")).to_be_visible()
    open_menu(page, "n")
    item(page, "Restore column").click()
    expect(page.locator("#status")).to_contain_text("n cannot be restored: Flag column big reads n. Delete the flag column first")
    expect(listed(page, "n").locator(".transformed")).to_have_count(1)


def test_the_file_of_the_drawing_settings_transforms_again(
    page: Page, app_page: Page, tmp_path: Path, scatter_path: Path, settings_store: SettingsStore
) -> None:
    """The file keeps the transformation; opened, the column is transformed again and the graph draws its values; a favorite saved then makes it again after `Restore column`."""
    expect(listed(app_page, "n")).to_be_visible()
    transform(app_page, "n", EXPR)
    place(app_page, "n", "x")
    place(app_page, "y", "y")
    content = drawn_file(app_page)
    assert content["source"]["flags"] == [{"kind": "transform", "column": "n", "expr": EXPR}]
    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        with page.expect_response("**/api/plot"):
            page.goto(url)
        wait_idle(page)
        assert chip_names(page, "x") == ["n"]
        assert page.evaluate(X_TOP) > 15_000
        expect(listed(page, "n").locator(".transformed")).to_have_attribute("title", f"Transform: {EXPR}")
        # A favorite saved now keeps the transformation the file made.
        save(page)
        close_menu(page)
        restore(page, "n")
        assert page.evaluate(X_TOP) < 100
        open_favorites(page)
        with page.expect_response("**/api/plot"):
            rows(page).first.click()
        wait_idle(page)
        expect(listed(page, "n").locator(".transformed")).to_have_attribute("title", f"Transform: {EXPR}")
        assert page.evaluate(X_TOP) > 15_000


@pytest.mark.parametrize("desktop", [True])
def test_a_favorite_transforms_again(page: Page, app_page: Page, desktop: bool) -> None:
    """A favorite keeps the transformations: recalled after `Restore column`, it transforms the column again and draws its values; one saved before transforms none."""
    in_window(page)
    expect(listed(page, "n")).to_be_visible()
    place(page, "n", "x")
    place(page, "y", "y")
    save(page)
    close_menu(page)
    with page.expect_response("**/api/plot"):
        transform(page, "n", EXPR)
    wait_idle(page)
    assert page.evaluate(X_TOP) > 15_000
    save(page)
    close_menu(page)
    restore(page, "n")
    assert page.evaluate(X_TOP) < 100

    open_favorites(page)
    with page.expect_response("**/api/plot"):
        rows(page).nth(1).click()
    wait_idle(page)
    expect(listed(page, "n").locator(".transformed")).to_have_attribute("title", f"Transform: {EXPR}")
    assert page.evaluate(X_TOP) > 15_000

    open_favorites(page)
    with page.expect_response("**/api/plot"):
        rows(page).first.click()
    wait_idle(page)
    expect(listed(page, "n").locator(".transformed")).to_have_count(0)
    assert page.evaluate(X_TOP) < 100


@pytest.mark.parametrize("desktop", [True])
def test_a_favorite_saved_after_a_range_taken_back_keeps_the_whole_range(page: Page, app_page: Page, desktop: bool) -> None:
    """A range narrowed and taken back to the whole range before a transformation is not kept: a favorite saved after it draws every row of the new values."""
    in_window(page)
    expect(listed(page, "n")).to_be_visible()
    place(page, "n", "x")
    place(page, "y", "y")
    drop_on_filters(page, listed(page, "n"), 1)
    set_range(page, "n", "1", "5")
    whole_range(page, "n")
    with page.expect_response("**/api/plot"):
        transform(page, "n", EXPR)
    wait_idle(page)
    save(page)
    close_menu(page)
    restore(page, "n")
    open_favorites(page)
    with page.expect_response("**/api/plot"):
        rows(page).first.click()
    wait_idle(page)
    inputs = card(page, "n").locator(".filter-range input")
    assert [float(v.input_value().replace(",", "")) for v in inputs.all()] == [1000, 20_000]
    expect(page.locator("#status")).not_to_contain_text("(filtered)")
    assert page.evaluate(X_TOP) > 15_000
