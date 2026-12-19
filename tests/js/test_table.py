"""JS: table.js titles its bar by the selected rows and opens the ⋮ menu (Issue #662), its opener stands in for the folded table (Issue #474), it mounts the large table only while shown and open (Issue #544), the maximized table jumps to a column (Issue #509), and it shows every row through the activity bar's button (Issue #545)."""

from __future__ import annotations

import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from playwright.sync_api import Page, Route

pytestmark = pytest.mark.js

INDEX = Path(__file__).parents[2] / "src" / "ddviz" / "static" / "index.html"

# Makes the table and its opener from the app's markup (read here from the
# file) and styles, with a fake large table, and keeps it as `window.table`.
# `window.calls` records each call of the fake: `mount` (with the URLs),
# `cancel`, `destroy`, and `scroll` (with the position and options) by the
# number of the table mounted; `window.ready[i]()` lets the table `i`
# mounted be ready. `window.jumpable` records `jumpable()` at each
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
  window.calls = [];
  window.ready = [];
  const mount = (element, urls) => {
    const n = window.ready.length;
    let resolve;
    const ready = new Promise((done) => { resolve = done; });
    window.ready.push(resolve);
    window.calls.push(["mount", n, element === root.querySelector(".table-body"), urls]);
    return {
      ready,
      cancel: () => window.calls.push(["cancel", n]),
      destroy: () => window.calls.push(["destroy", n]),
      scrollToColumn: (position, options) => window.calls.push(["scroll", n, position, options]),
    };
  };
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
  window.table = new SelectionTable(root, opener, document.body, mount);
  window.jumpable = [];
  window.table.onJumpable = () => window.jumpable.push(window.table.jumpable());
}"""

# The table's positions of the columns the jump tests ask for.
POSITIONS = {"c150": 152, "c010": 12}



def _table(urls: dict) -> int:
    """Return the number of the table mounted with `urls` (1 for the first), checking that its reads, summaries and cancels name it (``?table=<page>-<n>``)."""
    assert urls["infoUrl"] == "/api/table/info"
    tables = set()
    for key, path in (("readUrl", "/api/table/read"), ("statsUrl", "/api/table/stats"), ("cancelUrl", "/api/table/cancel")):
        url, _, query = urls[key].partition("?")
        assert url == path
        tables.add(parse_qs(query)["table"][0])
    (table,) = tables
    return int(table.rsplit("-", 1)[1])


def _named(calls: list[list]) -> list[list]:
    """Return the calls of the fake large table with each mount's URLs replaced by the number of its table (`_table`)."""
    return [[*call[:3], _table(call[3])] if call[0] == "mount" else call for call in calls]


@pytest.fixture
def table_page(clock_page: Page) -> Page:
    """Return a page of its own with the table of `SETUP`; `GET /api/table/position` answers `POSITIONS`, and 404 for any other name; ``/api/table/hide`` answers ``{}``."""

    def position(route: Route) -> None:
        column = parse_qs(urlparse(route.request.url).query)["column"][0]
        if column not in POSITIONS:
            route.fulfill(status=404, body=json.dumps({"detail": "unknown column"}))
            return
        body = {"position": POSITIONS[column], "total_columns": 202}
        route.fulfill(body=json.dumps(body), content_type="application/json")

    clock_page.route("**/api/table/position?*", position)
    clock_page.route("**/api/table/hide", lambda route: route.fulfill(body="{}", content_type="application/json"))
    clock_page.evaluate(SETUP, INDEX.read_text(encoding="utf-8"))
    return clock_page


def _calls(page: Page) -> list[list]:
    """Return the calls of the fake large table so far, and forget them."""
    return _named(page.evaluate("() => window.calls.splice(0)"))


