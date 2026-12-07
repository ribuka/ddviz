"""E2E: the Viewer's Transform menu adds a column by expression to the table, which shows it at its right end lit, and removes it (Issue #558)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Page, expect

from ddviewer.server.app import create_app
from tests.e2e.conftest import TOKEN, served

pytestmark = pytest.mark.e2e

ROWS = 200


@pytest.fixture
def viewer_page(page: Page, tmp_path: Path) -> Iterator[Page]:
    """Open the Viewer's page, as ``--port`` serves it, on a file of 200 rows: ``n`` 0 to 199, ``x`` its half, ``s`` text."""
    path = tmp_path / "table.parquet"
    pl.DataFrame({"n": list(range(ROWS)), "x": [i / 2 for i in range(ROWS)], "s": [f"r{i}" for i in range(ROWS)]}).write_parquet(path)
    cache = tmp_path / "cache"
    cache.mkdir()
    with served(create_app(str(path), cache, TOKEN, 0, desktop=False)) as url:
        page.set_viewport_size({"width": 1100, "height": 700})
        page.goto(f"{url}/?token={TOKEN}")
        yield page
        page.close()


def test_a_column_by_expression_is_added_shown_and_removed(viewer_page: Page) -> None:
    """A wrong expression is told with Create off; a right one adds the column last, lit, with its values and one more index item; Remove takes it away."""
    page = viewer_page
    expect(page.locator(".dt-large-index-count")).to_have_text("3 of 3 columns")
    page.get_by_role("button", name="Transform").click()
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

    page.get_by_role("button", name="Transform").click()
    page.get_by_role("menuitem", name="Added columns…").click()
    added = page.locator(".viewer-added-dialog")
    expect(added.locator(".viewer-added-row")).to_have_count(1)
    expect(added.locator(".viewer-added-row")).to_contain_text("twice")
    expect(added.locator(".viewer-added-row")).to_contain_text("Expression")
    expect(added.locator(".viewer-added-row")).to_contain_text('pl.col("x") * 4')
    added.get_by_role("button", name="Remove").click()
    expect(added.locator(".viewer-added-none")).to_have_text("No columns added.")
    added.get_by_role("button", name="Close").click()
    expect(page.locator(".dt-large-index-count")).to_have_text("3 of 3 columns")
    expect(page.locator(".dt-large-head")).not_to_contain_text("twice")
