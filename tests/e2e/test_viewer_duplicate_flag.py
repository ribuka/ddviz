"""E2E: the Viewer's Transform menu adds a flag of duplicates of two columns, tells once how to filter it, and the table's filter keeps the duplicated rows only (Issue #559)."""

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
# Rows 0 to 99 hold each key twice (0, 0, 1, 1, ...); rows 100 to 199 once.
DUPLICATED = 100


@pytest.fixture
def viewer_page(page: Page, tmp_path: Path) -> Iterator[Page]:
    """Open the Viewer's page, as ``--port`` serves it, on a file of 200 rows: ``key`` (the first 100 rows in pairs), ``group`` one value, ``n`` 0 to 199."""
    path = tmp_path / "table.parquet"
    keys = [i // 2 if i < DUPLICATED else i for i in range(ROWS)]
    pl.DataFrame({"key": keys, "group": ["g"] * ROWS, "n": list(range(ROWS))}).write_parquet(path)
    cache = tmp_path / "cache"
    cache.mkdir()
    with served(create_app(str(path), cache, TOKEN, 0, desktop=False)) as url:
        page.set_viewport_size({"width": 1100, "height": 700})
        page.goto(f"{url}/?token={TOKEN}")
        yield page
        page.close()


def _pick(page: Page, row: int, column: str) -> None:
    """Type `column` in the column field of `row` (from 0) and pick it from its list."""
    page.locator("[data-field='column']").nth(row).fill(column)
    page.locator(".viewer-column-list:not([hidden]) [role='option']", has_text=column).first.click()


def test_a_flag_of_duplicates_is_added_and_filters_the_duplicated_rows(viewer_page: Page) -> None:
    """Two columns picked make ``duplicated`` last, lit, with the message once; filtering it by ``duplicated`` keeps the 100 rows duplicated; the message's × closes it."""
    page = viewer_page
    expect(page.locator(".dt-large-index-count")).to_have_text("3 of 3 columns")
    notice = page.locator("#notice")
    expect(notice).to_be_hidden()
    page.get_by_role("button", name="Transform").click()
    page.get_by_role("menuitem", name="Flag duplicates…").click()
    dialog = page.locator(".viewer-duplicate-dialog")
    expect(dialog).to_be_visible()
    _pick(page, 0, "key")
    dialog.get_by_role("button", name="+ Add column").click()
    _pick(page, 1, "group")
    dialog.get_by_role("button", name="Create").click()
    expect(dialog).to_be_hidden()
    header = page.locator(".dt-large-head .dt-large-jump")
    expect(header).to_have_attribute("title", "duplicated")
    expect(page.locator(".dt-large-index-count")).to_have_text("4 of 4 columns")
    expect(notice).to_have_text('To see only the duplicated rows, filter "duplicated" by "duplicated" in its column menu.×')

    page.locator(".dt-large-head .dt-large-menu-button").last.click()
    # A text column's filter: its search keeps the rows that hold the words.
    page.get_by_label("Search duplicated").fill("duplicated")
    page.locator(".dt-large-filter-apply").click()
    expect(page.locator(".dt-large-corner")).to_have_attribute("title", f"{DUPLICATED} of {ROWS} rows")
    for row in (0, 1, 10):
        cell = page.locator(f"[role='row'][aria-rowindex='{row + 2}'] [role='gridcell'][aria-colindex='5']")
        expect(cell).to_have_text("duplicated")

    notice.get_by_role("button", name="Close").click()
    expect(notice).to_be_hidden()
