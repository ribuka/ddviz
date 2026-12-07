"""JS: table.js disables the selection table's save button without selected rows (Issue #328), its opener stands in for the folded table (Issue #474), it mounts the large table only while shown and open (Issue #544), and the maximized table jumps to a column (Issue #509)."""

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
  window.table = new SelectionTable(root, opener, mount);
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
    """Return a page of its own with the table of `SETUP`; `GET /api/table/position` answers `POSITIONS`, and 404 for any other name."""

    def position(route: Route) -> None:
        column = parse_qs(urlparse(route.request.url).query)["column"][0]
        if column not in POSITIONS:
            route.fulfill(status=404, body=json.dumps({"detail": "unknown column"}))
            return
        body = {"position": POSITIONS[column], "total_columns": 202}
        route.fulfill(body=json.dumps(body), content_type="application/json")

    clock_page.route("**/api/table/position?*", position)
    clock_page.evaluate(SETUP, INDEX.read_text(encoding="utf-8"))
    return clock_page


def _calls(page: Page) -> list[list]:
    """Return the calls of the fake large table so far, and forget them."""
    return _named(page.evaluate("() => window.calls.splice(0)"))


def test_the_save_button_needs_selected_rows(table_page: Page) -> None:
    """Without rows the button is disabled and says why; with rows it opens the menu; without a selection the table hides."""
    result = table_page.evaluate(
        """() => {
          const pressed = [];
          table.onSave = (button) => pressed.push(button.className);
          const save = table.root.querySelector(".table-save");
          const states = [];
          for (const rows of [0, 5, null]) {
            table.show(rows);
            if (rows !== null) save.click();
            states.push({ hidden: table.root.hidden, disabled: save.disabled, title: save.title });
          }
          return { states, pressed };
        }"""
    )
    no_rows, rows, hidden = result["states"]
    assert no_rows == {"hidden": False, "disabled": True, "title": "選んだ行がありません"}
    assert rows == {"hidden": False, "disabled": False, "title": "選んだ行を保存（CSV / Parquet）"}
    assert hidden["hidden"] is True
    # Only the press with rows reaches the app.
    assert result["pressed"] == ["table-save"]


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