def test_the_title_counts_the_selected_rows_only(table_page: Page) -> None:
    """The title is `n rows selected` (`1 row selected` for one) for a selection, and empty for every row, filtered or not, its rows known or not (Issue #662)."""
    titles = table_page.evaluate(
        """async () => {
          const { tableTitle } = await import("/static/js/table.js");
          return [
            tableTitle("selection", 0),
            tableTitle("selection", 1),
            tableTitle("selection", 1234),
            tableTitle("all", 9000),
            tableTitle("all", null),
          ];
        }"""
    )
    assert titles == ["0 rows selected", "1 row selected", "1,234 rows selected", "", ""]


def test_the_bar_holds_the_menu_button_the_title_and_the_heights(table_page: Page) -> None:
    """The bar is ⋮, the title, ▲ and ▼ in that order; ⋮ hands itself to `onMenu`; without a selection the table hides (Issue #662)."""
    result = table_page.evaluate(
        """() => {
          const pressed = [];
          table.onMenu = (button) => pressed.push(button.className);
          const states = [];
          for (const rows of [0, 5, null]) {
            table.show(rows);
            if (rows !== null) table.root.querySelector(".table-menu").click();
            states.push({ hidden: table.root.hidden, title: table.title.textContent });
          }
          const bar = table.root.querySelector(".table-bar");
          const menu = bar.querySelector(".table-menu");
          return {
            states,
            pressed,
            order: [...bar.children].map((child) => child.className),
            label: [menu.textContent, menu.getAttribute("aria-label"), menu.title],
          };
        }"""
    )
    assert result["order"] == ["table-menu", "table-title", "table-up", "table-down"]
    assert result["label"] == ["⋮", "Selected rows actions", "Selected rows actions"]
    no_rows, rows, hidden = result["states"]
    assert no_rows == {"hidden": False, "title": "0 rows selected"}
    assert rows == {"hidden": False, "title": "5 rows selected"}
    assert hidden["hidden"] is True
    assert result["pressed"] == ["table-menu", "table-menu"]


# Steps through a selection's folding and opening, and returns, after each
# step, the table's state and whether it is hidden, the opener's hidden
# flag, title and aria-label, the element focused, and the calls of the
# fake large table.
FOLD = """() => {
  const root = table.root;
  const opener = table.opener;
  const states = [];
  const record = (step) => states.push({
    step,
    state: table.state,
    tableHidden: root.hidden || getComputedStyle(root).display === "none",
    openerHidden: opener.hidden || getComputedStyle(opener).display === "none",
    title: opener.title,
    label: opener.getAttribute("aria-label"),
    focused: document.activeElement.id || document.activeElement.className,
    calls: window.calls.splice(0),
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
  opener.click();
  record("open again");
  table.show(null);
  record("clear");
  return states;
}"""


def test_the_folded_table_hides_and_the_opener_opens_it(table_page: Page) -> None:
    """Folded, the table hides with its bar and the opener shows with the rows' count; it opens the table to its height and hides; open, maximized or without a selection it is hidden (Issue #474)."""
    seen = {s["step"]: s for s in table_page.evaluate(FOLD)}
    for step in ("start", "show", "open", "maximize", "clear"):
        assert seen[step]["openerHidden"] is True, step
    assert seen["start"]["tableHidden"] is True
    assert seen["clear"]["tableHidden"] is True
    assert {k: seen["show"][k] for k in ("state", "tableHidden")} == {"state": "open", "tableHidden": False}
    fold = {k: v for k, v in seen["fold"].items() if k != "calls"}
    assert fold == {
        "step": "fold",
        "state": "collapsed",
        "tableHidden": True,
        "openerHidden": False,
        "title": "Open the table of the selected 1,234 rows",
        "label": "Open the table of the selected 1,234 rows",
        # The focus on ▼, hidden with the table, moves to the opener.
        "focused": "table-open",
    }
    # A new selection while folded keeps the table folded, with its count.
    assert seen["show folded"]["state"] == "collapsed"
    assert seen["show folded"]["openerHidden"] is False
    assert seen["show folded"]["label"] == "Open the table of the selected 5 rows"
    # The opener raises the table one step, to the height it was given, and
    # its focus moves to ▼, which folds it again.
    assert seen["open"]["state"] == "open"
    assert seen["open"]["tableHidden"] is False
    assert seen["open"]["focused"] == "table-down"
    assert seen["maximize"]["state"] == "maximized"
    assert seen["fold twice"]["state"] == "collapsed"
    assert seen["fold twice"]["openerHidden"] is False


