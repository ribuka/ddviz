"""JS: activitybar.js moves the left pane among its three states, follows the filter pane's state and shows the cards (Issue #522), and its table button opens the table (Issue #545)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# A bar as index.html has it, with a left pane and a filter pane that keep
# their state as the real ones do: `setState` tells the change with the
# event `statechange`. Returns `{bar, left, filters, root}`.
BAR = """async () => {
  const { ActivityBar } = await import("/static/js/activitybar.js");
  const root = document.createElement("nav");
  root.innerHTML = `
    <button class="activity-columns"></button>
    <button class="activity-filters"><span class="activity-badge" hidden></span></button>
    <button class="activity-table"></button>
    <button class="activity-summary" hidden></button>
    <button class="activity-preferences" hidden></button>`;
  document.body.append(root);
  const left = {
    folded: false,
    collapsed() { return this.folded; },
    setCollapsed(collapsed) { this.folded = collapsed; },
  };
  const filtersRoot = document.createElement("section");
  const filters = {
    root: filtersRoot,
    state: "open",
    acceptDrop() {},
    setState(state) {
      this.state = state;
      filtersRoot.dispatchEvent(new Event("statechange"));
    },
  };
  const bar = new ActivityBar(root, left);
  bar.attach(filters);
  return { bar, left, filters, root };
}"""

# What the bar shows: which button is pressed, the badge and the summary.
SHOWN = """(root) => ({
  columns: root.querySelector(".activity-columns").getAttribute("aria-pressed"),
  filters: root.querySelector(".activity-filters").getAttribute("aria-pressed"),
  badge: root.querySelector(".activity-badge").hidden ? null : root.querySelector(".activity-badge").textContent,
  filtered: root.querySelector(".activity-badge").classList.contains("filtered"),
  summary: root.querySelector(".activity-summary").hidden ? null : root.querySelector(".activity-summary").textContent,
})"""


@pytest.mark.parametrize(
    ("state", "button", "expected"),
    [
        ("columns", "filters", "filters"),
        ("columns", "columns", "closed"),
        ("filters", "filters", "closed"),
        ("filters", "columns", "columns"),
        ("closed", "filters", "filters"),
        ("closed", "columns", "columns"),
    ],
)
def test_each_button_moves_the_left_pane_as_the_table_says(
    js_page: Page, state: str, button: str, expected: str
) -> None:
    """The six moves of the Issue's table: filters ①→②→③→②, columns ①→③→① and ②→①."""
    moved = js_page.evaluate(
        """async ([state, button]) => {
          const { nextLeftState } = await import("/static/js/activitybar.js");
          return nextLeftState(state, button);
        }""",
        [state, button],
    )
    assert moved == expected


@pytest.mark.parametrize(
    ("collapsed", "filter_state", "expected"),
    [
        (False, "open", "columns"),
        (False, "collapsed", "columns"),
        (False, "maximized", "filters"),
        (True, "open", "closed"),
        (True, "collapsed", "closed"),
        (True, "maximized", "closed"),
    ],
)
def test_the_left_pane_state_comes_from_the_fold_and_the_filter_pane(
    js_page: Page, collapsed: bool, filter_state: str, expected: str
) -> None:
    """Folded is closed whatever the filter pane is; open, the maximized filter pane is "filters" and a folded one counts as "columns"."""
    state = js_page.evaluate(
        """async ([collapsed, filterState]) => {
          const { leftState } = await import("/static/js/activitybar.js");
          return leftState(collapsed, filterState);
        }""",
        [collapsed, filter_state],
    )
    assert state == expected


def test_back_to_columns_opens_the_filter_pane_and_closed_keeps_it(js_page: Page) -> None:
    """From a folded filter pane, columns closes the left pane and leaves the filter pane folded; columns again opens both."""
    states = js_page.evaluate(
        f"""async () => {{
          const {{ bar, left, filters, root }} = await ({BAR})();
          filters.setState("collapsed");
          const seen = [];
          for (const button of ["columns", "columns", "filters", "filters"]) {{
            bar.press(button);
            seen.push([left.folded, filters.state]);
          }}
          root.remove();
          return seen;
        }}"""
    )
    assert states == [
        [True, "collapsed"],
        [False, "open"],
        [False, "maximized"],
        [True, "maximized"],
    ]


