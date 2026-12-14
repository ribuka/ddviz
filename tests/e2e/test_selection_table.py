"""E2E: the table of the selected rows is awesome-datatable's large table (Issue #544): every selected row by its row number, the plot's columns first, a sort within the selected rows, and nothing read while folded."""

from __future__ import annotations

import re
from urllib.parse import urlparse

import pytest
from playwright.sync_api import Locator, Page, Request, expect

from tests.e2e.test_scatter import box_select, place, wait_idle

pytestmark = pytest.mark.e2e

# The requests of the large table's reads and summaries.
TABLE_READS = re.compile(r"/api/table/(info|read|stats)(\?|$)")


def is_read(request: Request) -> bool:
    """Return whether `request` is a read of the large table (its URL carries the table's id)."""
    return urlparse(request.url).path == "/api/table/read"

# The cells of the column headed `name` in the rows drawn, top first (a
# missing value is null); null while a cell or the column is not drawn yet.
CELLS = """(name) => {
  const body = document.querySelector("#table .table-body");
  const head = [...body.querySelectorAll(".dt-large-colhead")]
    .find((h) => h.querySelector(".dt-large-name").textContent === name);
  if (!head) return null;
  const column = head.getAttribute("aria-colindex");
  const rows = [...body.querySelectorAll(".dt-large-row:not(.dt-large-head)")]
    .sort((a, b) => Number(a.getAttribute("aria-rowindex")) - Number(b.getAttribute("aria-rowindex")));
  const cells = rows.map((row) => row.querySelector(`.dt-large-cell[aria-colindex="${column}"]`));
  if (cells.length === 0 || cells.some((cell) => !cell || cell.classList.contains("dt-large-pending"))) return null;
  return cells.map((cell) => (cell.classList.contains("dt-large-null") ? null : cell.textContent));
}"""

# The row numbers of the rows drawn and their place in the table (their
# `aria-rowindex`, 2 for the first row), top first; null while one is not
# drawn yet.
INDEX = """() => {
  const rows = [...document.querySelectorAll("#table .table-body .dt-large-row:not(.dt-large-head)")]
    .sort((a, b) => Number(a.getAttribute("aria-rowindex")) - Number(b.getAttribute("aria-rowindex")));
  const found = rows.map((row) => [row.querySelector(".dt-large-index").textContent, Number(row.getAttribute("aria-rowindex"))]);
  if (found.length === 0 || found.some(([text]) => text === "")) return null;
  return found;
}"""


def draw(page: Page) -> None:
    """Draw y over x."""
    place(page, "x", "x")
    place(page, "y", "y")


def table_cells(page: Page, name: str) -> list[str | None]:
    """Return the cells of the column headed `name` in the rows the selection table draws, once they have come."""
    return page.wait_for_function(CELLS, arg=name).json_value()


def table_index(page: Page) -> list[tuple[int, int]]:
    """Return the row number and the place (2 for the first row) of each row the selection table draws, once they have come."""
    return [(int(text), place) for text, place in page.wait_for_function(INDEX).json_value()]


def table_headers(page: Page) -> list[str]:
    """Return the names of the column headers the selection table draws, once it has its columns."""
    headers = page.locator("#table .dt-large-colhead .dt-large-name")
    expect(headers.first).to_be_visible()
    return headers.all_text_contents()


def expect_table_columns(page: Page, count: int, last: str) -> None:
    """Wait until the table holds `count` columns of the data, `last` the last of them.

    The table draws the headers of the columns in view only, so it is
    scrolled to its right end before the last header is read.
    """
    expect(page.locator("#table .dt-large-grid")).to_have_attribute("aria-colcount", str(count + 1))
    page.locator("#table .dt-large-scroll").evaluate("(scroll) => { scroll.scrollLeft = scroll.scrollWidth; }")
    expect(page.locator("#table .dt-large-colhead .dt-large-name").last).to_have_text(last)


def selected_title(rows: int) -> str:
    """Return the title of the table's bar for `rows` selected rows (Issue #662)."""
    return f"{rows:,} {'row' if rows == 1 else 'rows'} selected"


