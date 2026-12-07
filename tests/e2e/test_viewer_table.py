"""E2E: the Viewer's page shows the large table and its column index, whose single click scrolls the table to a column."""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Page, expect

from ddviewer.server.app import create_app
from tests.e2e.conftest import TOKEN, served

pytestmark = pytest.mark.e2e

COLUMNS = 60
ROWS = 2000


@pytest.fixture
def viewer_url(tmp_path: Path) -> Iterator[str]:
    """Serve a Parquet file of 2,000 rows and 60 columns ``col_00`` to ``col_59`` (cell ``<row>:<column>``) as ``--port`` does."""
    path = tmp_path / "wide.parquet"
    pl.DataFrame(
        {f"col_{c:02d}": [f"{r}:{c}" for r in range(ROWS)] for c in range(COLUMNS)}
    ).write_parquet(path)
    cache = tmp_path / "cache"
    cache.mkdir()
    # The port of the cookie's name is not the one served: the test's
    # browser opens one server, whose cookie this name is.
    with served(create_app(str(path), cache, TOKEN, 0, desktop=False)) as url:
        yield url


@pytest.fixture
def viewer_page(page: Page, viewer_url: str) -> Iterator[Page]:
    """Open the Viewer's page with the token; it closes before the server stops."""
    page.set_viewport_size({"width": 1100, "height": 700})
    page.goto(f"{viewer_url}/?token={TOKEN}")
    yield page
    page.close()


def test_the_table_shows_columns_and_rows(viewer_page: Page) -> None:
    """The rows' count, the first columns' headers and their cells; the index lists every column; no window buttons."""
    page = viewer_page
    # The count's digit grouping depends on the browser's locale.
    expect(page.locator(".dt-large-corner")).to_have_text(re.compile(r"^2\D?000 rows"))
    expect(page.locator(".dt-large-head [aria-colindex='2']")).to_contain_text("col_00")
    expect(page.get_by_role("gridcell", name="0:0", exact=True)).to_be_visible()
    expect(page.get_by_role("gridcell", name="1:1", exact=True)).to_be_visible()
    expect(page.locator(".dt-large-index-count")).to_have_text("60 of 60 columns")
    expect(page.locator("[data-action='open-file']")).to_be_hidden()


def test_a_click_in_the_index_scrolls_to_the_column_and_keeps_the_rows(viewer_page: Page) -> None:
    """The item found by the search puts its column right of the row numbers, lit, at the same vertical scroll."""
    page = viewer_page
    scroll = page.locator(".dt-large-scroll")
    expect(page.get_by_role("gridcell", name="0:0", exact=True)).to_be_visible()
    scroll.evaluate("(s) => { s.scrollTop = 840; }")
    expect(page.get_by_role("gridcell", name="30:0", exact=True)).to_be_visible()
    top = scroll.evaluate("(s) => s.scrollTop")
    page.locator(".dt-large-index-search").fill("col_4")
    expect(page.locator(".dt-large-index-count")).to_have_text("10 of 60 columns")
    page.locator(".dt-large-index-item", has_text="col_47").click()
    header = page.locator(".dt-large-head .dt-large-jump")
    expect(header).to_have_attribute("title", "col_47")
    expect(page.get_by_role("gridcell", name="30:47", exact=True)).to_be_visible()
    corner = page.locator(".dt-large-corner").bounding_box()
    assert header.bounding_box()["x"] == pytest.approx(corner["x"] + corner["width"], abs=1)
    assert scroll.evaluate("(s) => s.scrollTop") == top