def test_the_bar_follows_a_change_of_the_filter_pane_made_elsewhere(js_page: Page) -> None:
    """▲ to maximized marks filters, ▼ back to open marks columns, and folding the filter pane keeps columns marked."""
    shown = js_page.evaluate(
        f"""async () => {{
          const {{ filters, root }} = await ({BAR})();
          const seen = [({SHOWN})(root)];
          for (const state of ["maximized", "open", "collapsed"]) {{
            filters.setState(state);
            seen.push(({SHOWN})(root));
          }}
          root.remove();
          return seen.map((s) => [s.columns, s.filters]);
        }}"""
    )
    assert shown == [
        ["true", "false"],
        ["false", "true"],
        ["true", "false"],
        ["true", "false"],
    ]


def test_the_closed_pane_marks_neither_button(js_page: Page) -> None:
    """③ shows no button pressed."""
    shown = js_page.evaluate(
        f"""async () => {{
          const {{ bar, root }} = await ({BAR})();
          bar.press("columns");
          const shown = ({SHOWN})(root);
          root.remove();
          return [shown.columns, shown.filters];
        }}"""
    )
    assert shown == ["false", "false"]


@pytest.mark.parametrize(
    ("cards", "active", "expected"),
    [
        (0, 0, None),
        (1, 0, {"text": "1", "filtered": False}),
        (1, 1, {"text": "1", "filtered": True}),
        (12, 3, {"text": "12", "filtered": True}),
    ],
)
def test_the_badge_counts_the_cards_and_is_orange_with_a_condition(
    js_page: Page, cards: int, active: int, expected: dict | None
) -> None:
    """No card, no badge; cards without a condition gray; any condition orange."""
    badge = js_page.evaluate(
        """async ([cards, active]) => {
          const { filterBadge } = await import("/static/js/activitybar.js");
          return filterBadge(cards, active);
        }""",
        [cards, active],
    )
    assert badge == expected


def test_the_badge_and_the_summary_follow_the_cards_and_the_state(js_page: Page) -> None:
    """The badge shows the count, gray then orange; the summary shows only closed with a condition, and goes with the condition."""
    shown = js_page.evaluate(
        f"""async () => {{
          const {{ bar, root }} = await ({BAR})();
          const seen = [];
          const look = () => {{ const s = ({SHOWN})(root); seen.push([s.badge, s.filtered, s.summary]); }};
          look();
          bar.setFilter(0, "", 1);
          look();
          bar.setFilter(1, "x: −2 – 5", 1);
          look();
          bar.press("columns");
          look();
          bar.setFilter(0, "", 1);
          look();
          root.remove();
          return seen;
        }}"""
    )
    assert shown == [
        [None, False, None],
        ["1", False, None],
        ["1", True, None],
        ["1", True, "1 filter: x: −2 – 5"],
        ["1", False, None],
    ]


def test_a_browser_shows_no_gear(js_page: Page) -> None:
    """Without `html.desktop` the gear stays hidden."""
    hidden = js_page.evaluate(
        f"""async () => {{
          const {{ root }} = await ({BAR})();
          const hidden = root.querySelector(".activity-preferences").hidden;
          root.remove();
          return hidden;
        }}"""
    )
    assert hidden is True


def test_the_table_button_calls_the_app_and_shows_the_tables_state(js_page: Page) -> None:
    """A click calls `onTable` and leaves the left pane as it is; `setTable` presses the button while the table is open, and labels it by the selection."""
    shown = js_page.evaluate(
        f"""async () => {{
          const {{ bar, root, left, filters }} = await ({BAR})();
          const button = root.querySelector(".activity-table");
          const seen = [];
          const look = () => seen.push([button.getAttribute("aria-pressed"), button.title, button.getAttribute("aria-label")]);
          look();
          let calls = 0;
          bar.onTable = () => calls++;
          button.click();
          bar.setTable(true, false);
          look();
          bar.setTable(false, true);
          look();
          const pane = [left.collapsed(), filters.state, ({SHOWN})(root).columns];
          root.remove();
          return {{ seen, calls, pane }};
        }}"""
    )
    unselected, selected = "Open the table (all filtered rows)", "Open the table of the selected rows"
    assert shown["seen"] == [
        ["false", unselected, unselected],
        ["true", unselected, unselected],
        ["false", selected, selected],
    ]
    assert shown["calls"] == 1
    assert shown["pane"] == [False, "open", "true"]