def selected_rows(page: Page) -> int:
    """Return the selected rows the table's bar counts."""
    title = page.locator("#table .table-title").text_content()
    return int(re.fullmatch(r"([\d,]+) rows? selected", title)[1].replace(",", ""))


def selection_item(page: Page, text: str) -> Locator:
    """Open the ⋮ menu of the table's bar and return its item `text` (Issue #662)."""
    page.locator("#table .table-menu").click()
    return page.locator(".selection-menu .scale-menu-item", has_text=text)


def expect_bar(page: Page) -> None:
    """Check that the table's bar holds ⋮ at its left, then the title, ▲ and ▼, and nothing else (Issue #662)."""
    bar = page.locator("#table .table-bar")
    classes = bar.evaluate("(bar) => [...bar.children].map((child) => child.className)")
    assert classes == ["table-menu", "table-title", "table-up", "table-down"]
    menu = bar.locator(".table-menu")
    expect(menu).to_have_text("⋮")
    expect(menu).to_be_enabled()
    assert menu.bounding_box()["x"] < bar.locator(".table-title").bounding_box()["x"]


def drag_box(page: Page, dx: float, dy: float, size: float) -> int:
    """Drag a Box Select of `size` px from `(dx, dy)` px off the stage's center; return its rows once the table's bar counts them."""
    page.evaluate("Plotly.relayout('plot', {dragmode: 'select'})")
    stage = page.locator("#stage").bounding_box()
    x, y = stage["x"] + stage["width"] / 2 + dx, stage["y"] + stage["height"] / 2 + dy
    with page.expect_response("**/api/selection") as selected:
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + size, y + size, steps=5)
        page.mouse.up()
    rows = selected.value.json()["rows"]
    expect(page.locator("#table .table-title")).to_have_text(selected_title(rows))
    return rows


def test_the_table_lists_every_selected_row_by_its_number(app_page: Page) -> None:
    """The table shows every selected row with no pages: the corner and the bar count them, the plot's columns come first, each row number is the row's in the data, and the bottom of the scroll shows the last selected row."""
    page = app_page
    draw(page)
    box_select(page)
    page.locator("#table-open").click()
    rows = selected_rows(page)
    assert rows > 0
    expect(page.locator("#table .dt-large-corner")).to_have_attribute("title", f"{rows} rows")
    expect_bar(page)
    expect(page.locator("#table .table-prev, #table .table-pager, #table .table-next")).to_have_count(0)
    # Every column, the plot's first; the headers out of view are not drawn.
    expect(page.locator("#table .dt-large-grid")).to_have_attribute("aria-colcount", "6")
    headers = table_headers(page)
    assert len(headers) >= 3
    assert headers == ["x", "y", "label", "color", "facet"][: len(headers)]
    # The fixture's label of row i is "r<i>".
    labels = table_cells(page, "label")
    numbers = [n for n, _ in table_index(page)]
    assert labels == [f"r{n}" for n in numbers]
    assert numbers == sorted(numbers)

    page.locator("#table .dt-large-scroll").evaluate("(scroll) => { scroll.scrollTop = scroll.scrollHeight; }")
    page.wait_for_function(
        """(last) => [...document.querySelectorAll("#table .dt-large-row:not(.dt-large-head)")]
          .some((row) => row.getAttribute("aria-rowindex") === String(last))""",
        arg=rows + 1,
    )
    index = table_index(page)
    assert index[-1][1] == rows + 1
    labels = table_cells(page, "label")
    assert labels == [f"r{n}" for n, _ in index]


def test_the_folded_table_reads_nothing_until_opened(app_page: Page) -> None:
    """A selection made while the table is folded reads nothing; opening it reads the new selection, from the top."""
    page = app_page
    draw(page)
    box_select(page)
    asked: list[str] = []

    def table_read(request: Request) -> None:
        if TABLE_READS.search(request.url):
            asked.append(request.url)

    page.on("request", table_read)
    rows = drag_box(page, -40, -40, 80)
    expect(page.locator("#table-open")).to_have_attribute("title", f"Open the table of the selected {rows:,} rows")
    wait_idle(page)
    assert asked == []
    with page.expect_request(is_read):
        page.locator("#table-open").click()
    expect(page.locator("#table .dt-large-corner")).to_have_attribute("title", f"{rows} rows")
    assert table_index(page)[0][1] == 2


