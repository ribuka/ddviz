"""JS: table.js disables the selection table's save button without selected rows (Issue #328), its opener stands in for the folded table (Issue #474), and the maximized table jumps to a column (Issue #509)."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.sync_api import Page, Route

pytestmark = pytest.mark.js

INDEX = Path(__file__).parents[2] / "src" / "ddviz" / "static" / "index.html"

# Makes the table from the app's markup (read here from the file), shows each
# count of rows, and returns whether the table is hidden and the save button
# disabled, and its title, after each, with the presses that reached the app;
# then removes it.
SHOW = """async ([html, counts]) => {
  const { SelectionTable } = await import("/static/js/table.js");
  const markup = new DOMParser().parseFromString(html, "text/html");
  const root = document.importNode(markup.getElementById("table"), true);
  const opener = document.importNode(markup.getElementById("table-open"), true);
  document.body.append(root, opener);
  try {
    const table = new SelectionTable(root, opener);
    const pressed = [];
    table.onSave = (button) => pressed.push(button.className);
    const states = [];
    for (const rows of counts) {
      table.show(rows);
      const save = root.querySelector(".table-save");
      if (rows !== null) save.click();
      states.push({ hidden: root.hidden, disabled: save.disabled, title: save.title });
    }
    return { states, pressed };
  } finally {
    root.remove();
    opener.remove();
  }
}"""

# An empty page of the table: none of its rows matter here.
EMPTY_PAGE = {
    "rows": 0,
    "offset": 0,
    "page_size": 100,
    "index": [],
    "total_columns": 0,
    "col_offset": 0,
    "columns": [],
    "plot_columns": 0,
}


def test_the_save_button_needs_selected_rows(js_page: Page) -> None:
    """Without rows the button is disabled and says why; with rows it opens the menu; without a selection the table hides."""

    def empty(route: Route) -> None:
        route.fulfill(body=json.dumps(EMPTY_PAGE), content_type="application/json")

    js_page.route("**/api/table?*", empty)
    try:
        result = js_page.evaluate(SHOW, [INDEX.read_text(encoding="utf-8"), [0, 5, None]])
    finally:
        js_page.unroute("**/api/table?*", empty)
    no_rows, rows, hidden = result["states"]
    assert no_rows == {"hidden": False, "disabled": True, "title": "選んだ行がありません"}
    assert rows == {
        "hidden": False,
        "disabled": False,
        "title": "選んだ行を保存（CSV / Parquet）",
    }
    assert hidden["hidden"] is True
    # Only the press with rows reaches the app.
    assert result["pressed"] == ["table-save"]


# Makes the table and its opener from the app's markup and styles, then steps through a
# selection's folding and opening, and returns, after each step, the table's
# state and whether it is hidden, the opener's hidden flag, title and
# aria-label, and the element focused.
FOLD = """async (html) => {
  const { SelectionTable } = await import("/static/js/table.js");
  const markup = new DOMParser().parseFromString(html, "text/html");
  const root = document.importNode(markup.getElementById("table"), true);
  const opener = document.importNode(markup.getElementById("table-open"), true);
  const style = document.createElement("link");
  style.rel = "stylesheet";
  style.href = "/static/app.css";
  const loaded = new Promise((resolve) => style.addEventListener("load", resolve));
  document.head.append(style);
  document.body.append(root, opener);
  try {
    await loaded;
    const table = new SelectionTable(root, opener);
    const states = [];
    const record = (step) => states.push({
      step,
      state: table.state,
      tableHidden: root.hidden || getComputedStyle(root).display === "none",
      openerHidden: opener.hidden || getComputedStyle(opener).display === "none",
      title: opener.title,
      label: opener.getAttribute("aria-label"),
      focused: document.activeElement.id || document.activeElement.className,
    });
    record("start");
    table.show(1234);
    record("show");
    root.querySelector(".table-down").focus();
    root.querySelector(".table-down").click();
    record("fold");
    table.show(5);
    record("show folded");
    opener.click();
    record("open");
    root.querySelector(".table-up").click();
    record("maximize");
    root.querySelector(".table-down").click();
    root.querySelector(".table-down").click();
    record("fold twice");
    table.show(null);
    record("clear");
    return states;
  } finally {
    root.remove();
    opener.remove();
    style.remove();
  }
}"""


def test_the_folded_table_hides_and_the_opener_opens_it(js_page: Page) -> None:
    """Folded, the table hides with its bar and the opener shows with the rows' count; it opens the table to its height and hides; open, maximized or without a selection it is hidden (Issue #474)."""

    def empty(route: Route) -> None:
        route.fulfill(body=json.dumps(EMPTY_PAGE), content_type="application/json")

    js_page.route("**/api/table?*", empty)
    try:
        states = js_page.evaluate(FOLD, INDEX.read_text(encoding="utf-8"))
    finally:
        js_page.unroute("**/api/table?*", empty)
    seen = {s["step"]: s for s in states}
    for step in ("start", "show", "open", "maximize", "clear"):
        assert seen[step]["openerHidden"] is True, step
    assert seen["start"]["tableHidden"] is True
    assert seen["clear"]["tableHidden"] is True
    assert {k: seen["show"][k] for k in ("state", "tableHidden")} == {"state": "open", "tableHidden": False}
    assert seen["fold"] == {
        "step": "fold",
        "state": "collapsed",
        "tableHidden": True,
        "openerHidden": False,
        "title": "選んだ 1,234 行の表を開く",
        "label": "選んだ 1,234 行の表を開く",
        # The focus on ▼, hidden with the table, moves to the opener.
        "focused": "table-open",
    }
    # A new selection while folded keeps the table folded, with its count.
    assert seen["show folded"]["state"] == "collapsed"
    assert seen["show folded"]["openerHidden"] is False
    assert seen["show folded"]["label"] == "選んだ 5 行の表を開く"
    # The opener raises the table one step, to the height it was given, and
    # its focus moves to ▼, which folds it again.
    assert seen["open"]["state"] == "open"
    assert seen["open"]["tableHidden"] is False
    assert seen["open"]["focused"] == "table-down"
    assert seen["maximize"]["state"] == "maximized"
    assert seen["fold twice"]["state"] == "collapsed"
    assert seen["fold twice"]["openerHidden"] is False