def test_the_large_table_is_mounted_only_while_shown_and_open(table_page: Page) -> None:
    """A selection mounts a table in the drawer's body; folding cancels its reads, a selection while folded is mounted only on opening, a new selection or none destroys the one shown (Issue #544)."""
    calls = {s["step"]: _named(s["calls"]) for s in table_page.evaluate(FOLD)}
    assert calls["start"] == []
    assert calls["show"] == [["mount", 0, True, 1]]
    assert calls["fold"] == [["cancel", 0]]
    # Nothing is read for the selection shown while folded.
    assert calls["show folded"] == [["destroy", 0]]
    assert calls["open"] == [["mount", 1, True, 2]]
    assert calls["maximize"] == []
    assert calls["fold twice"] == [["cancel", 1]]
    # The table folded stays, and reads its place again when opened.
    assert calls["open again"] == []
    assert calls["clear"] == [["destroy", 1]]


def test_a_new_selection_mounts_a_new_table(table_page: Page) -> None:
    """A new box replaces the table shown with one read from the top, which names itself apart from the one before in its URLs."""
    table_page.evaluate("() => { table.show(5); table.show(7); }")
    assert _calls(table_page) == [["mount", 0, True, 1], ["destroy", 0], ["mount", 1, True, 2]]


def _maximized(page: Page) -> None:
    """Show a selection of 5 rows, raise its table to the whole plot area, and let it be ready."""
    page.evaluate("() => { table.show(5); table.step(1); window.ready[window.ready.length - 1](); }")
    _calls(page)


def test_a_jump_scrolls_to_the_column_once_the_table_is_ready(table_page: Page) -> None:
    """Maximized, the jump asks for the column's position, and scrolls the table to it, lit, once the table has its columns."""
    table_page.evaluate("() => { table.show(5); table.step(1); }")
    _calls(table_page)
    table_page.evaluate("""async () => {
      const jump = table.jumpTo("c150");
      await new Promise((resolve) => setTimeout(resolve, 0));
      window.before = window.calls.length;
      window.ready[0]();
      await jump;
    }""")
    assert table_page.evaluate("() => window.before") == 0
    assert table_page.evaluate("() => window.asked") == ["c150"]
    assert _calls(table_page) == [["scroll", 0, 152, {"highlight": True}]]


def test_a_table_not_maximized_asks_for_no_position(table_page: Page) -> None:
    """At its own height, folded, or hidden without a selection, the table neither asks nor scrolls."""
    table_page.evaluate('async () => { table.show(5); window.ready[0](); await table.jumpTo("c150"); }')
    table_page.evaluate('async () => { table.step(-1); await table.jumpTo("c150"); }')
    table_page.evaluate(
        'async () => { table.step(1); table.step(1); table.show(null); await table.jumpTo("c150"); }'
    )
    assert table_page.evaluate("() => window.asked") == []
    assert [c for c in _calls(table_page) if c[0] == "scroll"] == []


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
    assert _calls(table_page) == [["scroll", 0, 12, {"highlight": True}]]


def test_an_answer_after_a_new_selection_is_dropped(table_page: Page) -> None:
    """An answer that comes after `show` scrolls neither the old table nor the new one."""
    _maximized(table_page)
    table_page.evaluate(
        """async () => {
          window.holding = true;
          const jump = table.jumpTo("c150");
          table.show(5);
          window.ready[1]();
          window.held[0]();
          await jump;
        }"""
    )
    assert table_page.evaluate("() => [table.state, window.asked]") == ["maximized", ["c150"]]
    assert _calls(table_page) == [["destroy", 0], ["mount", 1, True, 2]]