def test_a_new_box_starts_from_the_top_and_a_click_beside_it_hides_the_table(app_page: Page) -> None:
    """A new box replaces the table, scrolled back to its first row; a click beside the box drops the selection and hides the table."""
    page = app_page
    draw(page)
    box_select(page)
    page.locator("#table-open").click()
    table_index(page)
    scroll = page.locator("#table .dt-large-scroll")
    scroll.evaluate("(element) => { element.scrollTop = element.scrollHeight; }")
    page.wait_for_function("() => document.querySelector('#table .dt-large-scroll').scrollTop > 0")

    rows = drag_box(page, -40, -40, 80)
    expect(page.locator("#table .dt-large-corner")).to_have_attribute("title", f"{rows} rows")
    assert table_index(page)[0][1] == 2
    assert page.locator("#table .dt-large-scroll").evaluate("(element) => element.scrollTop") == 0

    stage = page.locator("#stage").bounding_box()
    with page.expect_request(lambda r: "/api/selection" in r.url and r.method == "DELETE"):
        page.mouse.click(stage["x"] + stage["width"] / 2 - 150, stage["y"] + stage["height"] / 2 - 100)
    expect(page.locator("#table")).to_be_hidden()
    expect(page.locator("#table-open")).to_be_hidden()


def test_a_sort_in_the_table_orders_the_selected_rows_and_leaves_the_menu_whole(app_page: Page) -> None:
    """The column menu's sort orders the selected rows within the table, the corner still counting them; the bar's ⋮ still opens its menu."""
    page = app_page
    draw(page)
    box_select(page)
    page.locator("#table-open").click()
    rows = selected_rows(page)
    before = {n for n, _ in table_index(page)}
    page.locator('#table [aria-label="x menu"]').click()
    with page.expect_response(is_read):
        page.locator("#table .dt-large-menu").get_by_role("button", name="Sort descending").click()
    page.keyboard.press("Escape")
    expect(page.locator('#table .dt-large-colhead[aria-sort="descending"] .dt-large-name')).to_have_text("x")
    xs = [float(x) for x in table_cells(page, "x")]
    assert xs == sorted(xs, reverse=True)
    index = table_index(page)
    assert table_cells(page, "label") == [f"r{n}" for n, _ in index]
    # The rows on top are now others than the first rows by number.
    assert {n for n, _ in index} != before
    expect(page.locator("#table .dt-large-corner")).to_have_attribute("title", f"{rows} rows")
    page.locator("#table .table-menu").click()
    expect(page.locator(".selection-menu")).to_be_visible()


def test_a_box_of_no_rows_turns_the_menu_items_off(app_page: Page) -> None:
    """A box where no point lies shows the table of 0 rows, whose ⋮ menu has its items off, saying why (Issue #662)."""
    page = app_page
    draw(page)
    plot = page.locator("#plot .nsewdrag").first.bounding_box()
    page.evaluate("Plotly.relayout('plot', {dragmode: 'select'})")
    # The plot's corner: no point of the normal clouds lies there.
    with page.expect_response("**/api/selection") as selected:
        page.mouse.move(plot["x"] + 25, plot["y"] + 25)
        page.mouse.down()
        page.mouse.move(plot["x"] + 40, plot["y"] + 40, steps=5)
        page.mouse.up()
    assert selected.value.json()["rows"] == 0
    expect(page.locator("#table .table-title")).to_have_text("0 rows selected")
    wait_idle(page)
    page.locator("#table .table-menu").click()
    items = page.locator(".selection-menu .scale-menu-item")
    expect(items).to_have_count(3)
    for i in range(3):
        expect(items.nth(i)).to_be_disabled()
        expect(items.nth(i)).to_have_attribute("title", re.compile(r"^No selected rows"))
