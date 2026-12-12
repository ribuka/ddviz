"""E2E: the flags by expression (Issue #404, #414, #418, #444, #534): opened with Ctrl+Shift+J, an error told where it is and how to write it, a check once nothing is wrong, the list of what may be written, made and placed on Color, and a flag of numbers or datetimes used as a column of its type."""

from __future__ import annotations

import re

import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.test_flag_columns import LEGEND_NAMES, color_by, listed, made
from tests.e2e.test_scatter import (
    box_select,
    drop_on_filters,
    place,
    watch_errors,
)
from tests.e2e.test_selection_table import table_cells
from tests.e2e.test_undo import x_and_y

pytestmark = pytest.mark.e2e

UNGROUPED = 'When you join comparisons with & or |, put each comparison in ( ). Example: (pl.col("a") >= 1) & (pl.col("b") >= 1)'
EXPR = 'pl.when((pl.col("x") > 0) & (pl.col("color") == "a"))\n  .then(pl.lit("pos-a"))\n  .otherwise(pl.lit("other"))'


def open_dialog(page: Page) -> Locator:
    """Open the dialog with Ctrl+Shift+J, the focus out of any field."""
    page.evaluate("document.activeElement?.blur()")
    page.keyboard.press("Control+Shift+J")
    dialog = page.locator("#flag-expression")
    expect(dialog).to_be_visible()
    return dialog


def make(page: Page) -> None:
    """Make the flag `EXPR` named ``xa`` in its dialog, wrong expressions typed first (comparisons joined without parentheses told how to write them), and put it on Color."""
    dialog = open_dialog(page)
    field = dialog.locator(".flag-expression-text")
    dialog.locator(".flag-expression-name").fill("xa")
    field.fill('pl.col("x")\n  .mean()')
    expect(dialog.locator(".flag-expression-problem")).to_have_text("Line 2, column 4: .mean is not allowed (it reads other rows)")
    expect(dialog.locator(".flag-create")).to_be_disabled()
    dialog.locator(".flag-expression-problem").click()
    assert field.evaluate("(f) => f.value.slice(f.selectionStart, f.selectionEnd)") == "mean"
    field.fill('(pl.col("x") > 0 & pl.col("color") == "a")')
    expect(dialog.locator(".flag-expression-problem")).to_have_text(f"Line 1, column 2: {UNGROUPED}")
    field.fill(EXPR)
    expect(dialog.locator(".flag-expression-ok")).to_be_visible()
    expect(dialog.locator(".flag-create")).to_be_enabled()
    dialog.locator(".flag-create").click()
    made(page, "xa")
    color_by(page, "xa")