def test_a_column_the_table_lacks_changes_nothing(table_page: Page) -> None:
    """A 404 (a name the table does not show) scrolls nothing."""
    _maximized(table_page)
    table_page.evaluate('() => table.jumpTo("nope")')
    assert table_page.evaluate("() => window.asked") == ["nope"]
    assert _calls(table_page) == []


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


def test_the_note_shows_while_an_export_holds_the_open_table(table_page: Page) -> None:
    """While the page's export runs, the note shows on a table shown and open, and hides when it is folded or the export ends (Issue #194)."""
    states = table_page.evaluate(
        """() => {
          const states = [];
          const note = () => states.push(table.wait.hidden);
          table.show(5);
          note();
          window.running = true;
          table.exporting = () => window.running;
          table.exportChanged();
          note();
          table.step(-1);
          note();
          table.step(1);
          note();
          window.running = false;
          table.exportChanged();
          note();
          return states;
        }"""
    )
    assert states == [True, False, True, False, True]


@pytest.fixture
def registered() -> list[list]:
    """Return the filters `all_page`'s server registered, in turn."""
    return []


@pytest.fixture
def all_page(table_page: Page, registered: list[list]) -> Page:
    """Return `table_page` whose server registers every table of every row as number 3 (`POST /api/table/all`, kept in `registered`), and counts its rows as 1,234,567 with a condition, 9,000 without."""

    def register(route: Route) -> None:
        registered.append(json.loads(route.request.post_data)["filters"])
        route.fulfill(body=json.dumps({"generation": 3}), content_type="application/json")

    def info(route: Route) -> None:
        query = parse_qs(urlparse(route.request.url).query)
        rows = 1234567 if registered[-1] else 9000
        status = 200 if query == {"mode": ["all"], "generation": ["3"]} else 409
        route.fulfill(status=status, body=json.dumps({"total_rows": rows, "columns": []}), content_type="application/json")

    table_page.route("**/api/table/all", register)
    table_page.route("**/api/table/info?*", info)
    return table_page


# What the drawer's bar and opener show.
BAR = """() => {
  const root = table.root;
  return {
    title: root.querySelector(".table-title").textContent,
    menu: root.querySelector(".table-menu").disabled,
    opener: table.opener.getAttribute("aria-label"),
  };
}"""


def _mounted_urls(page: Page) -> dict:
    """Return the URLs of the last table mounted."""
    return [c for c in page.evaluate("() => window.calls") if c[0] == "mount"][-1][3]


def test_the_table_of_every_row_registers_its_filter_then_mounts(all_page: Page, registered: list[list]) -> None:
    """`showAll` registers the filter, reads the count, then mounts a table whose URLs carry the registration; the bar has no title, ⋮ still pressable, the opener says every row or the filtered rows; a selection takes its place (Issue #545, Issue #662)."""
    all_page.evaluate("() => table.showAll([])")
    all_page.wait_for_function("() => window.calls.some((c) => c[0] === 'mount')")
    urls = _mounted_urls(all_page)
    assert urls["infoUrl"] == "/api/table/info?mode=all&generation=3"
    assert parse_qs(urlparse(urls["readUrl"]).query)["mode"] == ["all"]
    assert parse_qs(urlparse(urls["cancelUrl"]).query)["generation"] == ["3"]
    bar = all_page.evaluate(BAR)
    assert bar == {"title": "", "menu": False, "opener": "Open the table of all rows"}

    filters = [{"column": "x", "range": [0, 1]}]
    all_page.evaluate("async (f) => { table.step(-1); await table.showAll(f); }", filters)
    assert registered == [[], filters]
    bar = all_page.evaluate(BAR)
    assert bar["title"] == ""
    assert bar["opener"] == "Open the table of the filtered 1,234,567 rows"
    # Folded, nothing is mounted until it opens.
    assert [c[0] for c in all_page.evaluate("() => window.calls.splice(0)")][-2:] == ["cancel", "destroy"]

    all_page.evaluate("() => table.show(5)")
    bar = all_page.evaluate(BAR)
    assert (bar["title"], bar["menu"]) == ("5 rows selected", False)
    assert all_page.evaluate("() => [table.kind, table.showsAll()]") == ["selection", False]


