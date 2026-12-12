"""E2E: while the table covers the plot area, a click in the column list jumps the table to that column (Issue #509), the table of the selected rows or of every row (Issue #545)."""

from __future__ import annotations

import re
from collections.abc import Callable
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Page, Request, Route, expect

from tests.e2e.test_saves import draw, held_one
from tests.e2e.test_scatter import box_select, drop_on_filters, wait_idle
from tests.e2e.test_selection_table import is_read

pytestmark = pytest.mark.e2e

JUMPABLE = re.compile(r"\bjumpable\b")
MAXIMIZED = re.compile(r"\bmaximized\b")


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


# The left edge of the lit header and its name, the right edge of the
# corner over the row numbers, and the vertical scroll, once a header is lit.
LIT = """() => {
  const lit = document.querySelectorAll("#table .dt-large-colhead.dt-large-jump");
  if (lit.length === 0) return null;
  const corner = document.querySelector("#table .dt-large-corner").getBoundingClientRect();
  return {
    count: lit.length,
    name: lit[0].getAttribute("title"),
    left: lit[0].getBoundingClientRect().left,
    indexRight: corner.right,
    scrollTop: document.querySelector("#table .dt-large-scroll").scrollTop,
  };
}"""

# Records, in `window.lit`, the times a header of the table starts and stops
# being lit.
WATCH_LIT = """() => {
  window.lit = [];
  const head = document.querySelector("#table .dt-large-head");
  let on = false;
  new MutationObserver(() => {
    const now = head.querySelector(".dt-large-jump") !== null;
    if (now !== on) window.lit.push(performance.now());
    on = now;
  }).observe(head, { subtree: true, attributes: true, attributeFilter: ["class"], childList: true });
}"""


def positions_asked(page: Page) -> list[str]:
    """Record the column names the page asks the table's position of, from now on."""
    asked: list[str] = []

    def record(request: Request) -> None:
        if "/api/table/position" in request.url:
            asked.append(request.url.split("column=", 1)[1])

    page.on("request", record)
    return asked


def scroll_place(page: Page) -> list[float]:
    """Return the table's scroll, left and top."""
    return page.locator("#table .dt-large-scroll").evaluate("(s) => [s.scrollLeft, s.scrollTop]")


def reads_column(position: int) -> Callable[[Request], bool]:
    """Return whether a request is a read of the table whose columns hold `position`."""

    def check(request: Request) -> bool:
        if not is_read(request):
            return False
        start, stop = request.post_data_json["columns"]
        return start <= position < stop

    return check


def maximized(page: Page) -> None:
    """Draw, select a box, and raise its table over the whole builder, its first rows drawn."""
    # The list moves up when the count of its non-null rows ends (the line
    # of the count gets shorter): a drag meanwhile takes another column.
    expect(page.locator("#columns .column-count")).to_have_text("202 of 202 columns")
    draw(page)
    box_select(page)
    page.locator("#table-open").click()
    page.locator("#table .table-up").click()
    expect(page.locator("#table")).to_have_class(re.compile(r"\bmaximized\b"))
    expect(page.locator("#table .dt-large-cell").first).to_be_visible()


def test_a_click_in_the_list_jumps_the_maximized_table_only(app_page: Page) -> None:
    """Maximized, a click scrolls the column right of the row numbers, keeps the rows, lights its header for 1500ms and reads its cells; at its own height or folded, or without a selection, a click asks nothing."""
    page = app_page
    maximized(page)
    expect(page.locator("#columns .column-list")).to_have_class(re.compile(r"\bjumpable\b"))
    page.locator("#table .dt-large-scroll").evaluate("(s) => { s.scrollTop = 200; }")
    top = scroll_place(page)[1]
    page.evaluate(WATCH_LIT)

    search(page, "c150")
    with page.expect_request(reads_column(152)):
        page.locator("#columns .column").click()
        lit = page.wait_for_function(LIT).json_value()
    assert (lit["count"], lit["name"]) == (1, "c150")
    assert abs(lit["left"] - lit["indexRight"]) <= 1
    assert lit["scrollTop"] == top
    # The light goes out 1500ms after it came on.
    page.wait_for_function("() => window.lit.length === 2")
    on, off = page.evaluate("() => window.lit")
    assert 1400 <= off - on <= 2500

    asked = positions_asked(page)
    page.locator("#table .table-down").click()
    expect(page.locator("#table")).not_to_have_class(re.compile(r"\b(maximized|collapsed)\b"))
    expect(page.locator("#columns .column-list")).not_to_have_class(re.compile(r"\bjumpable\b"))
    place_before = scroll_place(page)
    search(page, "c010")
    page.locator("#columns .column").click()
    assert scroll_place(page) == place_before
    page.locator("#table .table-down").click()
    expect(page.locator("#table-open")).to_be_visible()
    page.locator("#columns .column").click()

    # Without a selection: a click beside the box drops it.
    stage = page.locator("#stage").bounding_box()
    with page.expect_request(lambda r: "/api/selection" in r.url and r.method == "DELETE"):
        page.mouse.click(stage["x"] + stage["width"] / 2 - 120, stage["y"] + stage["height"] / 2)
    expect(page.locator("#table-open")).to_be_hidden()
    page.locator("#columns .column").click()
    # Many requests have come and gone since the clicks: one of a position
    # would have come too.
    wait_idle(page)
    assert asked == []


