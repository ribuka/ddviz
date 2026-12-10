"""E2E: the Viewer's `…` menu filters the table's rows by an expression, told above the table, kept after a transform, and cleared; a filter that reads a column removed is dropped with a message (Issue #579)."""

from __future__ import annotations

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
    """Open the Viewer's page, as ``--port`` serves it, on a file of 200 rows: ``n`` 0 to 199, ``s`` text."""
    path = tmp_path / "table.parquet"
    pl.DataFrame({"n": list(range(ROWS)), "s": [f"r{i}" for i in range(ROWS)]}).write_parquet(path)
    with viewer_opened(page, path, tmp_path) as opened:
        yield opened


def _expect_rows(page: Page, rows: int) -> None:
    """Wait until the table has `rows` rows (its grid counts the header row too)."""
    expect(page.get_by_role("grid")).to_have_attribute("aria-rowcount", str(rows + 1))


def _filter(page: Page, text: str) -> None:
    """Filter the rows by `text` from the `…` menu: type it, wait for its check, and Apply."""
    page.get_by_role("button", name="Menu", exact=True).click()
    page.get_by_role("menuitem", name="Filter rows by expression…").click()
    dialog = page.locator(".viewer-filter-dialog")
    dialog.locator("[data-field='expr']").fill(text)
    apply = dialog.get_by_role("button", name="Apply")
    expect(apply).to_be_enabled()
    apply.click()
    expect(dialog).to_be_hidden()


def _add_column(page: Page, name: str, text: str) -> None:
    """Add a column by expression from the `…` menu."""
    page.get_by_role("button", name="Menu", exact=True).click()
    page.get_by_role("menuitem", name="Add column by expression…").click()
    dialog = page.locator(".viewer-expression-dialog")
    dialog.locator("[data-field='name']").fill(name)
    dialog.locator("[data-field='expr']").fill(text)
    create = dialog.get_by_role("button", name="Create")
    expect(create).to_be_enabled()
    create.click()
    expect(dialog).to_be_hidden()


def test_a_filter_is_applied_told_kept_after_a_transform_and_cleared(viewer_page: Page) -> None:
    """A filter keeps its rows and is told above the table; a column added keeps it; Edit shows it; Clear gives every row back."""
    page = viewer_page
    _expect_rows(page, ROWS)
    _filter(page, '(pl.col("n") < 5) | (pl.col("s") == "r150")')
    _expect_rows(page, 6)
    line = page.locator("#row-filter")
    expect(line.locator(".viewer-row-filter-text")).to_have_text('Rows filtered by: (pl.col("n") < 5) | (pl.col("s") == "r150")')
    expect(page.locator("[role='row'][aria-rowindex='7'] [role='gridcell'][aria-colindex='2']")).to_have_text("150")

    _add_column(page, "twice", 'pl.col("n") * 2')
    expect(page.locator(".dt-large-index-count")).to_have_text("3 of 3 columns")
    _expect_rows(page, 6)
    expect(line).to_be_visible()

    line.get_by_role("button", name="Edit").click()
    dialog = page.locator(".viewer-filter-dialog")
    expect(dialog.locator("[data-field='expr']")).to_have_value('(pl.col("n") < 5) | (pl.col("s") == "r150")')
    dialog.get_by_role("button", name="Cancel").click()
    line.get_by_role("button", name="Clear").click()
    _expect_rows(page, ROWS)
    expect(line).to_be_hidden()


def test_a_filter_reading_a_column_removed_is_dropped_with_its_message(viewer_page: Page) -> None:
    """Removing the column the filter reads makes the table again without the filter: every row, the line hidden, and the message above the table."""
    page = viewer_page
    _add_column(page, "twice", 'pl.col("n") * 2')
    _filter(page, 'pl.col("twice") >= 390')
    _expect_rows(page, 5)
    page.locator(".dt-large-colhead[title='twice']").click(button="right")
    page.get_by_role("menuitem", name="Remove").click()
    expect(page.locator(".dt-large-index-count")).to_have_text("2 of 2 columns")
    _expect_rows(page, ROWS)
    expect(page.locator("#row-filter")).to_be_hidden()
    expect(page.locator("#notice")).to_contain_text("The expression filter was cleared: Column not found: twice")


def test_a_filter_that_fails_on_the_values_is_dropped_with_its_message(viewer_page: Page) -> None:
    """A strict cast of text passes the dialog's check (it reads no row) but fails on the rows: the table keeps every row, the line stays hidden, and the message tells why."""
    page = viewer_page
    _filter(page, 'pl.col("s").cast(pl.Int64) > 0')
    expect(page.locator("#notice")).to_contain_text("The expression filter was cleared: The expression filter cannot be used: ")
    expect(page.locator("#row-filter")).to_be_hidden()
    _expect_rows(page, ROWS)