def test_a_selection_shown_before_the_registration_answers_drops_it(all_page: Page) -> None:
    """A selection shown while the table of every row waits for the server keeps its own table."""
    all_page.evaluate("async () => { const all = table.showAll([]); table.show(5); await all; }")
    mounts = [c for c in _calls(all_page) if c[0] == "mount"]
    assert len(mounts) == 1
    assert mounts[0][3] == 1
    assert all_page.evaluate("() => table.title.textContent") == "5 rows selected"


# Presses the bar's table button (`toggle`) in turn, and returns after each
# press the drawer's kind, state and whether it is hidden, and whether the
# button shows it open (`onState`'s `opened()`).
TOGGLE = """async (steps) => {
  const seen = [];
  let opened = null;
  table.onState = () => { opened = table.opened(); };
  for (const [selected, rows] of steps) {
    if (rows !== undefined) table.show(rows);
    table.toggle(selected, []);
    await new Promise((resolve) => setTimeout(resolve, 50));
    seen.push([table.kind, table.state, table.root.hidden, opened]);
  }
  return seen;
}"""


def test_the_bar_button_opens_and_hides_or_folds_the_table(all_page: Page) -> None:
    """Hidden without a selection, the button opens every row at the drawer's height; again, it hides it; with a selection shown, it folds it and opens it again; hidden with a selection on its way, it does nothing; `onState` follows each."""
    seen = all_page.evaluate(
        TOGGLE,
        [[False], [False], [True, 5], [True], [True]],
    )
    assert seen == [
        ["all", "open", False, True],
        ["selection", "open", True, False],
        ["selection", "collapsed", False, False],
        ["selection", "open", False, True],
        ["selection", "collapsed", False, False],
    ]
    folded = all_page.evaluate(
        """async () => {
          table.step(1);
          table.step(1);
          table.show(null);
          table.toggle(false, []);
          const opened = table.state;
          await new Promise((resolve) => setTimeout(resolve, 50));
          table.step(-1);
          table.toggle(false, []);
          return [opened, table.kind, table.state, table.root.hidden];
        }"""
    )
    # Maximized before, the table of every row opens at the drawer's height;
    # folded, the button opens it again.
    assert folded == ["open", "all", "open", False]
    assert all_page.evaluate("() => { table.show(null); table.toggle(true, []); return table.root.hidden; }") is True


def test_load_starts_on_every_row_maximized(all_page: Page, registered: list[list]) -> None:
    """`startAll` opens the table of every row maximized, registers the filter and mounts it, and tells `onState` and `onJumpable` that it is open and jumpable (Issue #629)."""
    seen = all_page.evaluate(
        """async () => {
          const states = [];
          table.onState = () => states.push(table.opened());
          await table.startAll([]);
          return [table.kind, table.state, table.root.hidden, table.jumpable(), states.at(-1), window.jumpable.at(-1)];
        }"""
    )
    assert seen == ["all", "maximized", False, True, True, True]
    assert registered == [[]]
    assert [c[0] for c in all_page.evaluate("() => window.calls")] == ["mount"]


def test_the_table_of_load_hidden_leaves_the_next_at_its_height(all_page: Page) -> None:
    """Hidden while maximized as Load opened it, the drawer goes back to its height; maximized by ▲, it stays maximized when hidden, as before Issue #629."""
    states = all_page.evaluate(
        """async () => {
          const states = [];
          await table.startAll([]);
          table.toggle(false, []);
          states.push(table.state);
          table.show(5);
          states.push(table.state);
          table.show(null);
          table.toggle(false, []);
          table.step(1);
          table.toggle(false, []);
          states.push(table.state);
          return states;
        }"""
    )
    assert states == ["open", "open", "maximized"]


