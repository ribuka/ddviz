"""E2E: the Viewer's Save as… writes the table with a column by expression to a Parquet file, tells it once, and asks before replacing a file (Issue #561)."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Page, expect

from ddviewer.server.app import create_app
from tests.e2e.conftest import TOKEN, served

pytestmark = pytest.mark.e2e

ROWS = 1500


@pytest.fixture
def viewer_page(page: Page, tmp_path: Path) -> Iterator[Page]:
    """Open the Viewer's page, as ``--port`` serves it, on a file of 1,500 rows: ``n`` 0 to 1,499."""
    path = tmp_path / "data" / "table.parquet"
    path.parent.mkdir()
    pl.DataFrame({"n": list(range(ROWS))}).write_parquet(path)
    cache = tmp_path / "cache"
    cache.mkdir()
    with served(create_app(str(path), cache, TOKEN, 0, desktop=False)) as url:
        page.set_viewport_size({"width": 1100, "height": 700})
        page.goto(f"{url}/?token={TOKEN}")
        yield page
        page.close()


def _open(page: Page, name: str) -> None:
    """Open the Transform menu and pick its item `name`."""
    page.get_by_role("button", name="Transform").click()
    page.get_by_role("menuitem", name=name).click()


def test_save_as_writes_the_table_and_asks_before_replacing(viewer_page: Page, tmp_path: Path) -> None:
    """After a column by expression, Save as… offers the file beside the opened one, writes the path typed with the column and tells it once; the same path again asks Replace it?, and Cancel writes nothing."""
    page = viewer_page
    _open(page, "Add column by expression…")
    expression = page.locator(".viewer-expression-dialog")
    expression.locator("[data-field='name']").fill("twice")
    expression.locator("[data-field='expr']").fill('pl.col("n") * 2')
    expect(expression.get_by_role("button", name="Create")).to_be_enabled()
    expression.get_by_role("button", name="Create").click()
    expect(page.locator(".dt-large-index-count")).to_have_text("2 of 2 columns")

    _open(page, "Save as…")
    dialog = page.locator(".viewer-save-dialog")
    path = dialog.locator("[data-field='path']")
    expect(path).to_have_value(str(tmp_path / "data" / "table_transformed.parquet"))
    expect(dialog.get_by_role("button", name="Browse…")).to_be_hidden()
    saved = tmp_path / "out.parquet"
    path.fill(str(saved))
    dialog.get_by_role("button", name="Save").click()
    expect(dialog).to_be_hidden()
    expect(page.locator("#notice")).to_have_text(f"Saved 1,500 rows to {saved}.×")
    written = pl.read_parquet(saved)
    assert written.columns == ["n", "twice"]
    assert written["twice"].to_list() == [2 * i for i in range(ROWS)]
    before = (saved.stat().st_mtime_ns, saved.read_bytes())

    _open(page, "Save as…")
    path.fill(str(saved))
    dialog.get_by_role("button", name="Save").click()
    expect(dialog.locator("[data-field='question']")).to_have_text(f'"{saved}" exists. Replace it?')
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog.locator("[data-field='question']")).to_be_hidden()
    expect(dialog.get_by_role("button", name="Save")).to_be_visible()
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_be_hidden()
    assert (saved.stat().st_mtime_ns, saved.read_bytes()) == before
    assert list(tmp_path.glob("*.tmp")) == []
