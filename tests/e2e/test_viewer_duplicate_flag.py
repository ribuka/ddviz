"""E2E: the Viewer's `…` menu adds a flag of duplicates of two columns, tells once how to filter it, and the table's filter keeps the duplicated rows only (Issue #559)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.conftest import pick_column, viewer_opened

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
    with viewer_opened(page, path, tmp_path) as opened:
        yield opened


def test_a_flag_of_duplicates_is_added_and_filters_the_duplicated_rows(viewer_page: Page) -> None:
    """Two columns picked make ``duplicated`` last, lit, with the message once; filtering it by ``duplicated`` keeps the 100 rows duplicated; the message's × closes it."""
    page = viewer_page
    expect(page.locator(".dt-large-index-count")).to_have_text("3 of 3 columns")
    notice = page.locator("#notice")
    expect(notice).to_be_hidden()
    page.get_by_role("button", name="Menu", exact=True).click()
    page.get_by_role("menuitem", name="Flag duplicates…").click()
    dialog = page.locator(".viewer-duplicate-dialog")
    expect(dialog).to_be_visible()
    pick_column(page, 0, "key")
    dialog.get_by_role("button", name="+ Add column").click()
    pick_column(page, 1, "group")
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


def test_the_dialog_is_440px_wide_with_its_values_on_one_line_and_join_stays_640px(viewer_page: Page) -> None:
    """In a window 1200px wide, Flag duplicates… is 440px wide with no horizontal scroll and its two values side by side, each 80px wide or more; Join… stays 640px (Issue #574)."""
    page = viewer_page
    page.set_viewport_size({"width": 1200, "height": 700})
    page.get_by_role("button", name="Menu", exact=True).click()
    page.get_by_role("menuitem", name="Flag duplicates…").click()
    dialog = page.locator(".viewer-duplicate-dialog")
    expect(dialog).to_be_visible()
    assert dialog.evaluate("(d) => getComputedStyle(d).width") == "440px"
    assert dialog.evaluate("(d) => d.scrollWidth <= d.clientWidth")
    duplicated = dialog.locator("[data-field='duplicated']").bounding_box()
    unique = dialog.locator("[data-field='unique']").bounding_box()
    assert duplicated is not None and unique is not None
    assert duplicated["y"] == unique["y"]
    assert duplicated["width"] >= 80 and unique["width"] >= 80
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_be_hidden()

    page.get_by_role("button", name="Menu", exact=True).click()
    page.get_by_role("menuitem", name="Join…").click()
    join = page.locator(".viewer-join-dialog")
    expect(join).to_be_visible()
    assert join.evaluate("(d) => getComputedStyle(d).width") == "640px"
