"""JS: table.js disables the selection table's save button without selected rows (Issue #328), and its opener stands in for the folded table (Issue #474)."""

from __future__ import annotations

import json
from pathlib import Path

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
