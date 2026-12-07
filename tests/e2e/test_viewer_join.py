"""E2E: the Viewer's Transform menu joins another file by keys, tells once the rows joined, lets a column by expression read the columns added and a flag of duplicates pick them, and Added columns removes the join (Issue #560)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Page, expect

from ddviewer.server.app import create_app
from tests.e2e.conftest import TOKEN, served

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
    cache = tmp_path / "cache"
    cache.mkdir()
    with served(create_app(str(path), cache, TOKEN, 0, desktop=False)) as url:
        page.set_viewport_size({"width": 1100, "height": 700})
        page.goto(f"{url}/?token={TOKEN}")
        yield page
        page.close()


def _pick(page: Page, row: int, column: str) -> None:
    """Type `column` in the column field `row` (from 0) and pick it from its list."""
    page.locator("[data-field='column']").nth(row).fill(column)
    page.locator(".viewer-column-list:not([hidden]) [role='option']", has_text=column).first.click()


def _cell(page: Page, row: int, column: int) -> object:
    """Return the cell of the table's `row` and `column` (both from 0)."""
    return page.locator(f"[role='row'][aria-rowindex='{row + 2}'] [role='gridcell'][aria-colindex='{column + 2}']")


def _menu_item(page: Page, name: str) -> object:
    """Open the Transform menu and return its item `name`."""
    page.get_by_role("button", name="Transform").click()
    return page.get_by_role("menuitem", name=name)


def test_a_join_by_keys_is_shown_read_by_other_transforms_and_removed(viewer_page: Page, joined_path: Path) -> None:
    """Loaded and joined by ``key`` = ``k``, the table has ``_joined`` and ``v`` last with the message once; Join… is off; a column by expression reads ``v`` and a flag of duplicates offers it; removing both gives the file's columns back and Join… on."""
    page = viewer_page
    expect(page.locator(".dt-large-index-count")).to_have_text("2 of 2 columns")
    _menu_item(page, "Join…").click()
    dialog = page.locator(".viewer-join-dialog")
    expect(dialog).to_be_visible()
    dialog.locator("[data-field='path']").fill(str(joined_path))
    dialog.get_by_role("button", name="Load").click()
    expect(dialog.locator("[data-field='info']")).to_have_text("11 rows, 2 columns")
    _pick(page, 0, "key")
    _pick(page, 1, "k")
    dialog.get_by_role("button", name="Join", exact=True).click()
    expect(dialog).to_be_hidden()
    expect(page.locator(".dt-large-index-count")).to_have_text("4 of 4 columns")
    expect(page.locator(".dt-large-head .dt-large-jump")).to_have_attribute("title", "_joined")
    expect(page.locator("#notice")).to_have_text("Joined 10 of 20 rows.×")
    expect(_cell(page, 2, 2)).to_have_text("both")
    expect(_cell(page, 3, 2)).to_have_text("left_only")
    expect(_cell(page, 2, 3)).to_have_text("20")
    item = _menu_item(page, "Join…")
    expect(item).to_be_disabled()
    expect(item).to_have_attribute("title", "Remove the current join first.")
    page.keyboard.press("Escape")

    _menu_item(page, "Add column by expression…").click()
    expression = page.locator(".viewer-expression-dialog")
    expression.locator("[data-field='name']").fill("w")
    expression.locator("[data-field='expr']").fill('pl.col("v") + 1')
    create = expression.get_by_role("button", name="Create")
    expect(create).to_be_enabled()
    create.click()
    expect(expression).to_be_hidden()
    expect(page.locator(".dt-large-index-count")).to_have_text("5 of 5 columns")
    expect(_cell(page, 4, 4)).to_have_text("41")

    _menu_item(page, "Flag duplicates…").click()
    duplicates = page.locator(".viewer-duplicate-dialog")
    duplicates.locator("[data-field='column']").fill("v")
    expect(page.locator(".viewer-column-list:not([hidden]) [role='option']", has_text="v").first).to_have_text("v")
    duplicates.get_by_role("button", name="Cancel").click()

    _menu_item(page, "Added columns…").click()
    added = page.locator(".viewer-added-dialog")
    expect(added.locator(".viewer-added-row").first).to_contain_text(f"{joined_path} (by keys: key = k)")
    added.locator(".viewer-added-row[data-id='2']").get_by_role("button", name="Remove").click()
    expect(added.locator(".viewer-added-row")).to_have_count(1)
    added.locator(".viewer-added-row[data-id='1']").get_by_role("button", name="Remove").click()
    expect(added.locator(".viewer-added-none")).to_have_text("No columns added.")
    added.get_by_role("button", name="Close").click()
    expect(page.locator(".dt-large-index-count")).to_have_text("2 of 2 columns")
    expect(_menu_item(page, "Join…")).to_be_enabled()
