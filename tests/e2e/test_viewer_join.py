"""E2E: the Viewer's `…` menu joins another file by keys, tells once the rows joined, lets a column by expression read the columns added and a flag of duplicates pick them, and the right-click menu of a column removes the join (Issue #560, #577); `Added columns only` keeps the added columns in the index (Issue #577)."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.conftest import pick_column, viewer_opened

pytestmark = pytest.mark.e2e

ROWS = 20


@pytest.fixture
def joined_path(tmp_path: Path) -> Path:
    """Write the joined table: ``k`` 0, 2, 4, ..., 18 then 100 (Int32) and ``v`` k * 10."""
    keys = [*range(0, ROWS, 2), 100]
    path = tmp_path / "joined.parquet"
    pl.DataFrame({"k": keys, "v": [k * 10.0 for k in keys]}, schema={"k": pl.Int32, "v": pl.Float64}).write_parquet(path)
    return path


@pytest.fixture
def viewer_page(page: Page, tmp_path: Path) -> Iterator[Page]:
    """Open the Viewer's page, as ``--port`` serves it, on a file of 20 rows: ``key`` 0 to 19 and ``n`` the same."""
    path = tmp_path / "table.parquet"
    pl.DataFrame({"key": list(range(ROWS)), "n": list(range(ROWS))}).write_parquet(path)
    with viewer_opened(page, path, tmp_path) as opened:
        yield opened


def _cell(page: Page, row: int, column: int) -> object:
    """Return the cell of the table's `row` and `column` (both from 0)."""
    return page.locator(f"[role='row'][aria-rowindex='{row + 2}'] [role='gridcell'][aria-colindex='{column + 2}']")


def _index_item(page: Page, name: str) -> Locator:
    """Return the column index's item of the column `name`."""
    return page.locator(".dt-large-index-item").filter(has=page.locator(".dt-large-index-name").get_by_text(name, exact=True))


def _remove_item(page: Page, column: Locator) -> Locator:
    """Right-click `column` (a header cell or an index item) and return its menu's `Remove`."""
    column.click(button="right")
    return page.get_by_role("menuitem", name="Remove")


def _menu_item(page: Page, name: str) -> object:
    """Open the `…` menu and return its item `name`."""
    page.get_by_role("button", name="Menu", exact=True).click()
    return page.get_by_role("menuitem", name=name)


def _join(page: Page, joined_path: Path) -> None:
    """Join `joined_path` by ``key`` = ``k`` from the `…` menu."""
    _menu_item(page, "Join…").click()
    dialog = page.locator(".viewer-join-dialog")
    expect(dialog).to_be_visible()
    dialog.locator("[data-field='path']").fill(str(joined_path))
    dialog.get_by_role("button", name="Load").click()
    expect(dialog.locator("[data-field='info']")).to_have_text("11 rows, 2 columns")
    pick_column(page, 0, "key")
    pick_column(page, 1, "k")
    dialog.get_by_role("button", name="Join", exact=True).click()
    expect(dialog).to_be_hidden()
    expect(page.locator(".dt-large-index-count")).to_have_text("4 of 4 columns")


def _add_w(page: Page) -> None:
    """Add the column ``w`` = ``v`` + 1 from the `…` menu."""
    _menu_item(page, "Add column by expression…").click()
    expression = page.locator(".viewer-expression-dialog")
    expression.locator("[data-field='name']").fill("w")
    expression.locator("[data-field='expr']").fill('pl.col("v") + 1')
    create = expression.get_by_role("button", name="Create")
    expect(create).to_be_enabled()
    create.click()
    expect(expression).to_be_hidden()
    expect(page.locator(".dt-large-index-count")).to_have_text("5 of 5 columns")