def test_the_server_is_told_once_the_drawer_is_hidden(all_page: Page) -> None:
    """Hiding the shown drawer, of the selected rows or of every row, posts ``/api/table/hide`` once (Issue #630); folding it, hiding it again, or showing another table does not."""
    all_page.evaluate(
        """() => {
          const fetchPage = window.fetch;
          window.hides = [];
          window.fetch = (url, options) => {
            if (String(url).includes("/api/table/hide")) window.hides.push(options.method);
            return fetchPage(url, options);
          };
        }"""
    )
    all_page.evaluate("async () => { table.show(5); table.show(7); table.step(-1); table.step(1); await table.showAll([]); }")
    assert all_page.evaluate("() => window.hides") == []
    all_page.evaluate("() => { table.show(5); table.show(null); table.show(null); }")
    assert all_page.evaluate("() => window.hides") == ["POST"]
    all_page.evaluate("async () => { await table.showAll([]); table.toggle(false, []); }")
    assert all_page.evaluate("() => [window.hides, table.root.hidden]") == [["POST", "POST"], True]


def test_a_place_of_every_row_shows_its_registration_again_without_a_new_one(all_page: Page, registered: list[list]) -> None:
    """A graph tab's drawer of every row put back (`putPlace`) with the filter it registered mounts that registration again; with another filter it registers again (Issue #765)."""
    all_page.evaluate("() => table.showAll([])")
    all_page.wait_for_function("() => window.calls.some((c) => c[0] === 'mount')")
    place = all_page.evaluate("() => { const p = table.place(); table.show(null); return p; }")
    assert place["all"] == {"filters": [], "params": {"mode": "all", "generation": "3"}, "rows": 9000}
    all_page.evaluate("(p) => table.putPlace(p, [])", place)
    assert registered == [[]]
    assert _mounted_urls(all_page)["infoUrl"] == "/api/table/info?mode=all&generation=3"
    assert all_page.evaluate(BAR)["opener"] == "Open the table of all rows"
    filters = [{"column": "x", "range": [0, 1]}]
    all_page.evaluate("async ([p, f]) => { table.show(null); await table.putPlace(p, f); }", [place, filters])
    all_page.wait_for_function("() => table.allParams !== null")
    assert registered == [[], filters]


def test_the_large_table_names_the_tab_shown_in_its_urls(all_page: Page) -> None:
    """With a graph tab shown, the large table's URLs name it (it sends no header of the page's), and the registration names it in its header (Issue #765)."""
    with all_page.expect_request("**/api/table/all") as request:
        all_page.evaluate(
            """async () => {
              const { setRequestTab } = await import("/static/js/tabrequest.js");
              setRequestTab(2);
              await table.showAll([]);
            }"""
        )
    assert request.value.headers["x-ddviz-tab"] == "2"
    urls = _mounted_urls(all_page)
    for key in ("infoUrl", "readUrl", "statsUrl", "cancelUrl"):
        assert parse_qs(urlparse(urls[key]).query)["tab"] == ["2"]


def test_a_fixed_drawer_hides_its_heights_and_its_edge_and_travels_with_its_place(all_page: Page) -> None:
    """The Table tab's drawer (`fixed`) hides ▲, ▼ and the top edge that drags it, keeps that in its place, and a place not fixed (a graph tab's) shows them again (Issue #796)."""
    seen = all_page.evaluate(
        """async () => {
          const root = table.root;
          const shown = () => [".table-up", ".table-down", ".table-resize"].map((s) => {
            const style = getComputedStyle(root.querySelector(s));
            return style.display !== "none" && style.visibility !== "hidden";
          });
          const fixedPlace = { hidden: false, kind: "all", state: "maximized", fixed: true, started: false, height: "", scroll: null, all: null };
          await table.putPlace(fixedPlace, []);
          const out = [table.state, shown(), table.place().fixed];
          table.show(null);
          table.putPlace({ ...fixedPlace, hidden: true, kind: "selection", state: "open", fixed: false }, []);
          table.show(5);
          out.push(table.state, shown(), table.place().fixed);
          return out;
        }"""
    )
    assert seen == ["maximized", [False, False, False], True, "open", [True, True, True], False]