# A page of the table of 202 columns, none of whose values matter here: the
# jump scrolls a table that knows its width.
WIDE_PAGE = {**EMPTY_PAGE, "rows": 5, "total_columns": 202, "plot_columns": 2}
# The table's positions of the columns the jump tests ask for (`x, y, c000 …
# c199`): the plot's two columns come first.
POSITIONS = {"c150": 152, "c010": 12}

# Makes the table from the app's markup and styles and keeps it as
# `window.table`; `window.jumpable` records `jumpable()` at each
# `onJumpable`. `window.fetch` records the position asked for in
# `window.asked`, and while `window.holding` holds back its answer until
# `window.held[i]()` lets it through.
SETUP = """async (html) => {
  const { SelectionTable } = await import("/static/js/table.js");
  const markup = new DOMParser().parseFromString(html, "text/html");
  const root = document.importNode(markup.getElementById("table"), true);
  const opener = document.importNode(markup.getElementById("table-open"), true);
  const style = document.createElement("link");
  style.rel = "stylesheet";
  style.href = "/static/app.css";
  const loaded = new Promise((resolve) => style.addEventListener("load", resolve));
  document.head.append(style);
  document.body.append(root, opener);
  await loaded;
  const fetchPage = window.fetch;
  window.asked = [];
  window.held = [];
  window.holding = false;
  window.fetch = (url, options) => {
    if (!String(url).includes("/api/table/position")) return fetchPage(url, options);
    window.asked.push(new URL(url, location.href).searchParams.get("column"));
    if (!window.holding) return fetchPage(url, options);
    return new Promise((resolve) => window.held.push(() => resolve(fetchPage(url, options))));
  };
  window.table = new SelectionTable(root, opener);
  window.jumpable = [];
  window.table.onJumpable = () => window.jumpable.push(window.table.jumpable());
}"""

# The scroll and the lit headers of the table, by their left edge.
VIEW = """() => ({
  scrollLeft: table.scroll.scrollLeft,
  lit: [...document.querySelectorAll(".tc.th.jump")].map((header) => header.style.left),
})"""


@pytest.fixture
def table_page(clock_page: Page) -> Page:
    """Return a page of its own with the table of `SETUP` over 202 columns, its clock installed.

    `GET /api/table` answers `WIDE_PAGE`; `GET /api/table/position` answers
    `POSITIONS`, and 404 for any other name.
    """

    def page(route: Route) -> None:
        route.fulfill(body=json.dumps(WIDE_PAGE), content_type="application/json")

    def position(route: Route) -> None:
        column = parse_qs(urlparse(route.request.url).query)["column"][0]
        if column not in POSITIONS:
            route.fulfill(status=404, body=json.dumps({"detail": "unknown column"}))
            return
        body = {"position": POSITIONS[column], "total_columns": 202}
        route.fulfill(body=json.dumps(body), content_type="application/json")

    clock_page.clock.install(time=0)
    clock_page.clock.pause_at(1000)
    clock_page.route("**/api/table?*", page)
    clock_page.route("**/api/table/position?*", position)
    clock_page.evaluate(SETUP, INDEX.read_text(encoding="utf-8"))
    return clock_page