def test_a_join_by_keys_is_shown_read_by_other_transforms_and_removed(viewer_page: Page, joined_path: Path) -> None:
    """Loaded and joined by ``key`` = ``k``, the table has ``_joined`` and ``v`` last with the message once; Join… is off; a column by expression reads ``v`` and a flag of duplicates offers it; removing both (the right-click menu of their headers) gives the file's columns back and Join… on."""
    page = viewer_page
    expect(page.locator(".dt-large-index-count")).to_have_text("2 of 2 columns")
    _join(page, joined_path)
    expect(page.locator(".dt-large-head .dt-large-jump")).to_have_attribute("title", "_joined")
    expect(page.locator("#notice")).to_have_text("Joined 10 of 20 rows.×")
    expect(_cell(page, 2, 2)).to_have_text("both")
    expect(_cell(page, 3, 2)).to_have_text("left_only")
    expect(_cell(page, 2, 3)).to_have_text("20")
    item = _menu_item(page, "Join…")
    expect(item).to_be_disabled()
    expect(item).to_have_attribute("title", "Remove the current join first.")
    page.keyboard.press("Escape")

    _add_w(page)
    expect(_cell(page, 4, 4)).to_have_text("41")

    _menu_item(page, "Flag duplicates…").click()
    duplicates = page.locator(".viewer-duplicate-dialog")
    duplicates.locator("[data-field='column']").fill("v")
    expect(page.locator(".viewer-column-list:popover-open [role='option']", has_text="v").first).to_have_text("v")
    duplicates.get_by_role("button", name="Cancel").click()

    _remove_item(page, page.locator(".dt-large-colhead[title='w']")).click()
    expect(page.locator(".dt-large-index-count")).to_have_text("4 of 4 columns")
    _remove_item(page, page.locator(".dt-large-colhead[title='_joined']")).click()
    expect(page.locator(".dt-large-index-count")).to_have_text("2 of 2 columns")
    expect(_menu_item(page, "Join…")).to_be_enabled()


def test_added_columns_only_and_the_right_click_remove(viewer_page: Page, joined_path: Path) -> None:
    """With a join and a column by expression: ``Added columns only`` keeps the three added columns in the index, which tell their transforms; Remove is off on a column of the file; the join is refused while ``w`` reads it, told above the table; ``w``'s header removes it; an index item of the join removes both of its columns, and the checkbox goes off."""
    page = viewer_page
    only = page.get_by_label("Added columns only")
    expect(only).to_be_disabled()
    _join(page, joined_path)
    _add_w(page)
    # The table scrolled to ``w``: the file's ``key`` is right-clicked in the index.
    remove = _remove_item(page, _index_item(page, "key"))
    expect(remove).to_be_disabled()
    expect(remove).to_have_attribute("title", "Only added or transformed columns can be removed.")
    page.keyboard.press("Escape")
    expect(only).to_be_enabled()
    only.check()
    expect(page.locator(".dt-large-index-count")).to_have_text("3 of 5 columns")
    expect(page.locator(".dt-large-index-name")).to_have_text(["_joined", "v", "w"])
    expect(_index_item(page, "v")).to_have_attribute("title", re.compile(re.escape(f"Join: {joined_path} (by keys: key = k)")))
    expect(_index_item(page, "w")).to_have_attribute("title", re.compile(re.escape('Expression: pl.col("v") + 1')))

    _remove_item(page, _index_item(page, "_joined")).click()
    expect(page.locator("#notice")).to_contain_text("Remove it first.")
    expect(page.locator(".dt-large-index-count")).to_have_text("3 of 5 columns")

    _remove_item(page, page.locator(".dt-large-colhead[title='w']")).click()
    expect(page.locator(".dt-large-index-count")).to_have_text("2 of 4 columns")
    expect(page.locator("#notice")).to_be_hidden()
    expect(only).to_be_checked()
    _remove_item(page, _index_item(page, "v")).click()
    expect(page.locator(".dt-large-index-count")).to_have_text("2 of 2 columns")
    expect(only).to_be_disabled()
    expect(only).not_to_be_checked()