def test_the_later_click_wins_and_a_right_click_does_not_jump(app_page: Page) -> None:
    """Of two clicks whose answers come in the other order, the later click's column is scrolled to; a drag still drops a column on the filter pane; a right click opens the column's menu and asks no position."""
    page = app_page
    maximized(page)
    held: list[Route] = []

    def hold_first(route: Route) -> None:
        if "c150" in route.request.url:
            held.append(route)
        else:
            route.continue_()

    page.route("**/api/table/position?*", hold_first)
    search(page, "c150")
    page.locator("#columns .column").click()
    first = held_one(page, held)
    search(page, "c010")
    page.locator("#columns .column").click()
    lit = page.wait_for_function(LIT).json_value()
    assert lit["name"] == "c010"
    left = scroll_place(page)[0]
    with page.expect_response("**/api/table/position?*"):
        first.continue_()
    wait_idle(page)
    assert scroll_place(page)[0] == left
    page.unroute("**/api/table/position?*")

    asked = positions_asked(page)
    page.locator("#columns .column").click(button="right")
    expect(page.locator(".scale-menu")).to_be_visible()
    page.keyboard.press("Escape")
    wait_idle(page)
    assert asked == []

    # A drag still drops the column: on the filter pane, since the table
    # maximized covers the zones of the roles (Issue #629).
    drop_on_filters(page, page.locator("#columns .column"), 1)


def test_a_click_jumps_the_maximized_table_of_every_row_only(app_page: Page) -> None:
    """The table of every row, opened by the activity bar before any graph, jumps the same way: maximized, a click scrolls the column right of the row numbers and lights its header, asking its position with the table's registration; at its own height a click asks nothing."""
    page = app_page
    expect(page.locator("#columns .column-count")).to_have_text("202 of 202 columns")
    page.locator(".activity-table").click()
    expect(page.locator("#table .dt-large-corner")).to_have_attribute("title", "2000 rows")
    asked = positions_asked(page)
    search(page, "c150")
    page.locator("#columns .column").click()
    expect(page.locator("#columns .column-list")).not_to_have_class(JUMPABLE)

    page.locator("#table .table-up").click()
    expect(page.locator("#table")).to_have_class(MAXIMIZED)
    expect(page.locator("#table .dt-large-cell").first).to_be_visible()
    expect(page.locator("#columns .column-list")).to_have_class(JUMPABLE)
    with page.expect_request(reads_column(152)), page.expect_request("**/api/table/position?*") as position:
        page.locator("#columns .column").click()
        lit = page.wait_for_function(LIT).json_value()
    assert (lit["count"], lit["name"]) == (1, "c150")
    assert abs(lit["left"] - lit["indexRight"]) <= 1
    assert "mode=all" in position.value.url
    # The table Load opened (Issue #629) was the first registration.
    assert asked == ["c150&mode=all&generation=2"]


def test_the_table_of_load_jumps_at_once(loaded_page: Page) -> None:
    """The table of every row that Load opens maximized (Issue #629) jumps from the start: a click in the column list scrolls the column right of the row numbers and lights its header, with no change of the filter or the height before."""
    page = loaded_page
    expect(page.locator("#table")).to_have_class(MAXIMIZED)
    expect(page.locator("#columns .column-list")).to_have_class(JUMPABLE)
    expect(page.locator("#table .dt-large-cell").first).to_be_visible()
    search(page, "c150")
    with page.expect_request(reads_column(152)), page.expect_request("**/api/table/position?*") as position:
        page.locator("#columns .column").click()
        lit = page.wait_for_function(LIT).json_value()
    assert (lit["count"], lit["name"]) == (1, "c150")
    assert abs(lit["left"] - lit["indexRight"]) <= 1
    assert "generation=1" in position.value.url
