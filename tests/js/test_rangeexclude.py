"""JS: rangeexclude.js and its entries (Issue #493): what Exclude and Include send, why they cannot be pressed, the items of the table's ⋮ menu (Issue #662), and the key of the rows of the automatic ranges."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# A selection with rows, held for the result drawn, nothing in flight.
READY = {"selected": True, "gathering": False, "rows": 3, "plotting": False, "converting": False}
FLAGGED = {"range_excluded": {"kind": "selection", "base": "included", "labels": ["excluded"]}}


def _blocked(page: Page, include: bool, state: dict, flags: dict) -> str:
    return page.evaluate(
        """async ([include, state, flags]) => {
          const m = await import("/static/js/rangeexclude.js");
          return m.exclusionBlocked(include, state, () => flags);
        }""",
        [include, state, flags],
    )


def test_exclude_and_include_send_the_flag_and_its_values(js_page: Page) -> None:
    """Exclude makes or paints `excluded` over `included`; Include paints `included`; a refusal comes back as its detail."""
    sent = js_page.evaluate(
        """async () => {
          const m = await import("/static/js/rangeexclude.js");
          const bodies = [];
          let status = 200;
          window.fetch = async (url, init) => {
            bodies.push([url, JSON.parse(init.body)]);
            const body = status === 200 ? { name: "range_excluded", merged: false } : { detail: "Column name already exists: range_excluded" };
            return new Response(JSON.stringify(body), { status });
          };
          const answers = [await m.sendExclusion(false), await m.sendExclusion(true)];
          status = 400;
          answers.push(await m.sendExclusion(false));
          return { bodies, answers };
        }"""
    )
    exclude = {"label": "excluded", "base": "included", "name": "range_excluded"}
    include = {"label": "included", "base": None, "name": "range_excluded"}
    assert sent["bodies"] == [
        ["/api/flags/selection", exclude],
        ["/api/flags/selection", include],
        ["/api/flags/selection", exclude],
    ]
    assert sent["answers"] == [None, None, "Column name already exists: range_excluded"]


def test_why_exclude_and_include_cannot_be_pressed(js_page: Page) -> None:
    """Both have the reasons of a flag of the selected rows; Include also needs the flag among the flags of the selected rows."""
    assert _blocked(js_page, False, READY, {}) == ""
    assert _blocked(js_page, True, READY, FLAGGED) == ""
    assert _blocked(js_page, True, READY, {}) == "No rows are excluded from the automatic ranges"
    condition = {"range_excluded": {"kind": "condition", "labels": ["a", "b"]}}
    assert _blocked(js_page, True, READY, condition) == "No rows are excluded from the automatic ranges"
    none = {**READY, "selected": False, "plotting": True}
    assert _blocked(js_page, False, none, FLAGGED) == "No selection, Plotting"
    assert _blocked(js_page, True, none, {}) == "No selection, Plotting, No rows are excluded from the automatic ranges"
    assert _blocked(js_page, False, {**READY, "rows": 0}, {}) == "No selected rows"
    assert _blocked(js_page, True, {**READY, "gathering": True, "converting": True}, FLAGGED) == "Aggregating selected rows, Converting"


# Opens the table's ⋮ menu under a button, the flag off for `flagReason`
# and Include off for `reason`, and returns its rows (text, disabled,
# title), then clicks each item that can be pressed and returns what they
# did, and whether the menu is still open.
MENU = """async ([flagReason, reason]) => {
  const { openSelectionMenu } = await import("/static/js/selectionmenu.js");
  const anchor = document.createElement("button");
  document.body.append(anchor);
  const done = [];
  const open = () => openSelectionMenu(
    anchor,
    { blocked: () => flagReason, open: () => done.push("flag") },
    { blocked: (include) => (include ? reason : ""), paint: (include) => done.push(include) },
  );
  const menu = () => document.querySelector(".selection-menu");
  try {
    open();
    const rows = [...menu().children].map((row) => ({ text: row.textContent, disabled: row.disabled, title: row.title }));
    const pick = (text) => [...menu().children].find((b) => b.textContent === text).click();
    for (const row of rows) {
      open();
      pick(row.text);
    }
    return { rows, done, open: menu() !== null };
  } finally {
    menu()?.remove();
    anchor.remove();
  }
}"""


def test_the_selection_menu_holds_the_flag_exclude_and_include(js_page: Page) -> None:
    """The ⋮ menu lists `Create flag from selection…`, Exclude and Include; an item off says why and does nothing; each closes the menu and does its own."""
    result = js_page.evaluate(MENU, ["", ""])
    assert result["rows"] == [
        {"text": "Create flag from selection…", "disabled": False, "title": ""},
        {"text": "Exclude selection from auto range", "disabled": False, "title": ""},
        {"text": "Include selection in auto range", "disabled": False, "title": ""},
    ]
    assert result["done"] == ["flag", False, True]
    assert result["open"] is False
    off = js_page.evaluate(MENU, ["No selection", "No rows are excluded from the automatic ranges"])
    flag, exclude, include = off["rows"]
    assert (flag["disabled"], flag["title"]) == (True, "No selection")
    assert (exclude["disabled"], exclude["title"]) == (False, "")
    assert (include["disabled"], include["title"]) == (True, "No rows are excluded from the automatic ranges")
    # A disabled item does nothing.
    assert off["done"] == [False]


def test_the_key_of_the_rows_of_the_automatic_ranges(js_page: Page) -> None:
    """The key holds the filter, in any order, and whether rows are left out; a result's comes from its meta."""
    keys = js_page.evaluate(
        """async () => {
          const m = await import("/static/js/rangeexclude.js");
          const a = { column: "a", range: [0, 1] };
          const b = { column: "b", levels: ["p"] };
          return [
            m.rowsKey([a, b], true) === m.rowsKey([b, a], true),
            m.rowsKey([a], true) === m.rowsKey([a], false),
            m.resultRowsKey({ filters: [a], range_exclude: true }) === m.rowsKey([a], true),
            m.resultRowsKey({ filters: [], range_exclude: false }) === m.rowsKey([], false),
          ];
        }"""
    )
    assert keys == [True, False, True, True]
