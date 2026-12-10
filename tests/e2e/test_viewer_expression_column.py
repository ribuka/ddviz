"""E2E: the Viewer's `…` menu adds a column by expression to the table, which shows it at its right end lit, and the right-click menu of its header removes it (Issue #558, #577); the right-click menu transforms a column in place and removes the transform (Issue #578)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import viewer_opened

pytestmark = pytest.mark.e2e

ROWS = 200


@pytest.fixture
def viewer_page(page: Page, tmp_path: Path) -> Iterator[Page]:
    """Open the Viewer's page, as ``--port`` serves it, on a file of 200 rows: ``n`` 0 to 199, ``x`` its half, ``s`` text."""
    path = tmp_path / "table.parquet"
    pl.DataFrame({"n": list(range(ROWS)), "x": [i / 2 for i in range(ROWS)], "s": [f"r{i}" for i in range(ROWS)]}).write_parquet(path)
    with viewer_opened(page, path, tmp_path) as opened:
        yield opened


def test_a_column_by_expression_is_added_shown_and_removed(viewer_page: Page) -> None:
    """A wrong expression is told with Create off; a right one adds the column last, lit, with its values and one more index item that tells its expression; the right-click menu of its header removes it."""
    page = viewer_page
    expect(page.locator(".dt-large-index-count")).to_have_text("3 of 3 columns")
    page.get_by_role("button", name="Menu", exact=True).click()
    page.get_by_role("menuitem", name="Add column by expression…").click()
    dialog = page.locator(".viewer-expression-dialog")
    expect(dialog).to_be_visible()
    create = dialog.get_by_role("button", name="Create")
    dialog.locator("[data-field='name']").fill("twice")
    expression = dialog.locator("[data-field='expr']")
    expression.fill('pl.col("q") * 2')
    expect(dialog.locator(".viewer-transform-problem")).to_have_text("Column not found: q")
    expect(create).to_be_disabled()
    expression.fill('pl.col("x") * 4')
    expect(create).to_be_enabled()
    create.click()
    expect(dialog).to_be_hidden()
    header = page.locator(".dt-large-head .dt-large-jump")
    expect(header).to_have_attribute("title", "twice")
    for row in (0, 3, 7):
        cell = page.locator(f"[role='row'][aria-rowindex='{row + 2}'] [role='gridcell'][aria-colindex='5']")
        expect(cell).to_have_text(str(row * 2))
    expect(page.locator(".dt-large-index-count")).to_have_text("4 of 4 columns")

    item = page.locator(".dt-large-index-item").filter(has=page.get_by_text("twice", exact=True))
    expect(item).to_have_attribute("title", re.compile(re.escape('Expression: pl.col("x") * 4')))
    page.locator(".dt-large-colhead[title='twice']").click(button="right")
    page.get_by_role("menuitem", name="Remove").click()
    expect(page.locator(".dt-large-index-count")).to_have_text("3 of 3 columns")
    expect(page.locator(".dt-large-head")).not_to_contain_text("twice")


def test_a_column_is_transformed_in_place_and_the_remove_gives_it_back(viewer_page: Page) -> None:
    """The right-click menu of a header transforms its column by an expression: the values double in the same place, the index item tells the expression; `Remove` gives the values back (Issue #578)."""
    page = viewer_page
    expect(page.locator(".dt-large-index-count")).to_have_text("3 of 3 columns")
    page.locator(".dt-large-colhead[title='n']").click(button="right")
    page.get_by_role("menuitem", name="Transform column…").click()
    dialog = page.locator(".viewer-replace-dialog")
    expect(dialog.get_by_role("heading")).to_have_text('Transform "n"')
    expression = dialog.locator("[data-field='expr']")
    expect(expression).to_have_value('pl.col("n")')
    apply = dialog.get_by_role("button", name="Apply")
    expression.fill('pl.col("n") * 2')
    expect(apply).to_be_enabled()
    apply.click()
    expect(dialog).to_be_hidden()

    def cells(values: list[int]) -> None:
        for row, value in zip((0, 3, 7), values, strict=True):
            expect(page.locator(f"[role='row'][aria-rowindex='{row + 2}'] [role='gridcell'][aria-colindex='2']")).to_have_text(str(value))

    cells([0, 6, 14])
    expect(page.locator(".dt-large-index-count")).to_have_text("3 of 3 columns")
    item = page.locator(".dt-large-index-item").filter(has=page.get_by_text("n", exact=True))
    expect(item).to_have_attribute("title", re.compile(re.escape('Transformed: pl.col("n") * 2')))
    page.locator(".dt-large-colhead[title='n']").click(button="right")
    page.get_by_role("menuitem", name="Remove").click()
    cells([0, 3, 7])
    expect(item).not_to_have_attribute("title", re.compile("Transformed"))
