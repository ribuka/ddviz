"""E2E: while the table covers the plot area, a click in the column list jumps the table to that column (Issue #509)."""

from __future__ import annotations

import re
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Page, Request, expect

from tests.e2e.test_saves import draw
from tests.e2e.test_scatter import box_select, place

pytestmark = pytest.mark.e2e


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Write x, y and 200 more numeric columns `c000 … c199` of 2000 rows: the table has 202 columns, past several chunks of 50."""
    rng = np.random.default_rng(0)
    n = 2000
    frame = pl.DataFrame(
        {
            "x": rng.normal(0, 1, n),
            "y": rng.normal(0, 1, n),
            **{f"c{i:03d}": rng.normal(0, 1, n) for i in range(200)},
        }
    )
    path = tmp_path / "wide.parquet"
    frame.write_parquet(path)
    return path


def search(page: Page, keyword: str) -> None:
    """Search the column list for `keyword` and wait until it lists that column alone."""
    page.locator("#columns .column-search").fill(keyword)
    expect(page.locator("#columns .column")).to_have_count(1)
    expect(page.locator("#columns .column .column-name")).to_have_text(keyword)


# The left edge of the lit header, its text, and the right edge of the row
# index's header, once a header is lit.
LIT = """() => {
  const lit = document.querySelectorAll("#table .tc.th.jump");
  if (lit.length === 0) return null;
  const index = document.querySelector("#table .tc.th.ti").getBoundingClientRect();
  return { count: lit.length, left: lit[0].getBoundingClientRect().left, indexRight: index.right };
}"""


def header_left(page: Page, name: str) -> float:
    """Return the left edge of the header that reads `name`."""
    header = page.locator("#table .tc.th").filter(has_text=re.compile(f"^{name}$"))
    expect(header).to_be_visible()
    return header.bounding_box()["x"]


def index_right(page: Page) -> float:
    """Return the right edge of the row index's header."""
    box = page.locator("#table .tc.th.ti").bounding_box()
    return box["x"] + box["width"]


def test_a_click_in_the_list_jumps_the_maximized_table_only(app_page: Page) -> None:
    """Maximized, a click scrolls the column right of the row index, lights its header and fetches its chunk; at its own height a click does nothing; a drag still places the column."""
    page = app_page
    # The list moves up when the count of its non-null rows ends (the line
    # of the count gets shorter): a drag meanwhile takes another column.
    expect(page.locator("#columns .column-count")).to_have_text("202 列中 202 件")
    draw(page)
    box_select(page)
    page.locator("#table-open").click()
    page.locator("#table .table-up").click()
    expect(page.locator("#table")).to_have_class(re.compile(r"\bmaximized\b"))

    search(page, "c150")
    with page.expect_request(
        lambda r: "/api/table?" in r.url and "col_offset=150" in r.url
    ):
        page.locator("#columns .column").click()
        # The header is lit for 1500ms: measured as soon as it is.
        lit = page.wait_for_function(LIT).json_value()
    assert lit["count"] == 1
    assert abs(lit["left"] - lit["indexRight"]) <= 1
    assert abs(header_left(page, "c150") - index_right(page)) <= 1

    positions: list[str] = []

    def asked(request: Request) -> None:
        if "/api/table/position" in request.url:
            positions.append(request.url)

    page.on("request", asked)
    page.locator("#table .table-down").click()
    expect(page.locator("#table")).not_to_have_class(re.compile(r"\bmaximized\b"))
    scroll = page.locator("#table .table-scroll")
    left = scroll.evaluate("(element) => element.scrollLeft")
    search(page, "c010")
    page.locator("#columns .column").click()
    assert scroll.evaluate("(element) => element.scrollLeft") == left

    page.locator("#table .table-up").click()
    expect(page.locator("#table")).to_have_class(re.compile(r"\bmaximized\b"))
    place(page, "c010", "color")
    # Many requests have come and gone since the click at the table's own
    # height: one of its position would have come too.
    assert positions == []
