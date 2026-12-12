"""JS: the cards of filters by expressions in the filter pane (filters.js, Issue #633): made from the ⋮ menu of the pane's head (Issue #676) and edited from the dialog, their conditions and drawing settings."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

EXPR = '(pl.col("n") > 2)\n    | (pl.col("g") == "a")'
OTHER = 'pl.col("n") < 9'

SETUP = """async () => {
  window.fetch = async (url, init) => {
    const summaries = {
      n: { numeric: true, min: 0, max: 10, nulls: 0, integer: true, temporal: null },
      g: { numeric: false, levels: [["a", 5], ["b", 3]], n_levels: 2, nulls: 0 },
    };
    if (url === "/api/summaries") {
      const { columns } = JSON.parse(init.body);
      return new Response(JSON.stringify({ summaries: Object.fromEntries(columns.map((c) => [c, summaries[c]])), errors: {} }));
    }
    const column = new URL(url, location.href).searchParams.get("column");
    return new Response(JSON.stringify(summaries[column]));
  };
  document.body.innerHTML = `
    <div id="filters"><div class="filter-head"><span class="pane-icon"></span>
    <button class="filter-menu" aria-haspopup="menu">⋮</button>
    <button class="filter-up"></button><button class="filter-down"></button></div>
    <div class="filter-resize"></div>
    <div class="filter-body"><div class="filter-list"></div>
    <div class="filter-drop"></div></div></div>
    <span id="drop-reason" hidden></span>`;
  const { FilterPane, filterSettings, filtersKey } = await import("/static/js/filters.js");
  window.filterSettings = filterSettings;
  window.filtersKey = filtersKey;
  window.sent = [];
  window.opened = [];
  window.edits = [];
  window.pane = new FilterPane(
    document.getElementById("filters"),
    (conditions) => window.sent.push(conditions),
    (edit) => window.edits.push(edit),
    (card) => window.opened.push(card),
  );
}"""


@pytest.fixture
def pane(js_page: Page) -> Page:
    """Make an empty filter pane whose dialog of an expression is recorded (`window.opened`)."""
    js_page.evaluate(SETUP)
    return js_page


def add(page: Page, expr: str) -> None:
    """Add a card of `expr` as the dialog gives it, opened by the item of the ⋮ menu."""
    page.evaluate(
        """(expr) => {
          document.querySelector(".filter-menu").click();
          document.querySelector(".filter-actions .scale-menu-item").click();
          window.pane.takeExpression({ card: window.opened.at(-1), expr, columns: ["n", "g"] });
        }""",
        expr,
    )


def test_the_menu_item_adds_a_card_whose_condition_is_sent_at_once(pane: Page) -> None:
    """The item of the ⋮ menu opens the dialog for a new card; the card made is listed last, with its expression on one line in its head and as written below, and its condition is sent at once."""
    page = pane
    add(page, EXPR)
    result = page.evaluate(
        """() => ({
          opened: window.opened,
          sent: window.sent,
          head: document.querySelector(".filter-card .filter-card-name").textContent,
          body: document.querySelector(".filter-card .filter-expression").textContent,
          type: document.querySelector(".filter-card .column-type").textContent,
          drop: document.querySelector(".filter-drop").hidden,
        })"""
    )
    assert result["opened"] == [None]
    assert result["sent"] == [[{"expr": EXPR}]]
    assert result["head"] == '(pl.col("n") > 2) | (pl.col("g") == "a")'
    assert result["body"] == EXPR
    assert result["type"] == "ƒ"
    assert result["drop"] is True


# What the ⋮ menu shows: whether it is open, and its items' texts and titles.
MENU = """() => {
  const menu = document.querySelector(".filter-actions");
  return menu === null ? null : [...menu.querySelectorAll(".scale-menu-item")].map((i) => [i.textContent, i.title]);
}"""


@pytest.mark.parametrize("state", ["open", "collapsed", "maximized"])
def test_the_menu_opens_closes_and_adds_an_expression_in_any_state(pane: Page, state: str) -> None:
    """⋮ opens a menu of one item, Add expression filter…; its item closes the menu and opens the dialog of a new card once; ⋮ again closes the menu without opening it. A card made from a folded pane opens the pane."""
    page = pane
    result = page.evaluate(
        f"""(state) => {{
          window.pane.setState(state);
          const button = document.querySelector(".filter-menu");
          const seen = [];
          const look = () => seen.push([({MENU})(), window.opened.length]);
          button.click();
          look();
          document.querySelector(".filter-actions .scale-menu-item").click();
          look();
          button.click();
          look();
          button.click();
          look();
          window.pane.takeExpression({{ card: window.opened[0], expr: "pl.col('n') > 1", columns: ["n"] }});
          return {{ seen, opened: window.opened, popup: button.getAttribute("aria-haspopup"), after: window.pane.state }};
        }}""",
        state,
    )
    item = [["Add expression filter…", "Add a card that filters rows by an expression"]]
    assert result["seen"] == [[item, 0], [None, 1], [item, 1], [None, 1]]
    assert result["opened"] == [None]
    assert result["popup"] == "menu"
    assert result["after"] == ("maximized" if state == "maximized" else "open")


def test_the_edit_button_and_a_right_click_edit_the_card(pane: Page) -> None:
    """✎ and a right click open the dialog on the card; the expression it gives replaces the card's and is sent; the same expression again sends nothing."""
    page = pane
    add(page, EXPR)
    result = page.evaluate(
        """(other) => {
          const card = window.pane.cards[0];
          document.querySelector(".filter-card-edit").click();
          document.querySelector(".filter-card").dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
          const both = window.opened.slice(1).every((c) => c === card);
          window.pane.takeExpression({ card, expr: other, columns: ["n"] });
          window.pane.takeExpression({ card, expr: other, columns: ["n"] });
          return { both, count: window.opened.length, sent: window.sent, cards: window.pane.cards.length };
        }""",
        OTHER,
    )
    assert result["both"] is True
    assert result["count"] == 3
    assert result["sent"] == [[{"expr": EXPR}], [{"expr": OTHER}]]
    assert result["cards"] == 1