def test_a_flag_by_expression_is_made_and_colors_the_graph(app_page: Page) -> None:
    """Ctrl+Shift+J opens the dialog; a method out of the allow list is told at its place; the flag made is marked with its expression and colors the graph."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    make(page)
    expect(listed(page).last.locator(".flag")).to_have_attribute("title", f"Expression: {EXPR}")
    expect(page.locator(LEGEND_NAMES)).to_have_text(["other", "pos-a"])
    assert errors == []


def test_the_list_shows_a_method_that_makes_a_flag(app_page: Page) -> None:
    """The ? button lists what may be written, ``.ge`` among the methods; a flag written with it is made (Issue #414)."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    dialog = open_dialog(page)
    dialog.locator(".flag-help-button").click()
    item = dialog.locator(".flag-help-item").filter(has=page.get_by_text(".ge", exact=True))
    expect(item).to_contain_text("Greater than or equal to (same as >=)")
    dialog.locator(".flag-expression-name").fill("x_ge")
    dialog.locator(".flag-expression-text").fill('pl.col("x").ge(0)')
    expect(dialog.locator(".flag-expression-ok")).to_be_visible()
    dialog.locator(".flag-create").click()
    made(page, "x_ge")
    assert errors == []


def test_a_flag_by_a_piece_of_a_split(app_page: Page) -> None:
    """The ? button lists ``.list.get``; a flag of a piece of ``str.split`` is made though most rows lack it (null), and colors the graph (Issue #444)."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    dialog = open_dialog(page)
    dialog.locator(".flag-help-button").click()
    item = dialog.locator(".flag-help-item").filter(has=page.get_by_text(".list.get", exact=True))
    expect(item).to_contain_text("The nth element")
    dialog.locator(".flag-expression-name").fill("tail")
    dialog.locator(".flag-expression-text").fill('pl.col("label").str.split("-").list.get(1).fill_null(pl.lit("none"))')
    expect(dialog.locator(".flag-expression-ok")).to_be_visible()
    dialog.locator(".flag-create").click()
    made(page, "tail")
    color_by(page, "tail")
    # The rows ``r<n>`` lack a piece after "-"; ``null-x``, ``inf-x`` and ``null-color`` have one.
    expect(page.locator(LEGEND_NAMES)).to_have_text(["color", "none", "x"])
    assert errors == []


def create(page: Page, name: str, expr: str) -> None:
    """Make the flag `expr` named `name` in its dialog."""
    dialog = open_dialog(page)
    dialog.locator(".flag-expression-name").fill(name)
    dialog.locator(".flag-expression-text").fill(expr)
    expect(dialog.locator(".flag-expression-ok")).to_be_visible()
    dialog.locator(".flag-create").click()
    made(page, name)


def expect_under_kind(page: Page, kind: str, names: list[str]) -> None:
    """Expect the column list to show `names` under the kind tab `kind`, then go back to All."""
    page.locator(f'.column-kinds [data-kind="{kind}"]').click()
    expect(listed(page)).to_have_count(len(names))
    assert listed(page).evaluate_all("(rows) => rows.map((r) => r.dataset.name)") == names
    page.locator('.column-kinds [data-kind=""]').click()
    expect(listed(page)).to_have_count(6)


def test_a_flag_by_expression_of_numbers_is_a_numeric_column(app_page: Page) -> None:
    """A flag of numbers is listed under Numeric with ``#``, draws a continuous X axis of numbers, filters by a range and shows numbers in the table (Issue #534)."""
    page = app_page
    errors = watch_errors(page)
    expect(page.locator("#columns .column").first).to_be_visible()
    place(page, "y", "y")
    create(page, "x2", 'pl.col("x") * 2')
    expect_under_kind(page, "numeric", ["x", "y", "x2"])
    expect_under_kind(page, "categorical", ["label", "color", "facet"])
    expect(listed(page).last.locator(".column-type")).to_have_text("#")
    place(page, "x2", "x")
    assert page.evaluate("document.getElementById('plot')._fullLayout.xaxis.type") == "linear"
    ticks = page.locator("#plot .xtick text").all_text_contents()
    assert len(ticks) >= 2
    assert all(re.fullmatch(r"[−-]?\d+(\.\d+)?", t) for t in ticks), ticks
    drop_on_filters(page, listed(page).last, 1)
    expect(page.locator(".filter-card .filter-range input")).to_have_count(2)
    box_select(page)
    page.locator("#table-open").click()
    header = page.locator('#table .dt-large-colhead[title="x2"]')
    expect(header.locator(".dt-large-type")).to_have_text("f64")
    cells = table_cells(page, "x2")
    assert cells
    assert all(isinstance(float(c), float) for c in cells)
    assert errors == []


def test_a_flag_by_expression_of_datetimes_draws_a_date_axis(app_page: Page) -> None:
    """A flag of datetimes is listed with ``◷`` and draws a date axis on X (Issue #534)."""
    page = app_page
    errors = watch_errors(page)
    expect(page.locator("#columns .column").first).to_be_visible()
    place(page, "y", "y")
    create(page, "when", '(pl.datetime(2026, 1, 1) + pl.duration(hours=pl.col("x").clip(-100, 100).cast(pl.Int64))).dt.offset_by("1d")')
    expect(listed(page).last.locator(".column-type")).to_have_text("◷")
    place(page, "when", "x")
    assert page.evaluate("document.getElementById('plot')._fullLayout.xaxis.type") == "date"
    expect(page.locator("#plot .xtick text").first).to_contain_text("2026")
    assert errors == []