def _maximized(page: Page) -> None:
    """Show a selection of 5 rows and raise its table to the whole plot area."""
    page.evaluate("() => { table.show(5); table.step(1); }")


def test_a_jump_scrolls_the_column_right_of_the_index_and_lights_its_header(
    table_page: Page,
) -> None:
    """Maximized, the column's left edge goes to the index's right edge (position × 120), and its header is lit for 1500ms."""
    _maximized(table_page)
    table_page.evaluate('() => table.jumpTo("c150")')
    left = f"{90 + 152 * 120}px"
    assert table_page.evaluate(VIEW) == {"scrollLeft": 152 * 120, "lit": [left]}
    table_page.clock.run_for(1499)
    assert table_page.evaluate(VIEW)["lit"] == [left]
    table_page.clock.run_for(1)
    assert table_page.evaluate(VIEW) == {"scrollLeft": 152 * 120, "lit": []}


def test_a_table_not_maximized_asks_for_no_position(table_page: Page) -> None:
    """At its own height, folded, or hidden without a selection, the table neither asks nor scrolls."""
    table_page.evaluate('async () => { table.show(5); await table.jumpTo("c150"); }')
    table_page.evaluate('async () => { table.step(-1); await table.jumpTo("c150"); }')
    table_page.evaluate(
        'async () => { table.step(1); table.step(1); table.show(null); await table.jumpTo("c150"); }'
    )
    assert table_page.evaluate("() => window.asked") == []
    assert table_page.evaluate(VIEW) == {"scrollLeft": 0, "lit": []}


def test_the_later_jump_wins_over_an_earlier_answer(table_page: Page) -> None:
    """The second click's answer, first to come, scrolls; the first's, coming after, is dropped."""
    _maximized(table_page)
    table_page.evaluate(
        """async () => {
          window.holding = true;
          const first = table.jumpTo("c150");
          const second = table.jumpTo("c010");
          window.held[1]();
          await second;
          window.held[0]();
          await first;
        }"""
    )
    assert table_page.evaluate("() => window.asked") == ["c150", "c010"]
    assert table_page.evaluate(VIEW) == {"scrollLeft": 12 * 120, "lit": [f"{90 + 12 * 120}px"]}


def test_an_answer_after_a_new_selection_is_dropped(table_page: Page) -> None:
    """An answer that comes after `show` neither scrolls nor lights a header."""
    _maximized(table_page)
    table_page.evaluate(
        """async () => {
          window.holding = true;
          const jump = table.jumpTo("c150");
          table.show(5);
          window.held[0]();
          await jump;
        }"""
    )
    assert table_page.evaluate("() => [table.state, window.asked]") == ["maximized", ["c150"]]
    assert table_page.evaluate(VIEW) == {"scrollLeft": 0, "lit": []}


def test_a_column_the_table_lacks_changes_nothing(table_page: Page) -> None:
    """A 404 (a name the table does not show) leaves the scroll and the headers as they were."""
    _maximized(table_page)
    table_page.evaluate('() => table.jumpTo("nope")')
    assert table_page.evaluate("() => window.asked") == ["nope"]
    assert table_page.evaluate(VIEW) == {"scrollLeft": 0, "lit": []}


def test_every_change_of_jumpable_is_told(table_page: Page) -> None:
    """Each height and each selection shown or hidden calls `onJumpable`, and `jumpable()` is true only when shown maximized."""
    table_page.evaluate(
        """() => {
          table.show(5);
          table.step(1);
          table.show(null);
          table.show(5);
          table.step(-1);
          table.step(-1);
        }"""
    )
    assert table_page.evaluate("() => window.jumpable") == [False, True, False, True, False, False]


def test_a_jump_before_any_page_widens_the_table_first(table_page: Page) -> None:
    """While the pages wait for an export (no chunk has come, the table is 0 columns wide), the jump still scrolls to the column."""

    def exporting(route: Route) -> None:
        route.fulfill(status=409, body=json.dumps({"detail": "exporting"}))

    table_page.route("**/api/table?*", exporting)
    _maximized(table_page)
    table_page.evaluate('() => table.jumpTo("c150")')
    assert table_page.evaluate("() => [table.wait.hidden, table.inner.style.width]") == [
        False,
        f"{90 + 202 * 120}px",
    ]
    assert table_page.evaluate(VIEW) == {"scrollLeft": 152 * 120, "lit": [f"{90 + 152 * 120}px"]}