def test_a_card_removed_while_its_dialog_is_open_stays_removed(pane: Page) -> None:
    """The dialog's expression for a card removed meanwhile adds nothing."""
    page = pane
    add(page, EXPR)
    cards = page.evaluate(
        """() => {
          const card = window.pane.cards[0];
          window.pane.remove(card);
          window.pane.takeExpression({ card, expr: "x", columns: ["n"] });
          return window.pane.cards.length;
        }"""
    )
    assert cards == 0


def test_the_settings_keep_the_card_and_put_it_back(pane: Page) -> None:
    """The drawing settings keep the card by its id with its expression and columns; applied, they put back the same card with the expression they hold, sending nothing, as undo does after an edit."""
    page = pane
    add(page, EXPR)
    result = page.evaluate(
        """(other) => {
          const card = window.pane.cards[0];
          const settings = window.filterSettings(window.pane.snapshot());
          window.pane.takeExpression({ card, expr: other, columns: ["n"] });
          const sent = window.sent.length;
          window.pane.applySettings(settings);
          return {
            settings,
            same: window.pane.cards[0] === card,
            expr: card.expr,
            conditions: window.pane.conditions(),
            sentAfter: window.sent.length - sent,
            body: document.querySelector(".filter-expression").textContent,
          };
        }""",
        OTHER,
    )
    [entry] = result["settings"]
    assert set(entry) == {"id", "expr", "columns", "stashed"}
    assert (entry["expr"], entry["columns"]) == (EXPR, ["n", "g"])
    assert result["same"] is True
    assert result["expr"] == EXPR
    assert result["conditions"] == [{"expr": EXPR}]
    assert result["sentAfter"] == 0
    assert result["body"] == EXPR


def test_settings_of_another_page_make_a_new_card(pane: Page) -> None:
    """A card of settings the pane does not know (a file of the drawing settings) is made with its id, beside a card of a column; its condition is there at once."""
    page = pane
    result = page.evaluate(
        """async (expr) => {
          const nulls = { range: true, pick: false, contains: false, listed: false };
          const settings = [
            { id: "e1", expr, columns: ["n"] },
            { name: "n", numeric: true, range: [2, 5], levels: [], contains: "", nulls, mode: "pick", query: "", order: "name" },
          ];
          await window.pane.prepare(settings);
          window.pane.applySettings(settings);
          return { conditions: window.pane.conditions(), ids: window.pane.cards.map((c) => c.id ?? c.name) };
        }""",
        OTHER,
    )
    assert result["ids"] == ["e1", "n"]
    assert result["conditions"] == [{"column": "n", "range": [2, 5]}, {"expr": OTHER}]


def test_the_cards_of_the_settings_hold_only_the_conditions_drawn(pane: Page) -> None:
    """Of the cards as the pane has them for settings drawn before (`withCards`): a card of an expression added since is not there, one edited since keeps its expression drawn, and one removed since stays (its removal is a condition to draw)."""
    page = pane
    add(page, EXPR)
    result = page.evaluate(
        """(other) => {
          const [first] = window.pane.cards;
          const drawn = window.filterSettings(window.pane.snapshot());
          window.pane.takeExpression({ card: first, expr: other, columns: ["n"] });
          document.querySelector(".filter-menu").click();
          document.querySelector(".filter-actions .scale-menu-item").click();
          window.pane.takeExpression({ card: null, expr: "y", columns: ["n"] });
          const edited = window.pane.withCards(drawn);
          window.pane.remove(first);
          const removed = window.pane.withCards(drawn);
          const kept = window.edits.at(-1)(drawn);
          return { edited, removed, kept };
        }""",
        OTHER,
    )
    assert [e["expr"] for e in result["edited"]] == [EXPR]
    assert [e["expr"] for e in result["removed"]] == [EXPR]
    assert [e["expr"] for e in result["kept"]] == [EXPR]


def test_filters_key_tells_expressions_apart_in_any_order(pane: Page) -> None:
    """Conditions of expressions in another order have the same key; another expression, or a column's condition, another."""
    keys = pane.evaluate(
        """() => {
          const a = { expr: "pl.col('n') > 1" };
          const b = { expr: "pl.col('n') < 9" };
          const n = { column: "n", range: [1, 2] };
          const meta = { expr: "pl.col('n') > 1", columns: ["n"] };
          return [
            window.filtersKey([a, n, b]) === window.filtersKey([b, a, n]),
            window.filtersKey([a, n]) === window.filtersKey([meta, n]),
            window.filtersKey([a]) === window.filtersKey([b]),
            window.filtersKey([a, n]) === window.filtersKey([n]),
          ];
        }"""
    )
    assert keys == [True, True, False, False]
