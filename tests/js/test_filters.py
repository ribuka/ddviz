"""JS: filters.js writes the numbers of a filter card short and sorts its levels."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

from tests.js.test_keys import press_conversion_enters, press_plain_enter

pytestmark = pytest.mark.js


def test_huge_numbers_stay_short(js_page: Page) -> None:
    """Integers of 16 digits or more and 1e300 take 4 significant digits, as fractions do; smaller integers are whole with separators."""
    cases = {
        1e300: "1.000e+300",
        -1e300: "-1.000e+300",
        2e299: "2.000e+299",
        1e15: "1.000e+15",
        999999999999999: "999,999,999,999,999",
        1234: "1,234",
        0.123456: "0.1235",
        -2.5: "-2.5",
    }
    result = js_page.evaluate(
        """async (values) => {
          const { formatNumber } = await import("/static/js/filters.js");
          return values.map(formatNumber);
        }""",
        list(cases),
    )
    assert result == list(cases.values())


def _sort(page: Page, levels: list, *orders: str) -> list:
    """Return the levels after sorting them by each of `orders` in turn."""
    return page.evaluate(
        """async ([levels, orders]) => {
          const { sortLevels } = await import("/static/js/filters.js");
          let out = levels;
          for (const order of orders) out = sortLevels(out, order);
          return out;
        }""",
        [levels, list(orders)],
    )


def test_name_keeps_the_order_of_the_summary(js_page: Page) -> None:
    """Name leaves the levels in the natural order the summary gives."""
    levels = [["ID2", 1], ["ID10", 7], ["a", 3], [None, 9]]
    assert _sort(js_page, levels, "name") == levels


def test_count_puts_the_most_rows_first_and_ties_by_name(js_page: Page) -> None:
    """Count sorts by count, descending; equal counts keep the order of Name."""
    levels = [["ID2", 5], ["ID10", 5], ["a", 9]]
    assert [level for level, _ in _sort(js_page, levels, "count")] == [
        "a",
        "ID2",
        "ID10",
    ]


def test_picking_the_same_order_again_changes_nothing(js_page: Page) -> None:
    """Sorting twice by the same order gives the same list as once."""
    levels = [["ID2", 5], ["ID10", 5], ["a", 9], ["b", 1]]
    for order in ("name", "count"):
        assert _sort(js_page, levels, order, order) == _sort(js_page, levels, order)


# A filter pane of three cards: a numeric one (n), one of levels (g) and one
# of text (id), whose summaries come from a stub of `fetch`. `onChange`
# counts its calls in `window.changes`.
PANE = """async () => {
  const summaries = {
    n: { numeric: true, min: 0, max: 10, nulls: 0, integer: true, temporal: null },
    g: { numeric: false, levels: [["a", 5], ["b", 3], ["c", 1]], n_levels: 3, nulls: 0 },
    id: { numeric: false, levels: null, n_levels: 5000, nulls: 0 },
  };
  window.fetch = async (url) => {
    const column = new URL(url, location.href).searchParams.get("column");
    return new Response(JSON.stringify(summaries[column]));
  };
  document.body.innerHTML = `
    <div id="filters"><div class="filter-head">
    <button class="filter-up"></button><button class="filter-down"></button></div>
    <div class="filter-resize"></div><div class="filter-list"></div></div>
    <span id="drop-reason" hidden></span>`;
  const { FilterPane, RestorePoint } = await import("/static/js/filters.js");
  window.changes = 0;
  const pane = new FilterPane(document.getElementById("filters"), () => window.changes++);
  for (const [name, numeric] of [["n", true], ["g", false], ["id", false]]) pane.add({ name, numeric });
  while (pane.cards.some((c) => !c.summary)) await new Promise((r) => setTimeout(r, 10));
  window.pane = pane;
  window.RestorePoint = RestorePoint;
}"""


def test_restore_puts_back_the_conditions_without_sending(clock_page: Page) -> None:
    """After ticks, a range, a text and a removed card, `restore` gives back the conditions and the cards of the snapshot, sends nothing and stops the ticks waiting."""
    page = clock_page
    page.evaluate(PANE)
    result = page.evaluate(
        """async () => {
          const pane = window.pane;
          const [n, g, id] = pane.cards;
          g.levels.add("a");
          n.range = [2, 8];
          id.contains = "x1";
          pane.commit();
          const before = { conditions: pane.conditions(), names: pane.cards.map((c) => c.name) };
          const snapshot = pane.snapshot();
          const sent = window.changes;
          g.order = "count";
          g.levels.add("b");
          n.range = [3, 4];
          id.contains = "zz";
          pane.remove(n);
          // A tick waiting to be sent.
          g.levels.add("c");
          pane.commitSoon();
          pane.restore(snapshot);
          await new Promise((r) => setTimeout(r, 600));
          return {
            before,
            conditions: pane.conditions(),
            names: pane.cards.map((c) => c.name),
            changes: window.changes - sent,
            order: g.order,
            checked: [...pane.root.querySelectorAll(".filter-level input")].map((b) => b.checked),
          };
        }"""
    )
    assert result["conditions"] == result["before"]["conditions"]
    assert result["names"] == result["before"]["names"] == ["n", "g", "id"]
    # The removal and the later commit were sent; the restore and the waiting tick were not.
    assert result["changes"] == 1
    # What only shows stays as it is.
    assert result["order"] == "count"
    assert result["checked"] == [True, False, False]


def test_restore_drops_a_card_added_since_and_keeps_sending_after(
    clock_page: Page,
) -> None:
    """A card added after the snapshot goes; a change after the restore is sent, and the restored conditions are not sent again."""
    page = clock_page
    page.evaluate(PANE)
    result = page.evaluate(
        """async () => {
          const pane = window.pane;
          const id = pane.cards[2];
          pane.remove(id);
          const snapshot = pane.snapshot();
          pane.add({ name: "id", numeric: false });
          while (!pane.cards[2].summary) await new Promise((r) => setTimeout(r, 10));
          pane.restore(snapshot);
          const names = pane.cards.map((c) => c.name);
          const sent = window.changes;
          pane.commit();
          const same = window.changes - sent;
          pane.cards[1].levels.add("b");
          pane.commit();
          return { names, same, after: window.changes - sent };
        }"""
    )
    assert result == {"names": ["n", "g"], "same": 0, "after": 1}


def test_the_status_bar_says_why_the_pane_refuses_a_carded_column(
    js_page: Page,
) -> None:
    """Over the pane, a column that has a card shows "<column> is already a filter" in the status bar until it leaves the pane, is dropped or the drag ends; a column without a card shows nothing."""
    js_page.evaluate(PANE)
    result = js_page.evaluate(
        """async () => {
          const { beginDrag, endDrag } = await import("/static/js/builder.js");
          const root = window.pane.root;
          const reason = document.getElementById("drop-reason");
          const shown = () => (reason.hidden ? null : reason.textContent);
          const fire = (target, type) =>
            target.dispatchEvent(new DragEvent(type, { dataTransfer: new DataTransfer(), bubbles: true, cancelable: true }));
          const over = (column) => {
            beginDrag(column);
            fire(root, "dragover");
            return shown();
          };
          const out = {};
          out.over = over({ name: "g", numeric: false });
          fire(root.querySelector(".filter-list"), "dragover");
          out.overChild = shown();
          fire(root, "dragleave");
          out.left = shown();
          over({ name: "g", numeric: false });
          fire(root, "drop");
          out.dropped = [shown(), window.pane.cards.length];
          over({ name: "g", numeric: false });
          document.dispatchEvent(new DragEvent("dragend"));
          out.ended = shown();
          out.uncarded = over({ name: "new", numeric: false });
          endDrag();
          return out;
        }"""
    )
    assert result == {
        "over": "g is already a filter",
        "overChild": "g is already a filter",
        "left": None,
        "dropped": [None, 3],
        "ended": None,
        "uncarded": None,
    }


def test_the_restore_point_is_the_latest_confirmed(js_page: Page) -> None:
    """A failure before a candidate is confirmed gets the previous point; an older candidate confirmed late does not replace a newer one."""
    result = js_page.evaluate(
        """async () => {
          const { RestorePoint } = await import("/static/js/filters.js");
          const point = new RestorePoint("start");
          const first = point.propose("one");
          const second = point.propose("two");
          const out = [point.point()];
          point.confirm(second);
          out.push(point.point());
          point.confirm(first);
          out.push(point.point());
          const third = point.propose("three");
          out.push(point.point());
          point.confirm(third);
          out.push(point.point());
          return out;
        }"""
    )
    assert result == ["start", "two", "two", "two", "three"]


@pytest.mark.parametrize(("narrowed", "sends"), [(False, False), (True, True)])
def test_a_summary_loaded_again_gives_the_whole_range_of_the_new_values(
    clock_page: Page, narrowed: bool, sends: bool
) -> None:
    """A numeric card whose values changed (a column transformed, Issue #632) takes the whole range of the new values, in the state sent too: a range narrowed before, or taken back to the whole range, is not kept in the settings."""
    page = clock_page
    page.evaluate(PANE)
    result = page.evaluate(
        """async (narrowed) => {
          const pane = window.pane;
          const [n] = pane.cards;
          n.range = [2, 8];
          pane.commit();
          if (!narrowed) {
            n.range = [0, 10];
            pane.commit();
          }
          window.fetch = async () =>
            new Response(JSON.stringify({ numeric: true, min: 0, max: 10000, nulls: 0, integer: true, temporal: null }));
          await pane.reloadSummary("n");
          const sends = pane.commit();
          const { filterSettings } = await import("/static/js/filters.js");
          return { sends, range: n.range, kept: filterSettings(pane.sent)[0].range, conditions: pane.conditions() };
        }""",
        narrowed,
    )
    assert result == {"sends": sends, "range": [0, 10000], "kept": None, "conditions": []}


def test_a_card_without_a_condition_goes_to_the_state_sent(clock_page: Page) -> None:
    """Adding or removing a card that sets no condition sends nothing, but the state sent has it or not, so that a restore to it keeps the cards of the request."""
    page = clock_page
    page.evaluate(PANE)
    result = page.evaluate(
        """async () => {
          const pane = window.pane;
          const sent = window.changes;
          const id = pane.cards[2];
          pane.remove(id);
          const removed = pane.sent.map((s) => s.card.name);
          pane.add({ name: "id", numeric: false });
          const added = pane.sent.map((s) => s.card.name);
          while (!pane.cards[2].summary) await new Promise((r) => setTimeout(r, 10));
          const point = pane.sent;
          pane.cards[1].levels.add("a");
          pane.commit();
          pane.restore(point);
          return {
            removed,
            added,
            names: pane.cards.map((c) => c.name),
            conditions: pane.conditions(),
            changes: window.changes - sent,
          };
        }"""
    )
    assert result == {
        "removed": ["n", "g"],
        "added": ["n", "g", "id"],
        "names": ["n", "g", "id"],
        "conditions": [],
        "changes": 1,
    }


# A filter pane of one card of candidates (id: 300 levels v1 to v300, v<i>
# with i rows, and `nulls` missing values, 4 by default), whose summary comes
# from a stub of `fetch` at once, and whose
# searches wait in `window.requests` until a test answers them
# (`window.answer(i)` with the levels the server would find, or a body and a
# status). `onChange` keeps the conditions sent in `window.sent`.
CANDIDATES = """async (nulls = 4) => {
  const universe = Array.from({ length: 300 }, (_, i) => [`v${i + 1}`, i + 1]);
  window.find = (q, order) => {
    const words = q.toLowerCase().split(/\\s+/).filter(Boolean);
    let found = universe.filter(([v]) => words.every((w) => v.toLowerCase().includes(w)));
    if (order === "count") found = [...found].sort((a, b) => b[1] - a[1]);
    return { levels: found.slice(0, 100), truncated: found.length > 100, n_levels: 300 };
  };
  window.requests = [];
  window.fetch = (url) => {
    const u = new URL(url, location.href);
    if (u.pathname === "/api/summary") {
      return Promise.resolve(new Response(JSON.stringify(
        { numeric: false, levels: null, n_levels: 310, nulls, rows: 45154 })));
    }
    return new Promise((resolve) =>
      window.requests.push({ params: Object.fromEntries(u.searchParams), resolve }));
  };
  window.answer = (i, body, status = 200) => {
    const { params, resolve } = window.requests[i];
    resolve(new Response(JSON.stringify(body ?? window.find(params.q, params.order)), { status }));
    return new Promise((r) => setTimeout(r, 20));
  };
  document.body.innerHTML = `
    <div id="filters"><div class="filter-head">
    <button class="filter-up"></button><button class="filter-down"></button></div>
    <div class="filter-resize"></div><div class="filter-list"></div></div>
    <span id="drop-reason" hidden></span>`;
  const { FilterPane } = await import("/static/js/filters.js");
  window.sent = [];
  const pane = new FilterPane(
    document.getElementById("filters"),
    (conditions) => window.sent.push(conditions),
  );
  pane.add({ name: "id", numeric: false });
  while (!window.requests.length) await new Promise((r) => setTimeout(r, 10));
  window.pane = pane;
  window.card = pane.cards[0];
  // What the card shows.
  window.view = () => {
    const root = window.card.element;
    const rows = (sel) => [...root.querySelectorAll(sel)].map((l) => ({
      name: l.querySelector(".filter-level-name").textContent,
      checked: l.querySelector("input").checked,
    }));
    const shown = (sel) => {
      const e = root.querySelector(sel);
      return e && !e.hidden ? e.textContent : null;
    };
    return {
      listed: rows(".filter-card-body > .filter-levels .filter-level:not(.filter-null)"),
      nulls: rows(".filter-card-body > .filter-levels .filter-null"),
      picked: rows(".filter-picked .filter-level"),
      status: shown(".filter-candidates-status"),
      more: shown(".filter-truncated"),
      search: !!root.querySelector(".filter-search"),
      contains: !!root.querySelector(".filter-contains"),
      modes: [...root.querySelectorAll(".filter-mode button")].map((b) => b.textContent),
      // Whether the card's "…" menu has "Sort by" (opened and closed again).
      sort: (() => {
        const button = root.querySelector(".filter-card-menu");
        button.click();
        const sorts = document.querySelector(".filter-card-actions [data-order]") !== null;
        button.click();
        return sorts;
      })(),
      body: root.querySelector(".filter-card-body").textContent,
    };
  };
  // Ticks or unticks a level the card shows.
  window.tick = (name) => {
    const row = [...window.card.element.querySelectorAll(".filter-level")].find(
      (l) => l.querySelector(".filter-level-name").textContent === name);
    row.querySelector("input").click();
  };
  window.search = (q) => {
    const input = window.card.element.querySelector(".filter-search input");
    input.value = q;
    input.dispatchEvent(new Event("input"));
    window.card.element.querySelector(".filter-search-go").click();
  };
  window.sortBy = (order) => {
    window.card.element.querySelector(".filter-card-menu").click();
    document.querySelector(`.filter-card-actions [data-order="${order}"]`).click();
  };
}"""


def _candidates(page: Page, nulls: int = 4) -> None:
    """Open the pane of one card of candidates, its first search waiting; its column has `nulls` missing values."""
    page.evaluate(CANDIDATES, nulls)


def test_the_first_search_shows_the_candidates(js_page: Page) -> None:
    """Until the first answer the card tells it counts; then the first 100 by name, the note of the limit, the modes and Sort by."""
    page = js_page
    _candidates(page)
    assert page.evaluate("() => window.view().body") == "Counting candidates…"
    page.evaluate("() => window.answer(0)")
    view = page.evaluate("() => window.view()")
    assert len(view["listed"]) == 100
    assert view["listed"][0] == {"name": "v1", "checked": False}
    assert view["more"] == "Showing the first 100. Narrow the search"
    assert view["status"] is None
    assert view["modes"] == ["Select levels", "Contains"]
    assert view["sort"]
    params = page.evaluate("() => window.requests.map((r) => r.params)")
    assert params == [{"column": "id", "q": "", "order": "name"}]


def test_the_ticks_stay_over_searches_and_orders(js_page: Page) -> None:
    """Ticks stay over another query and another order; one the candidates do not list shows apart, ticked; neither sends a condition."""
    page = js_page
    _candidates(page)
    result = page.evaluate(
        """async () => {
          await window.answer(0);
          window.tick("v5");
          window.tick("v7");
          window.pane.commit();
          const before = window.sent.length;
          window.search("v7");
          await window.answer(1);
          const searched = window.view();
          window.sortBy("count");
          await window.answer(2);
          const sorted = window.view();
          await new Promise((r) => setTimeout(r, 500));
          return {
            searched, sorted,
            params: window.requests.map((r) => r.params),
            sent: window.sent.length - before,
            conditions: window.pane.conditions(),
          };
        }"""
    )
    searched = result["searched"]
    assert searched["listed"][0] == {"name": "v7", "checked": True}
    assert [r["name"] for r in searched["listed"]] == [
        "v7",
        *[f"v7{i}" for i in range(10)],
    ]
    assert searched["picked"] == [{"name": "v5", "checked": True}]
    assert searched["more"] is None
    sorted_ = result["sorted"]
    assert [r["name"] for r in sorted_["listed"]][:2] == ["v79", "v78"]
    assert {"name": "v7", "checked": True} in sorted_["listed"]
    assert result["params"][1:] == [
        {"column": "id", "q": "v7", "order": "name"},
        {"column": "id", "q": "v7", "order": "count"},
    ]
    assert result["sent"] == 0
    assert result["conditions"] == [{"column": "id", "levels": ["v5", "v7"]}]


def test_a_ticked_level_apart_is_unticked_and_all_are_cleared(js_page: Page) -> None:
    """A level apart from the candidates unticks there; "Clear all" clears those apart too."""
    page = js_page
    _candidates(page)
    result = page.evaluate(
        """async () => {
          await window.answer(0);
          window.tick("v1");
          window.tick("v2");
          window.tick("v3");
          window.search("v3");
          await window.answer(1);
          const apart = window.view().picked.map((r) => r.name);
          window.card.element.querySelector(".filter-picked input").click();
          const after = window.view().picked.map((r) => r.name);
          await new Promise((r) => setTimeout(r, 500));
          const committed = window.sent.at(-1);
          window.card.element.querySelector(".filter-note .filter-reset").click();
          return {
            apart, after, committed,
            cleared: window.sent.at(-1),
            view: window.view(),
            levels: [...window.card.levels],
          };
        }"""
    )
    assert result["apart"] == ["v1", "v2"]
    assert result["after"] == ["v2"]
    assert result["committed"] == [{"column": "id", "levels": ["v2", "v3"]}]
    assert result["cleared"] == []
    assert result["levels"] == []
    assert result["view"]["picked"] == []
    assert not any(r["checked"] for r in result["view"]["listed"])


def test_older_answers_and_those_of_a_removed_card_are_dropped(js_page: Page) -> None:
    """An answer to an older request of the card, and one to a card removed since, change nothing."""
    page = js_page
    _candidates(page)
    result = page.evaluate(
        """async () => {
          await window.answer(0);
          window.search("v1");
          window.search("v2");
          await window.answer(2);
          await window.answer(1);
          const latest = window.view().listed[0].name;
          window.search("v3");
          const card = window.card;
          window.pane.remove(card);
          await window.answer(3);
          return { latest, shown: card.shown, loading: card.loading };
        }"""
    )
    assert result["latest"] == "v2"
    assert result["shown"] == {"query": "v2", "order": "name"}
    assert result["loading"] is True


def test_a_column_with_too_many_levels_gets_the_text_box_alone(js_page: Page) -> None:
    """An answer without levels leaves the text box, with the server's count, and no modes or Sort by."""
    page = js_page
    _candidates(page)
    page.evaluate(
        "() => window.answer(0, { levels: null, truncated: false, n_levels: 3000000 })"
    )
    view = page.evaluate("() => window.view()")
    assert view["contains"]
    assert not view["search"]
    assert view["modes"] == []
    assert not view["sort"]
    assert view["body"].startswith(
        "Too many levels (about 3,000,000): filter by text"
    )


def test_a_failure_shows_the_error_and_retries_with_the_same_search(
    js_page: Page,
) -> None:
    """A failed search shows its error and a retry, keeps the ticks, and the retry asks the same query and order."""
    page = js_page
    _candidates(page)
    result = page.evaluate(
        """async () => {
          await window.answer(0);
          window.tick("v4");
          window.sortBy("count");
          await window.answer(1);
          window.search("v4");
          await window.answer(2, { detail: "worker failed" }, 500);
          const failed = window.view();
          window.card.element.querySelector(".filter-error button").click();
          const retried = window.requests[3].params;
          await window.answer(3);
          return { failed, retried, after: window.view(), levels: [...window.card.levels] };
        }"""
    )
    assert result["failed"]["status"] == "Error: worker failedRetry"
    assert result["failed"]["picked"] == [{"name": "v4", "checked": True}]
    assert result["retried"] == {"column": "id", "q": "v4", "order": "count"}
    assert result["after"]["status"] is None
    assert result["levels"] == ["v4"]


def test_a_failed_first_search_retries(js_page: Page) -> None:
    """A failed first search shows its error and a retry instead of the candidates."""
    page = js_page
    _candidates(page)
    page.evaluate("() => window.answer(0, { detail: 'boom' }, 500)")
    assert page.evaluate("() => window.view().body") == "Error: boomRetry"
    page.evaluate(
        "() => window.card.element.querySelector('.filter-error button').click()"
    )
    page.evaluate("() => window.answer(1)")
    assert len(page.evaluate("() => window.view().listed")) == 100


def test_the_modes_keep_their_own_state(js_page: Page) -> None:
    """Each mode keeps its state: back to the levels, the ticks, query and order come back, and only the mode shown sets the condition."""
    page = js_page
    _candidates(page)
    result = page.evaluate(
        """async () => {
          await window.answer(0);
          window.tick("v9");
          window.search("v9");
          await window.answer(1);
          window.sortBy("count");
          await window.answer(2);
          window.pane.commit();
          const mode = (m) => window.card.element.querySelector(`.filter-mode [data-mode="${m}"]`).click();
          mode("contains");
          const text = window.view();
          const box = window.card.element.querySelector(".filter-contains input");
          box.value = "v1 0";
          box.dispatchEvent(new Event("change"));
          const contains = window.sent.at(-1);
          mode("pick");
          const back = window.view();
          const picked = window.sent.at(-1);
          mode("contains");
          const again = window.card.element.querySelector(".filter-contains input").value;
          const againConditions = window.pane.conditions();
          mode("pick");
          return {
            text, contains, back, picked, again, againConditions,
            input: window.card.element.querySelector(".filter-search input").value,
            requests: window.requests.length,
          };
        }"""
    )
    assert not result["text"]["search"]
    assert not result["text"]["sort"]
    assert result["contains"] == [{"column": "id", "contains": "v1 0"}]
    assert result["back"]["listed"][0] == {"name": "v99", "checked": False}
    assert {"name": "v9", "checked": True} in result["back"]["listed"]
    assert result["back"]["sort"]
    assert result["input"] == "v9"
    assert result["picked"] == [{"column": "id", "levels": ["v9"]}]
    assert result["again"] == "v1 0"
    assert result["againConditions"] == [{"column": "id", "contains": "v1 0"}]
    # Switching shows what was fetched: no search is sent.
    assert result["requests"] == 3


def test_enter_searches_unless_it_commits_a_conversion(js_page: Page) -> None:
    """Enter in the search box searches; the Enter of an IME conversion, typing and leaving do not."""
    page = js_page
    _candidates(page)
    result = page.evaluate(
        """async () => {
          await window.answer(0);
          const input = window.card.element.querySelector(".filter-search input");
          input.value = "v2";
          input.dispatchEvent(new Event("input"));
          input.dispatchEvent(new Event("change"));
          input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", isComposing: true }));
          input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter", keyCode: 229 }));
          const typed = window.requests.length;
          input.dispatchEvent(new KeyboardEvent("keydown", { key: "Enter" }));
          return { typed, after: window.requests.length, q: window.requests.at(-1).params.q };
        }"""
    )
    assert result == {"typed": 1, "after": 2, "q": "v2"}


def test_restore_gives_back_the_mode_ticks_query_and_order(js_page: Page) -> None:
    """`restore` puts back a card of candidates' mode, ticks, query and order, and fetches the candidates of that query and order again."""
    page = js_page
    _candidates(page)
    result = page.evaluate(
        """async () => {
          await window.answer(0);
          window.tick("v3");
          window.pane.commit();
          const snapshot = window.pane.snapshot();
          window.tick("v4");
          window.search("v4");
          await window.answer(1);
          window.sortBy("count");
          await window.answer(2);
          window.card.element.querySelector('.filter-mode [data-mode="contains"]').click();
          window.pane.restore(snapshot);
          const asked = window.requests.at(-1).params;
          await window.answer(3);
          return {
            asked,
            mode: window.card.mode,
            levels: [...window.card.levels],
            conditions: window.pane.conditions(),
            first: window.view().listed[0],
            input: window.card.element.querySelector(".filter-search input").value,
          };
        }"""
    )
    assert result["asked"] == {"column": "id", "q": "", "order": "name"}
    assert result["mode"] == "pick"
    assert result["levels"] == ["v3"]
    assert result["conditions"] == [{"column": "id", "levels": ["v3"]}]
    assert result["first"] == {"name": "v1", "checked": False}
    assert result["input"] == ""


def test_filters_key_follows_the_conditions(js_page: Page) -> None:
    """Conditions of the same values have one key in any order of the cards; another range, levels or contains gives another."""
    result = js_page.evaluate(
        """async () => {
          const { filtersKey } = await import("/static/js/filters.js");
          const list = [
            { column: "a", range: [0, 1] },
            { column: "b", levels: ["p"] },
            { column: "c", contains: "x" },
          ];
          const copy = list.map((f) => ({ ...f }));
          const changed = [
            [{ ...list[0], range: [0, 2] }, list[1], list[2]],
            [list[0], { ...list[1], levels: ["p", "q"] }, list[2]],
            [list[0], list[1], { ...list[2], contains: "y" }],
          ];
          return {
            same: filtersKey(list) === filtersKey(copy),
            reordered: filtersKey(list) === filtersKey([list[2], list[0], list[1]]),
            changed: changed.map((other) => filtersKey(list) !== filtersKey(other)),
          };
        }"""
    )
    assert result == {"same": True, "reordered": True, "changed": [True, True, True]}


def test_card_kind_tells_how_a_card_sets_its_condition(js_page: Page) -> None:
    """A card is null before its summary, else range, pick, contains or listed, in that order."""
    kinds = js_page.evaluate(
        """async () => {
          const { cardKind } = await import("/static/js/filters.js");
          const text = { numeric: false, levels: null, n_levels: 5000, nulls: 0 };
          const found = { levels: [["a", 1]], n_levels: 5000, truncated: false };
          return [
            { numeric: false, summary: null, candidates: null, mode: "pick" },
            { numeric: true, summary: { numeric: true, min: 0, max: 1 }, candidates: null, mode: "pick" },
            { numeric: false, summary: text, candidates: found, mode: "pick" },
            { numeric: false, summary: text, candidates: found, mode: "contains" },
            { numeric: false, summary: text, candidates: false, mode: "contains" },
            { numeric: false, summary: { numeric: false, levels: [["a", 1]] }, candidates: null, mode: "pick" },
          ].map(cardKind);
        }"""
    )
    assert kinds == [None, "range", "pick", "contains", "contains", "listed"]


# A filter pane of the four kinds of cards: numeric (n), listed levels (g),
# picked candidates (id) and the text contained (t), each setting a condition.
FOUR_KINDS = """async () => {
  const summaries = {
    n: { numeric: true, min: 0, max: 10, nulls: 0, integer: true, temporal: null },
    g: { numeric: false, levels: [["a", 5], ["b", 3], ["c", 1]], n_levels: 3, nulls: 0 },
    id: { numeric: false, levels: null, n_levels: 5000, nulls: 0 },
    t: { numeric: false, levels: null, n_levels: 90000, nulls: 0 },
  };
  const candidates = {
    id: { levels: [["v1", 2], ["v2", 1]], n_levels: 5000, truncated: false },
    t: { levels: null, n_levels: 90000 },
  };
  window.fetch = async (url) => {
    const u = new URL(url, location.href);
    const column = u.searchParams.get("column");
    const body = u.pathname === "/api/summary" ? summaries[column] : candidates[column];
    return new Response(JSON.stringify(body));
  };
  document.body.innerHTML = `
    <div id="filters"><div class="filter-head">
    <button class="filter-up"></button><button class="filter-down"></button></div>
    <div class="filter-resize"></div><div class="filter-list"></div></div>
    <span id="drop-reason" hidden></span>`;
  const { FilterPane } = await import("/static/js/filters.js");
  const pane = new FilterPane(document.getElementById("filters"), () => {});
  for (const [name, numeric] of [["n", true], ["g", false], ["id", false], ["t", false]]) pane.add({ name, numeric });
  const ready = () => pane.cards.every((c) => c.summary && (c.summary.levels !== null || c.candidates !== null));
  while (!ready()) await new Promise((r) => setTimeout(r, 10));
  const [n, g, id, t] = pane.cards;
  n.range = [2, 7];
  g.levels = new Set(["b", "a"]);
  id.levels = new Set(["v2", "v1"]);
  t.contains = "ab";
  return { conditions: pane.conditions() };
}"""


def test_the_four_kinds_of_cards_give_their_conditions(
    js_page: Page,
) -> None:
    """Each kind of card sends its own condition, in the order of the columns."""
    got = js_page.evaluate(FOUR_KINDS)
    assert got["conditions"] == [
        {"column": "g", "levels": ["a", "b"]},
        {"column": "id", "levels": ["v1", "v2"]},
        {"column": "n", "range": [2, 7]},
        {"column": "t", "contains": "ab"},
    ]


def test_enter_in_an_end_of_a_numeric_card_leaves_it_unless_it_commits_a_conversion(
    js_page: Page,
) -> None:
    """Enter in the lower end of a numeric card leaves the field; the Enter of an IME conversion does not."""
    page = js_page
    page.evaluate(PANE)
    low = page.locator(".filter-range input").first
    low.focus()
    press_conversion_enters(low)
    assert low.evaluate("(field) => document.activeElement === field")
    press_plain_enter(low)
    assert not low.evaluate("(field) => document.activeElement === field")


# A filter pane of cards whose columns have missing values: a numeric one (n,
# 3 missing), one of levels (g, 2 missing, with a real "(null)" text), one of
# text (t, 4 missing) and a numeric one without finite values (e, 5
# missing), whose summaries come from a stub of `fetch`. `window.nullRow(name)`
# is a card's `(null)` row, `window.counter(name)` its count of ticked levels.
NULLS = """async () => {
  const summaries = {
    n: { numeric: true, min: 0, max: 10, nulls: 3, integer: true, temporal: null },
    g: { numeric: false, levels: [["(null)", 1], ["a", 2], ["b", 9]], n_levels: 3, nulls: 2 },
    t: { numeric: false, levels: null, n_levels: 90000, nulls: 4 },
    e: { numeric: true, min: null, max: null, nulls: 5, integer: false, temporal: null },
  };
  const candidates = { t: { levels: null, n_levels: 90000 } };
  window.fetch = async (url) => {
    const u = new URL(url, location.href);
    const column = u.searchParams.get("column");
    const body = u.pathname === "/api/summary" ? summaries[column] : candidates[column];
    return new Response(JSON.stringify(body));
  };
  document.body.innerHTML = `
    <div id="filters"><div class="filter-head">
    <button class="filter-up"></button><button class="filter-down"></button></div>
    <div class="filter-resize"></div><div class="filter-list"></div></div>
    <span id="drop-reason" hidden></span>`;
  const { FilterPane } = await import("/static/js/filters.js");
  const pane = new FilterPane(document.getElementById("filters"), () => {});
  for (const [name, numeric] of [["n", true], ["g", false], ["t", false], ["e", true]]) pane.add({ name, numeric });
  const ready = () => pane.cards.every((c) => c.summary && (c.summary.levels !== null || c.candidates !== null));
  while (!ready()) await new Promise((r) => setTimeout(r, 10));
  window.pane = pane;
  const card = (name) => pane.cards.find((c) => c.name === name);
  window.nullRow = (name) => card(name).element.querySelector(".filter-null");
  window.counter = (name) => card(name).element.querySelector(".filter-note > span")?.textContent;
  window.names = (name) =>
    [...card(name).element.querySelectorAll(".filter-level-name")].map((e) => e.textContent);
  window.untick = (name) => window.nullRow(name).querySelector("input").click();
}"""


def test_the_null_row_of_a_card_of_levels(js_page: Page) -> None:
    """The (null) row comes last in either order, unticked, marks a real "(null)" text, and sets the condition with the levels or alone; Clear all unticks it."""
    page = js_page
    page.evaluate(NULLS)
    result = page.evaluate(
        """async () => {
          const pane = window.pane;
          const g = pane.cards[1];
          const out = { names: window.names("g"), idle: window.counter("g") };
          out.ticked = window.nullRow("g").querySelector("input").checked;
          out.count = window.nullRow("g").querySelector(".filter-level-count").textContent;
          g.order = "count";
          g.arrange();
          out.byCount = window.names("g");
          window.untick("g");
          out.alone = { conditions: pane.conditions(), counter: window.counter("g") };
          const boxes = [...g.element.querySelectorAll(".filter-level input")];
          boxes[0].click();
          boxes[2].click();
          out.both = { conditions: pane.conditions(), counter: window.counter("g") };
          g.element.querySelector(".filter-note .filter-reset").click();
          out.cleared = {
            conditions: pane.conditions(),
            counter: window.counter("g"),
            ticked: window.nullRow("g").querySelector("input").checked,
          };
          return out;
        }"""
    )
    assert result["names"] == ["(null)(text)", "a", "b", "(null)"]
    assert result["byCount"] == ["b", "a", "(null)(text)", "(null)"]
    assert result["idle"] == "3 levels (select to filter)"
    assert not result["ticked"]
    assert result["count"] == "2"
    assert result["alone"] == {
        "conditions": [{"column": "g", "nulls": True}],
        "counter": "null selected",
    }
    assert result["both"] == {
        "conditions": [{"column": "g", "levels": ["(null)", "b"], "nulls": True}],
        "counter": "2 of 3 levels and null selected",
    }
    assert result["cleared"] == {
        "conditions": [],
        "counter": "3 levels (select to filter)",
        "ticked": False,
    }


def test_the_null_row_of_a_numeric_card(js_page: Page) -> None:
    """The (null) row of a numeric card is ticked: unticked it leaves the missing rows out, ticked with a range narrowed it keeps them too; Full range keeps the tick; a column without finite values has it too."""
    page = js_page
    page.evaluate(NULLS)
    result = page.evaluate(
        """async () => {
          const pane = window.pane;
          const n = pane.cards[0];
          const state = () => ({
            conditions: pane.conditions().filter((c) => c.column === "n"),
          });
          const out = { ticked: window.nullRow("n").querySelector("input").checked, whole: state() };
          n.range = [2, 7];
          out.narrowed = state();
          window.untick("n");
          out.narrowedOff = state();
          n.element.querySelector(".filter-range .filter-reset").click();
          out.wholeOff = { ...state(), ticked: window.nullRow("n").querySelector("input").checked };
          out.empty = !!window.nullRow("e");
          out.note = n.element.querySelector(".filter-note").textContent;
          return out;
        }"""
    )
    assert result["ticked"]
    assert result["whole"] == {"conditions": []}
    assert result["narrowed"] == {
        "conditions": [{"column": "n", "range": [2, 7], "nulls": True}],
    }
    assert result["narrowedOff"] == {
        "conditions": [{"column": "n", "range": [2, 7]}],
    }
    assert result["wholeOff"] == {
        "conditions": [{"column": "n", "nulls": False}],
        "ticked": False,
    }
    assert result["empty"]
    assert "null" not in result["note"]


def test_the_null_row_of_a_text_box(js_page: Page) -> None:
    """The (null) row under the text box keeps the missing rows alone with a blank box, or besides the text."""
    page = js_page
    page.evaluate(NULLS)
    result = page.evaluate(
        """async () => {
          const pane = window.pane;
          const t = pane.cards[2];
          const row = window.nullRow("t");
          const out = { below: row.previousElementSibling.className, ticked: row.querySelector("input").checked };
          window.untick("t");
          out.alone = { conditions: pane.conditions() };
          const box = t.element.querySelector(".filter-contains input");
          box.value = "a1";
          box.dispatchEvent(new Event("change"));
          out.both = { conditions: pane.conditions() };
          out.note = t.element.querySelector(".filter-note").textContent;
          return out;
        }"""
    )
    assert result["below"] == "filter-contains"
    assert not result["ticked"]
    assert result["alone"] == {
        "conditions": [{"column": "t", "nulls": True}],
    }
    assert result["both"] == {
        "conditions": [{"column": "t", "contains": "a1", "nulls": True}],
    }
    assert "null" not in result["note"]


def test_a_card_without_missing_values_has_no_null_row(js_page: Page) -> None:
    """A column with no missing values gets no (null) row and no note of nulls."""
    page = js_page
    page.evaluate(PANE)
    rows = page.evaluate(
        """() => [...document.querySelectorAll('.filter-card')].map((c) =>
          [!!c.querySelector('.filter-null'), c.textContent.includes('null')])"""
    )
    assert rows == [[False, False], [False, False], [False, False]]


def test_the_null_row_of_candidates(js_page: Page) -> None:
    """The (null) row comes last past the 100 candidates and with none found, is not one of them nor of the picked ones, keeps its tick per mode and is unticked by Clear all."""
    page = js_page
    _candidates(page)
    result = page.evaluate(
        """async () => {
          await window.answer(0);
          const pane = window.pane;
          const rows = () => [...window.card.element.querySelectorAll(".filter-card-body > .filter-levels .filter-level")];
          const counter = () => window.card.element.querySelector(".filter-note > span").textContent;
          const out = { first: window.view(), last: rows().at(-1).classList.contains("filter-null") };
          window.tick("(null)");
          window.tick("v2");
          out.ticked = { conditions: pane.conditions(), counter: counter() };
          window.search("zzz");
          await window.answer(1);
          out.none = window.view();
          const mode = (m) => window.card.element.querySelector(`.filter-mode [data-mode="${m}"]`).click();
          mode("contains");
          out.contains = {
            nulls: window.card.element.querySelector(".filter-null input").checked,
            conditions: pane.conditions(),
          };
          mode("pick");
          out.back = window.view().nulls;
          window.card.element.querySelector(".filter-note .filter-reset").click();
          out.cleared = { nulls: window.view().nulls, conditions: pane.conditions() };
          return out;
        }"""
    )
    assert len(result["first"]["listed"]) == 100
    assert result["first"]["nulls"] == [{"name": "(null)", "checked": False}]
    assert result["last"]
    assert result["ticked"] == {
        "conditions": [{"column": "id", "levels": ["v2"], "nulls": True}],
        "counter": "1 of 300 levels and null selected",
    }
    assert result["none"]["status"] == "No matching candidates"
    assert result["none"]["listed"] == []
    assert result["none"]["nulls"] == [{"name": "(null)", "checked": True}]
    assert result["none"]["picked"] == [{"name": "v2", "checked": True}]
    assert result["contains"] == {"nulls": False, "conditions": []}
    assert result["back"] == [{"name": "(null)", "checked": True}]
    assert result["cleared"] == {
        "nulls": [{"name": "(null)", "checked": False}],
        "conditions": [],
    }


def test_snapshot_and_filters_key_hold_the_null_ticks(js_page: Page) -> None:
    """`restore` puts back the (null) ticks, and `filtersKey` tells conditions apart by `nulls`."""
    page = js_page
    page.evaluate(NULLS)
    result = page.evaluate(
        """async () => {
          const { filtersKey } = await import("/static/js/filters.js");
          const pane = window.pane;
          const before = pane.snapshot();
          window.untick("n");
          window.untick("g");
          const changed = pane.conditions();
          const after = pane.snapshot();
          pane.restore(before);
          const back = { conditions: pane.conditions(), tick: window.nullRow("n").querySelector("input").checked };
          pane.restore(after);
          const again = { conditions: pane.conditions(), tick: window.nullRow("g").querySelector("input").checked };
          const key = (nulls) => filtersKey([{ column: "g", levels: ["a"], ...(nulls === undefined ? {} : { nulls }) }]);
          return { changed, back, again, keys: [key() === key(false), key() === key(true)] };
        }"""
    )
    assert result["changed"] == [
        {"column": "g", "nulls": True},
        {"column": "n", "nulls": False},
    ]
    assert result["back"] == {"conditions": [], "tick": True}
    assert result["again"] == {"conditions": result["changed"], "tick": True}
    assert result["keys"] == [True, False]


# A filter pane without cards whose `fetch` is a stub: the summaries of n
# (numeric), g (3 levels) and id (too many levels to list, its candidates
# searched), each answered with `window.failing[column]` (200 by default):
# a status, or a list of statuses whose first each request takes (200 once
# empty). `POST /api/summaries` answers each column as `GET /api/summary`
# would, in its `summaries` or its `errors`. Every request is kept in
# `window.requests` as its path and parameters (the body of a POST).
PREPARE = """async () => {
  const summaries = {
    n: { numeric: true, min: 0, max: 10, nulls: 0, integer: true, temporal: null },
    g: { numeric: false, levels: [["a", 5], ["b", 3], ["c", 1]], n_levels: 3, nulls: 0 },
    id: { numeric: false, levels: null, n_levels: 5000, nulls: 0 },
  };
  window.failing = {};
  window.requests = [];
  const status = (column) => {
    const failing = window.failing[column] ?? 200;
    return Array.isArray(failing) ? (failing.shift() ?? 200) : failing;
  };
  window.fetch = async (url, init) => {
    const u = new URL(url, location.href);
    if (u.pathname === "/api/summaries") {
      const { columns } = JSON.parse(init.body);
      window.requests.push([u.pathname, { columns }]);
      const answer = { summaries: {}, errors: {} };
      for (const column of columns) {
        const code = status(column);
        if (code === 200) answer.summaries[column] = summaries[column];
        else answer.errors[column] = { status: code, detail: "broken" };
      }
      return new Response(JSON.stringify(answer));
    }
    const params = Object.fromEntries(u.searchParams);
    window.requests.push([u.pathname, params]);
    const code = status(params.column);
    if (code !== 200) return new Response(JSON.stringify({ detail: "broken" }), { status: code });
    if (u.pathname === "/api/summary") return new Response(JSON.stringify(summaries[params.column]));
    return new Response(JSON.stringify({ levels: [["v1", 2], ["v2", 1]], truncated: false, n_levels: 5000 }));
  };
  document.body.innerHTML = `
    <div id="filters"><div class="filter-head">
    <button class="filter-up"></button><button class="filter-down"></button></div>
    <div class="filter-resize"></div><div class="filter-list"></div></div>
    <span id="drop-reason" hidden></span>`;
  const { FilterPane } = await import("/static/js/filters.js");
  window.sent = [];
  window.pane = new FilterPane(
    document.getElementById("filters"),
    (conditions) => window.sent.push(conditions),
  );
  const nulls = { range: true, pick: false, contains: false, listed: false };
  const entry = (name, numeric, more) =>
    ({ name, numeric, range: null, levels: [], contains: "", nulls, mode: "pick", query: "", order: "name", ...more });
  window.settings = [
    entry("n", true, { range: [2, 5] }),
    entry("g", false, { levels: ["a"] }),
    entry("id", false, { levels: ["v1"], query: "v", order: "count" }),
  ];
}"""


def test_prepared_settings_give_their_conditions_at_once(js_page: Page) -> None:
    """After `prepare`, the conditions taken right after `applySettings` are those of the settings (Issue #342): nothing is sent, the candidates are those of the card's query and order, and nothing is fetched again."""
    page = js_page
    page.evaluate(PREPARE)
    result = page.evaluate(
        """async () => {
          await window.pane.prepare(window.settings);
          const fetched = window.requests.length;
          window.pane.applySettings(window.settings);
          const conditions = window.pane.conditions();
          await new Promise((r) => setTimeout(r, 50));
          return {
            conditions,
            sent: window.sent,
            requests: window.requests,
            fetchedAfter: window.requests.length - fetched,
          };
        }"""
    )
    assert result["conditions"] == [
        {"column": "g", "levels": ["a"]},
        {"column": "id", "levels": ["v1"]},
        {"column": "n", "range": [2, 5]},
    ]
    assert result["sent"] == []
    assert result["requests"] == [
        ["/api/summaries", {"columns": ["n", "g", "id"]}],
        ["/api/filter-levels", {"column": "id", "q": "v", "order": "count"}],
    ]
    assert result["fetchedAfter"] == 0


def test_prepare_asks_again_for_the_columns_cancelled_only(clock_page: Page) -> None:
    """A column whose summary a newer task cancelled (409) is asked for again alone, after `SUMMARY_RETRY_MS`; then the conditions are those of the settings."""
    page = clock_page
    page.clock.install()
    page.evaluate(PREPARE)
    page.evaluate(
        """() => {
          window.failing.g = [409];
          window.done = window.pane.prepare(window.settings).then(() => "ok", (error) => error.message);
        }"""
    )
    page.wait_for_function("window.requests.length === 2")
    first = page.evaluate("window.requests.slice()")
    page.clock.run_for(300)
    result = page.evaluate(
        """async () => {
          const outcome = await window.done;
          window.pane.applySettings(window.settings);
          return { outcome, requests: window.requests.slice(2), conditions: window.pane.conditions() };
        }"""
    )
    assert first == [
        ["/api/summaries", {"columns": ["n", "g", "id"]}],
        ["/api/filter-levels", {"column": "id", "q": "v", "order": "count"}],
    ]
    assert result == {
        "outcome": "ok",
        "requests": [["/api/summaries", {"columns": ["g"]}]],
        "conditions": [
            {"column": "g", "levels": ["a"]},
            {"column": "id", "levels": ["v1"]},
            {"column": "n", "range": [2, 5]},
        ],
    }


def test_prepare_skips_the_cards_the_pane_knows(js_page: Page) -> None:
    """A column whose card was added before keeps that card: `prepare` fetches nothing for it."""
    page = js_page
    page.evaluate(PREPARE)
    result = page.evaluate(
        """async () => {
          window.pane.add({ name: "g", numeric: false });
          while (!window.pane.cards[0].summary) await new Promise((r) => setTimeout(r, 10));
          const card = window.pane.cards[0];
          window.requests.length = 0;
          await window.pane.prepare(window.settings.slice(1, 2));
          window.pane.applySettings(window.settings.slice(1, 2));
          return {
            requests: window.requests,
            same: window.pane.cards[0] === card,
            conditions: window.pane.conditions(),
          };
        }"""
    )
    assert result == {"requests": [], "same": True, "conditions": [{"column": "g", "levels": ["a"]}]}


@pytest.mark.parametrize(
    ("column", "message"),
    [
        ("g", "Could not read the summary of the filter column g: broken"),
        ("n", "Could not read the summary of the filter column n: broken"),
        ("id", "Could not read the candidates of the filter column id: broken"),
    ],
)
def test_prepare_fails_when_a_summary_or_candidates_fail(js_page: Page, column: str, message: str) -> None:
    """A summary (400 for g, 500 for n) or a first search that fails rejects `prepare` with its reason: the settings would be drawn without that card's condition."""
    page = js_page
    page.evaluate(PREPARE)
    result = page.evaluate(
        """async (column) => {
          if (column === "id") window.fetch = ((fetch) => (url, init) =>
            url.includes("filter-levels") ? Promise.resolve(new Response(JSON.stringify({ detail: "broken" }), { status: 500 })) : fetch(url, init))(window.fetch);
          else window.failing[column] = column === "g" ? 400 : 500;
          try {
            await window.pane.prepare(window.settings);
            return null;
          } catch (error) {
            return error.message;
          }
        }""",
        column,
    )
    assert result == message


# A filter pane of five cards, whose summaries come from a stub of `fetch`
# that counts its calls in `window.fetches`: three cards of levels listed (g
# of six levels, h of two with missing values and a real "(null)" text, f of
# two), a numeric one (n) and one of candidates (id). `onChange` counts its
# calls in `window.changes`.
LEVEL_SEARCH = """async () => {
  const summaries = {
    g: { numeric: false, levels: [["ID2", 4], ["ID10", 6], ["abc", 1], ["a.c", 9], ["Alpha beta", 2], ["", 3]], n_levels: 6, nulls: 0 },
    h: { numeric: false, levels: [["(null)", 1], ["x", 2]], n_levels: 2, nulls: 5 },
    f: { numeric: false, levels: [["false", 3], ["true", 4]], n_levels: 2, nulls: 0 },
    n: { numeric: true, min: 0, max: 10, nulls: 0, integer: true, temporal: null },
    id: { numeric: false, levels: null, n_levels: 5000, nulls: 0 },
  };
  window.fetches = 0;
  window.fetch = async (url) => {
    window.fetches++;
    const u = new URL(url, location.href);
    const body = u.pathname === "/api/summary"
      ? summaries[u.searchParams.get("column")]
      : { levels: [["v1", 1]], truncated: false, n_levels: 5000 };
    return new Response(JSON.stringify(body));
  };
  document.body.innerHTML = `
    <div id="filters"><div class="filter-head">
    <button class="filter-up"></button><button class="filter-down"></button></div>
    <div class="filter-resize"></div><div class="filter-list"></div></div>
    <span id="drop-reason" hidden></span>`;
  const { FilterPane, RestorePoint, filterSettings, filtersKey } = await import("/static/js/filters.js");
  window.changes = 0;
  const pane = new FilterPane(document.getElementById("filters"), () => window.changes++);
  for (const [name, numeric] of [["g", false], ["h", false], ["f", false], ["n", true], ["id", false]]) pane.add({ name, numeric });
  const ready = () => pane.cards.every((c) => c.summary && (c.summary.levels !== null || c.candidates !== null));
  while (!ready()) await new Promise((r) => setTimeout(r, 10));
  Object.assign(window, { pane, RestorePoint, filterSettings, filtersKey });
  window.card = (name) => pane.cards.find((c) => c.name === name);
  const body = (name) => window.card(name).element.querySelector(".filter-card-body");
  // The names of the levels listed, the (null) row apart.
  window.listed = (name) =>
    [...body(name).querySelectorAll(":scope > .filter-levels .filter-level:not(.filter-null) .filter-level-name")].map((e) => e.textContent);
  // The rows under "Selected", null when it is hidden.
  window.picked = (name) => {
    const part = body(name).querySelector(".filter-picked");
    if (part.hidden) return null;
    return [...part.querySelectorAll(".filter-level")].map((l) => ({
      name: l.querySelector(".filter-level-name").textContent,
      count: l.querySelector(".filter-level-count").textContent,
      checked: l.querySelector("input").checked,
    }));
  };
  window.searchState = (name) => {
    const e = body(name).querySelector(".filter-candidates-status");
    return e.hidden ? null : e.textContent;
  };
  window.list = (name) => body(name).querySelector(":scope > .filter-levels");
  window.tick = (name, level) =>
    [...body(name).querySelectorAll(".filter-level")]
      .find((l) => l.querySelector(".filter-level-name").textContent === level)
      .querySelector("input")
      .click();
}"""

# The index of each card of `LEVEL_SEARCH` in the pane.
SEARCH_CARDS = {"g": 0, "h": 1, "f": 2, "n": 3, "id": 4}


def _level_search(page: Page) -> None:
    """Open the pane of `LEVEL_SEARCH`, every summary and candidates loaded."""
    page.evaluate(LEVEL_SEARCH)


def _type(page: Page, name: str, text: str) -> None:
    """Fill the search box of the card `name` with `text`, as typing does (no Enter)."""
    card = page.locator("#filters .filter-card").nth(SEARCH_CARDS[name])
    card.locator(".filter-search input").fill(text)


def test_every_card_with_its_levels_listed_has_a_search_box(js_page: Page) -> None:
    """A card of 2 levels and one of 6 have one search box without Search; a numeric card has none; a card of candidates keeps its box with Search."""
    page = js_page
    _level_search(page)
    result = page.evaluate(
        """() => Object.fromEntries(["g", "h", "f", "n", "id"].map((name) => {
          const element = window.card(name).element;
          return [name, {
            boxes: element.querySelectorAll(".filter-search input").length,
            go: element.querySelectorAll(".filter-search .filter-search-go").length,
          }];
        }))"""
    )
    assert result == {
        "g": {"boxes": 1, "go": 0},
        "h": {"boxes": 1, "go": 0},
        "f": {"boxes": 1, "go": 0},
        "n": {"boxes": 0, "go": 0},
        "id": {"boxes": 1, "go": 1},
    }


def test_each_keystroke_narrows_the_list_by_the_keywords(js_page: Page) -> None:
    """Each input lists the levels holding every word, ignoring case and order and taking `.` literally, in the order of the summary; a blank input lists them all."""
    page = js_page
    _level_search(page)
    every = page.evaluate("() => window.listed('g')")
    seen = {}
    for text in ["a", "A B", "beta alpha", "a.c", "id", "   "]:
        _type(page, text=text, name="g")
        seen[text] = page.evaluate("() => window.listed('g')")
    assert seen == {
        "a": ["abc", "a.c", "Alpha beta"],
        "A B": ["abc", "Alpha beta"],
        "beta alpha": ["Alpha beta"],
        "a.c": ["a.c"],
        "id": ["ID2", "ID10"],
        "   ": every,
    }
    assert len(every) == 6


def test_typing_in_the_search_sends_nothing(js_page: Page) -> None:
    """Typing words fetches nothing, calls no `onChange` and leaves the conditions as they were."""
    page = js_page
    _level_search(page)
    page.evaluate("() => { window.tick('g', 'abc'); window.pane.commit(); }")
    before = page.evaluate("() => [window.fetches, window.changes, window.pane.conditions()]")
    for text in ["a", "zz", "ID", ""]:
        _type(page, "g", text)
    after = page.evaluate("() => [window.fetches, window.changes, window.pane.conditions()]")
    assert after == before
    assert before[2] == [{"column": "g", "levels": ["abc"]}]


def test_ticked_levels_the_search_hides_show_under_selected(js_page: Page) -> None:
    """A ticked level the words do not match shows under Selected with its count and unticks there; with no such level, or no words, Selected hides."""
    page = js_page
    _level_search(page)
    page.evaluate("() => { window.tick('g', 'abc'); window.tick('g', 'ID2'); }")
    _type(page, "g", "id")
    narrowed = page.evaluate(
        """() => ({
          picked: window.picked("g"),
          listed: [...window.list("g").querySelectorAll(".filter-level")].map((l) => [
            l.querySelector(".filter-level-name").textContent, l.querySelector("input").checked]),
          levels: window.pane.conditions()[0].levels,
        })"""
    )
    assert narrowed == {
        "picked": [{"name": "abc", "count": "1", "checked": True}],
        "listed": [["ID2", True], ["ID10", False]],
        "levels": ["ID2", "abc"],
    }
    page.evaluate("() => window.tick('g', 'abc')")
    unticked = page.evaluate("() => [window.picked('g'), window.pane.conditions()[0].levels]")
    assert unticked == [None, ["ID2"]]
    _type(page, "g", "")
    cleared = page.evaluate("() => [window.listed('g').length, window.picked('g')]")
    assert cleared == [6, None]


def test_an_unticked_level_the_search_matches_stays_listed(js_page: Page) -> None:
    """Unticking a level listed by the words leaves its row in the list."""
    page = js_page
    _level_search(page)
    page.evaluate("() => window.tick('g', 'ID2')")
    _type(page, "g", "id")
    page.evaluate("() => window.tick('g', 'ID2')")
    assert page.evaluate("() => [window.listed('g'), window.picked('g')]") == [
        ["ID2", "ID10"],
        None,
    ]


def test_the_null_row_stays_last_and_no_match_says_so(js_page: Page) -> None:
    """The (null) row comes last whatever the words and stays alone when none matches; a card without it hides its list then, unless dragged to a height; `null` matches the real "(null)" text."""
    page = js_page
    _level_search(page)
    seen = {}
    for text in ["x", "null", "zzz"]:
        _type(page, "h", text)
        seen[text] = page.evaluate(
            """() => ({
              listed: window.listed("h"),
              last: window.list("h").lastElementChild.classList.contains("filter-null"),
              hidden: window.list("h").hidden,
              status: window.searchState("h"),
            })"""
        )
    assert seen == {
        "x": {"listed": ["x"], "last": True, "hidden": False, "status": None},
        "null": {"listed": ["(null)(text)"], "last": True, "hidden": False, "status": None},
        "zzz": {"listed": [], "last": True, "hidden": False, "status": "No matching levels"},
    }
    _type(page, "g", "zzz")
    assert page.evaluate("() => [window.list('g').hidden, window.searchState('g')]") == [
        True,
        "No matching levels",
    ]
    sized = page.evaluate(
        """() => {
          const g = window.card("g");
          g.listHeight = 120;
          window.pane.renderCard(g);
          return [window.list("g").hidden, window.searchState("g")];
        }"""
    )
    assert sized == [False, "No matching levels"]


def test_an_order_and_clear_all_keep_the_words(js_page: Page) -> None:
    """Count sorts the list and Selected and keeps the words; Clear all unticks the hidden levels too and hides Selected."""
    page = js_page
    _level_search(page)
    page.evaluate("() => { window.tick('g', 'ID2'); window.tick('g', 'ID10'); }")
    _type(page, "g", "a")
    by_name = page.evaluate("() => window.picked('g').map((r) => r.name)")
    result = page.evaluate(
        """() => {
          const g = window.card("g");
          g.order = "count";
          g.arrange();
          const sorted = {
            listed: window.listed("g"),
            picked: window.picked("g").map((r) => r.name),
            input: g.element.querySelector(".filter-search input").value,
          };
          g.element.querySelector(".filter-note .filter-reset").click();
          return { sorted, levels: [...g.levels], picked: window.picked("g") };
        }"""
    )
    assert by_name == ["ID2", "ID10"]
    assert result == {
        "sorted": {
            "listed": ["a.c", "Alpha beta", "abc"],
            "picked": ["ID10", "ID2"],
            "input": "a",
        },
        "levels": [],
        "picked": None,
    }


def test_the_words_stay_with_the_card_and_out_of_its_state(js_page: Page) -> None:
    """The words stay over drawing the card again and `restore`, are in no snapshot, setting or key, and a card added again has none."""
    page = js_page
    _level_search(page)
    page.evaluate("() => { window.tick('g', 'abc'); window.pane.commit(); }")
    key = page.evaluate("() => window.filtersKey(window.pane.conditions())")
    _type(page, "g", "Alpha")
    result = page.evaluate(
        """() => {
          const pane = window.pane;
          const view = () => ({
            input: window.card("g").element.querySelector(".filter-search input").value,
            listed: window.listed("g"),
          });
          pane.renderCard(window.card("g"));
          const drawn = view();
          const point = new window.RestorePoint(pane.snapshot());
          pane.restore(point.point());
          const restored = view();
          const snapshot = pane.snapshot();
          const own = JSON.stringify(snapshot.map(({ card, ...rest }) => rest));
          const settings = JSON.stringify(window.filterSettings(snapshot));
          return {
            drawn,
            restored,
            stateHasWords: /levelQuery|alpha/i.test(own),
            settingsHaveWords: /levelQuery|alpha/i.test(settings),
            key: window.filtersKey(pane.conditions()),
          };
        }"""
    )
    assert result["drawn"] == {"input": "Alpha", "listed": ["Alpha beta"]}
    assert result["restored"] == result["drawn"]
    assert not result["stateHasWords"]
    assert not result["settingsHaveWords"]
    assert result["key"] == key
    again = page.evaluate(
        """async () => {
          const pane = window.pane;
          pane.remove(window.card("g"));
          pane.add({ name: "g", numeric: false });
          while (!window.card("g").summary) await new Promise((r) => setTimeout(r, 10));
          return {
            words: window.card("g").levelQuery,
            input: window.card("g").element.querySelector(".filter-search input").value,
            listed: window.listed("g").length,
          };
        }"""
    )
    assert again == {"words": "", "input": "", "listed": 6}


# Returns the button of a card's ticked levels, `card` being the expression of
# the card: its text, title and whether it is disabled.
TOGGLE = """(card) => {
  const button = card.element.querySelector(".filter-note .filter-reset");
  return { text: button.textContent, title: button.title, disabled: button.disabled };
}"""


def _toggle(page: Page, card: str) -> dict:
    """Return the text, title and disabled state of the button of the card the JS expression `card` gives."""
    return page.evaluate(f"() => ({TOGGLE})({card})")


def test_the_button_selects_all_with_nothing_ticked_and_clears_otherwise(js_page: Page) -> None:
    """The button of a card of levels with missing values reads Select all with nothing ticked, Clear all with a level or (null) ticked, and Select all again once cleared."""
    page = js_page
    page.evaluate(NULLS)
    page.evaluate("() => { window.g = window.pane.cards.find((c) => c.name === 'g'); }")
    texts = [_toggle(page, "window.g")]
    page.evaluate("() => window.g.element.querySelectorAll('.filter-level input')[1].click()")
    texts.append(_toggle(page, "window.g"))
    page.evaluate(
        """() => {
          window.g.element.querySelectorAll('.filter-level input')[1].click();
          window.untick('g');
        }"""
    )
    texts.append(_toggle(page, "window.g"))
    page.evaluate("() => window.g.element.querySelector('.filter-note .filter-reset').click()")
    texts.append(_toggle(page, "window.g"))
    clear = {"text": "Clear all", "title": "Clear the selected levels (no filtering)", "disabled": False}
    select = {"text": "Select all", "title": "Select all levels and null", "disabled": False}
    assert texts == [select, clear, clear, select]


def test_select_all_ticks_every_level_and_sends_at_once(js_page: Page) -> None:
    """Select all ticks every level, and (null) when the column has missing values, and sends the conditions at once."""
    page = js_page
    _level_search(page)
    result = page.evaluate(
        f"""() => Object.fromEntries(["h", "g"].map((name) => {{
          const card = window.card(name);
          const before = ({TOGGLE})(card);
          const sent = window.changes;
          card.element.querySelector(".filter-note .filter-reset").click();
          const condition = window.pane.conditions().find((c) => c.column === name);
          return [name, {{
            before,
            changes: window.changes - sent,
            condition,
            boxes: [...card.element.querySelectorAll(".filter-level input")].map((b) => b.checked),
            after: ({TOGGLE})(card).text,
          }}];
        }}))"""
    )
    assert result["h"] == {
        "before": {"text": "Select all", "title": "Select all levels and null", "disabled": False},
        "changes": 1,
        "condition": {"column": "h", "levels": ["(null)", "x"], "nulls": True},
        "boxes": [True, True, True],
        "after": "Clear all",
    }
    assert result["g"] == {
        "before": {"text": "Select all", "title": "Select all levels", "disabled": False},
        "changes": 1,
        "condition": {"column": "g", "levels": sorted(["ID2", "ID10", "abc", "a.c", "Alpha beta", ""])},
        "boxes": [True] * 6,
        "after": "Clear all",
    }


def test_select_all_with_words_ticks_only_the_listed_levels(js_page: Page) -> None:
    """With words in the search, Select all ticks only the levels listed (and (null)); with none listed it is disabled unless (null) is there."""
    page = js_page
    _level_search(page)
    _type(page, "g", "a")
    listed = _toggle(page, "window.card('g')")
    result = page.evaluate(
        """() => {
          const g = window.card("g");
          g.element.querySelector(".filter-note .filter-reset").click();
          return { conditions: window.pane.conditions(), picked: window.picked("g") };
        }"""
    )
    page.evaluate("() => window.card('g').element.querySelector('.filter-note .filter-reset').click()")
    _type(page, "g", "zzz")
    none = _toggle(page, "window.card('g')")
    _type(page, "h", "zzz")
    nulls = _toggle(page, "window.card('h')")
    page.evaluate("() => window.card('h').element.querySelector('.filter-note .filter-reset').click()")
    only_null = page.evaluate("() => window.pane.conditions()")
    assert listed == {"text": "Select all", "title": "Select all the listed levels", "disabled": False}
    assert result == {
        "conditions": [{"column": "g", "levels": ["Alpha beta", "a.c", "abc"]}],
        "picked": None,
    }
    assert none == {"text": "Select all", "title": "No levels to select", "disabled": True}
    assert nulls == {"text": "Select all", "title": "Select all the listed levels and null", "disabled": False}
    assert only_null == [{"column": "h", "nulls": True}]


def test_select_all_ticks_the_listed_candidates(js_page: Page) -> None:
    """Select all of candidates ticks the ones listed and (null) and sends at once; Clear all then unticks them."""
    page = js_page
    _candidates(page)
    result = page.evaluate(
        f"""async () => {{
          await window.answer(0, {{ levels: [["v1", 1], ["v2", 2], ["v3", 3]], truncated: false, n_levels: 300 }});
          const before = ({TOGGLE})(window.card);
          const sent = window.sent.length;
          window.card.element.querySelector(".filter-note .filter-reset").click();
          return {{
            before,
            sent: window.sent.length - sent,
            levels: [...window.card.levels],
            view: window.view(),
            after: ({TOGGLE})(window.card).text,
          }};
        }}"""
    )
    assert result["before"] == {
        "text": "Select all",
        "title": "Select all the listed candidates and null",
        "disabled": False,
    }
    assert result["sent"] == 1
    assert result["levels"] == ["v1", "v2", "v3"]
    assert result["view"]["listed"] == [{"name": f"v{i}", "checked": True} for i in (1, 2, 3)]
    assert result["view"]["nulls"] == [{"name": "(null)", "checked": True}]
    assert result["after"] == "Clear all"


def test_select_all_of_candidates_is_disabled_with_its_reason(js_page: Page) -> None:
    """Select all of candidates is disabled, with the reason as its title, while the list is cut at 100, loading or failed; with none found it is disabled only without missing values."""
    page = js_page
    _candidates(page)
    result = page.evaluate(
        f"""async () => {{
          const toggle = () => ({TOGGLE})(window.card);
          await window.answer(0);
          const truncated = toggle();
          window.search("v2");
          const loading = toggle();
          await window.answer(1, {{ detail: "boom" }}, 500);
          const failed = toggle();
          window.search("zzz");
          await window.answer(2);
          return {{ truncated, loading, failed, none: toggle() }};
        }}"""
    )
    assert result == {
        "truncated": {
            "text": "Select all",
            "title": "More than 100 candidates match, so none can be selected. Narrow the search",
            "disabled": True,
        },
        "loading": {"text": "Select all", "title": "Loading candidates", "disabled": True},
        "failed": {"text": "Select all", "title": "The candidates could not be loaded", "disabled": True},
        "none": {"text": "Select all", "title": "Select all the listed candidates and null", "disabled": False},
    }


def test_select_all_of_no_candidates_without_nulls_is_disabled(js_page: Page) -> None:
    """With no candidate found and no missing values, Select all is disabled: there is nothing to select."""
    page = js_page
    _candidates(page, nulls=0)
    result = page.evaluate(
        f"""async () => {{
          await window.answer(0);
          window.search("zzz");
          await window.answer(1);
          return ({TOGGLE})(window.card);
        }}"""
    )
    assert result == {"text": "Select all", "title": "No levels to select", "disabled": True}


# A filter pane for the stash of its cards (Issue #679): g (levels a, b, c
# and 1 missing; a ticked), h (levels x, y; none ticked), n (numeric 0 to
# 10 and 2 missing; 2 to 7), id (candidates v1, v2 listed; v1 and v9, which
# the list lacks, ticked; "q" in its Contains), t (the text box alone; "ab")
# and an expression card. `window.sent` holds each call of `onChange`,
# `window.edits` each edit of the drawing settings given to `onCards`;
# `window.card(name)` is a card (the expression's is "expr"), `window.stash(name)`
# picks "Stash" in its "…" menu, `window.stashItem(name)` whether that item is
# checked (the menu opened and closed again).
STASH = """async () => {
  const summaries = {
    g: { numeric: false, levels: [["a", 5], ["b", 3], ["c", 1]], n_levels: 3, nulls: 1 },
    h: { numeric: false, levels: [["x", 2], ["y", 4]], n_levels: 2, nulls: 0 },
    n: { numeric: true, min: 0, max: 10, nulls: 2, integer: true, temporal: null },
    id: { numeric: false, levels: null, n_levels: 5000, nulls: 0 },
    t: { numeric: false, levels: null, n_levels: 90000, nulls: 0 },
  };
  const candidates = {
    id: { levels: [["v1", 2], ["v2", 1]], n_levels: 5000, truncated: false },
    t: { levels: null, n_levels: 90000 },
  };
  window.fetch = async (url) => {
    const u = new URL(url, location.href);
    const column = u.searchParams.get("column");
    const body = u.pathname === "/api/summary" ? summaries[column] : candidates[column];
    return new Response(JSON.stringify(body));
  };
  document.body.innerHTML = `
    <div id="filters"><div class="filter-head">
    <button class="filter-up"></button><button class="filter-down"></button></div>
    <div class="filter-resize"></div><div class="filter-list"></div></div>
    <span id="drop-reason" hidden></span>`;
  const { FilterPane, filterSettings } = await import("/static/js/filters.js");
  window.filterSettings = filterSettings;
  window.sent = [];
  window.edits = [];
  const pane = new FilterPane(
    document.getElementById("filters"),
    (conditions) => window.sent.push(conditions),
    (edit) => window.edits.push(edit),
  );
  for (const [name, numeric] of [["g", false], ["h", false], ["n", true], ["id", false], ["t", false]]) pane.add({ name, numeric });
  const ready = () => pane.cards.every((c) => c.summary && (c.summary.levels !== null || c.candidates !== null));
  while (!ready()) await new Promise((r) => setTimeout(r, 10));
  pane.takeExpression({ card: null, expr: "pl.col('n') > 1", columns: ["n"] });
  window.pane = pane;
  window.card = (name) => pane.cards.find((c) => (name === "expr" ? c.expr !== undefined : c.name === name));
  const [g, , n, id, t] = pane.cards;
  g.levels = new Set(["a"]);
  n.range = [2, 7];
  id.levels = new Set(["v1", "v9"]);
  id.contains = "q";
  t.contains = "ab";
  pane.render();
  pane.commit();
  window.sent = [];
  window.edits = [];
  window.menu = (name) => window.card(name).element.querySelector(".filter-card-menu");
  window.stash = (name) => {
    window.menu(name).click();
    document.querySelector('.filter-card-actions [data-item="stash"]').click();
  };
  window.stashItem = (name) => {
    window.menu(name).click();
    const checked = document.querySelector('.filter-card-actions [data-item="stash"]').classList.contains("checked");
    window.menu(name).click();
    return checked;
  };
  window.shown = (name) => ({
    stashed: window.card(name).stashed,
    marked: window.card(name).element.classList.contains("stashed"),
    item: window.stashItem(name),
  });
}"""

# The conditions of the cards of `STASH` before any change, each by its column.
STASH_CONDITIONS = {
    "g": {"column": "g", "levels": ["a"]},
    "id": {"column": "id", "levels": ["v1", "v9"]},
    "n": {"column": "n", "range": [2, 7], "nulls": True},
    "t": {"column": "t", "contains": "ab"},
    "expr": {"expr": "pl.col('n') > 1"},
}


def _conditions(*left_out: str, **changed: dict | None) -> list:
    """Return the conditions of `STASH` without the cards `left_out` and with those `changed` (None: none), in the order they are sent."""
    out = {**STASH_CONDITIONS, **changed}
    for name in left_out:
        out.pop(name)
    keyed = [(f"1{c['expr']}" if "expr" in c else f"0{c['column']}", c) for c in out.values() if c is not None]
    return [c for _, c in sorted(keyed, key=lambda pair: pair[0])]


def test_a_stashed_card_leaves_its_condition_out_until_stashed_again(js_page: Page) -> None:
    """Stash sends the conditions once without the card's, which keeps its ticks, gets the class stashed, a title that says so and the item checked; Stash again sends the same conditions as before."""
    page = js_page
    page.evaluate(STASH)
    result = page.evaluate(
        """() => {
          const ticks = () => [...window.card("g").element.querySelectorAll(".filter-level input:checked")].length;
          const title = () => window.card("g").element.querySelector(".filter-card-name").title;
          const before = { shown: window.shown("g"), title: title() };
          window.stash("g");
          const stashed = { sent: structuredClone(window.sent), shown: window.shown("g"), ticks: ticks(), title: title(),
            levels: [...window.card("g").levels], menu: document.querySelector(".filter-card-actions") };
          window.stash("g");
          return { before, stashed, back: { sent: window.sent, shown: window.shown("g"), ticks: ticks(), title: title() } };
        }"""
    )
    assert result["before"] == {"shown": {"stashed": False, "marked": False, "item": False}, "title": "g"}
    assert result["stashed"] == {
        "sent": [_conditions("g")],
        "shown": {"stashed": True, "marked": True, "item": True},
        "ticks": 1,
        "title": "g (stashed: its condition is left out. … > Stash to bring it back)",
        "levels": ["a"],
        "menu": None,
    }
    assert result["back"] == {
        "sent": [_conditions("g"), _conditions()],
        "shown": {"stashed": False, "marked": False, "item": False},
        "ticks": 1,
        "title": "g",
    }


def test_a_card_without_a_condition_is_stashed_without_sending(js_page: Page) -> None:
    """A card that sets no condition can be stashed: it looks stashed, but nothing is sent either way."""
    page = js_page
    page.evaluate(STASH)
    result = page.evaluate(
        """() => {
          window.stash("h");
          const stashed = { sent: window.sent.length, shown: window.shown("h") };
          window.stash("h");
          return { stashed, back: { sent: window.sent.length, shown: window.shown("h") } };
        }"""
    )
    assert result == {
        "stashed": {"sent": 0, "shown": {"stashed": True, "marked": True, "item": True}},
        "back": {"sent": 0, "shown": {"stashed": False, "marked": False, "item": False}},
    }


def test_an_expression_card_is_stashed_and_its_title_says_so(js_page: Page) -> None:
    """The stash of a card of an expression leaves its expression out; the title of its expression says it is stashed."""
    page = js_page
    page.evaluate(STASH)
    result = page.evaluate(
        """() => {
          window.stash("expr");
          return { sent: window.sent, shown: window.shown("expr"),
            title: window.card("expr").element.querySelector(".filter-card-name").title };
        }"""
    )
    assert result == {
        "sent": [_conditions("expr")],
        "shown": {"stashed": True, "marked": True, "item": True},
        "title": "pl.col('n') > 1 (stashed: its condition is left out. … > Stash to bring it back)",
    }


# Changes of a card's condition of `STASH`: the card, what the page does,
# whether the conditions are sent after the ticks settle, and the card's
# condition after it (None: none).
UNSTASHING = {
    "level": ("g", "[...el.querySelectorAll('.filter-level')].find((l) => l.textContent.startsWith('c')).querySelector('input').click()", True, {"column": "g", "levels": ["a", "c"]}),
    "null": ("g", "el.querySelector('.filter-null input').click()", True, {"column": "g", "levels": ["a"], "nulls": True}),
    "clear-all": ("g", "el.querySelector('.filter-note .filter-reset').click()", False, None),
    "select-all": ("h", "el.querySelector('.filter-note .filter-reset').click()", False, {"column": "h", "levels": ["x", "y"]}),
    "selected": ("id", "el.querySelector('.filter-picked input').click()", True, {"column": "id", "levels": ["v1"]}),
    "range-box": ("n", "const i = el.querySelector('.filter-range input'); i.value = '3'; i.dispatchEvent(new Event('change'))", False, {"column": "n", "range": [3, 7], "nulls": True}),
    "full-range": ("n", "el.querySelector('.filter-range .filter-reset').click()", False, None),
    "contains": ("t", "const i = el.querySelector('.filter-contains input'); i.value = 'yz'; i.dispatchEvent(new Event('change'))", False, {"column": "t", "contains": "yz"}),
    "mode": ("id", "el.querySelector('.filter-mode [data-mode=\"contains\"]').click()", False, {"column": "id", "contains": "q"}),
    "expression": ("expr", "window.pane.takeExpression({ card: window.card('expr'), expr: \"pl.col('n') < 9\", columns: ['n'] })", False, {"expr": "pl.col('n') < 9"}),
    "right-click": ("g", "[...el.querySelectorAll('.filter-level')].find((l) => l.textContent.startsWith('b')).dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }))", False, {"column": "g", "levels": ["b"]}),
    "right-click-candidate": ("id", "el.querySelector('.filter-levels .filter-level').dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true }))", False, {"column": "id", "levels": ["v1"]}),
}


@pytest.mark.parametrize("change", list(UNSTASHING))
def test_a_change_of_the_condition_takes_the_stash_off(js_page: Page, change: str) -> None:
    """A tick, (null), Clear all, Select all, an untick under Selected, a right-click on a level, a bound typed, Full range, the text, the mode or the expression of a stashed card takes its stash off: the conditions sent last have its condition after the change."""
    page = js_page
    page.evaluate(STASH)
    name, action, settles, condition = UNSTASHING[change]
    result = page.evaluate(
        f"""async (name) => {{
          window.stash(name);
          const el = window.card(name).element;
          {action};
          const marked = window.card(name).element.classList.contains("stashed");
          if ({"true" if settles else "false"}) await new Promise((r) => setTimeout(r, 500));
          return {{ stashed: window.card(name).stashed, marked, last: window.sent.at(-1), now: window.pane.conditions() }};
        }}""",
        name,
    )
    expected = _conditions(**{name: condition})
    assert result == {"stashed": False, "marked": False, "last": expected, "now": expected}


def test_snapshot_restore_and_settings_keep_the_stash(js_page: Page) -> None:
    """The stash goes into the state sent and the drawing settings: restore and applySettings put it back, its condition left out, nothing sent; a stashed card of the settings sets no condition (`hasCondition`)."""
    page = js_page
    page.evaluate(STASH)
    result = page.evaluate(
        """() => {
          window.stash("g");
          window.stash("expr");
          const snapshot = window.pane.snapshot();
          const settings = JSON.parse(JSON.stringify(window.filterSettings(snapshot)));
          window.stash("g");
          window.stash("expr");
          const sent = window.sent.length;
          window.pane.restore(snapshot);
          const restored = { g: window.shown("g"), expr: window.shown("expr"), conditions: window.pane.conditions() };
          window.stash("g");
          window.stash("expr");
          const again = window.sent.length;
          window.pane.applySettings(settings);
          const applied = { g: window.shown("g"), expr: window.shown("expr"), conditions: window.pane.conditions() };
          return {
            stashed: settings.map((e) => [e.name ?? "expr", e.stashed]),
            restored, applied, sends: [sent, again, window.sent.length],
            hasCondition: settings.map((e) => window.pane.hasCondition(e)),
          };
        }"""
    )
    shown = {"stashed": True, "marked": True, "item": True}
    left_out = _conditions("g", "expr")
    assert result["stashed"] == [["g", True], ["h", False], ["n", False], ["id", False], ["t", False], ["expr", True]]
    assert result["restored"] == {"g": shown, "expr": shown, "conditions": left_out}
    assert result["applied"] == {"g": shown, "expr": shown, "conditions": left_out}
    assert result["sends"] == [4, 6, 6]
    assert result["hasCondition"] == [False, False, True, True, True, False]


def test_a_stash_that_sends_nothing_is_committed_into_the_settings(js_page: Page) -> None:
    """The stash of a card without a condition, and Clear all on a stashed card, send nothing: the state sent takes them and the drawing settings get them at once (`onCards`), so settings saved and applied again give the card as it is."""
    page = js_page
    page.evaluate(STASH)
    result = page.evaluate(
        """() => {
          const drawn = window.filterSettings(window.pane.sent);
          const entry = (entries, name) => entries.find((e) => e.name === name);
          window.stash("h");
          const stashed = window.edits.map((edit) => edit(structuredClone(drawn)));
          const sentH = window.filterSettings(window.pane.sent).find((e) => e.name === "h").stashed;
          window.stash("g");
          window.edits = [];
          const before = window.filterSettings(window.pane.sent);
          window.card("g").element.querySelector(".filter-note .filter-reset").click();
          const cleared = window.edits.map((edit) => edit(structuredClone(before)));
          const saved = JSON.parse(JSON.stringify(cleared[0]));
          window.stash("h");
          window.pane.applySettings(saved);
          return {
            sends: window.sent.length,
            stashed: stashed.map((e) => [entry(e, "h").stashed, entry(e, "g").stashed]),
            sentH,
            cleared: cleared.map((e) => [entry(e, "g").stashed, entry(e, "g").levels, entry(e, "h").stashed]),
            applied: { g: window.shown("g"), h: window.shown("h"), ticks: [...window.card("g").levels] },
          };
        }"""
    )
    assert result == {
        "sends": 1,
        "stashed": [[True, False]],
        "sentH": True,
        "cleared": [[False, [], True]],
        "applied": {
            "g": {"stashed": False, "marked": False, "item": False},
            "h": {"stashed": True, "marked": True, "item": True},
            "ticks": [],
        },
    }


def test_a_stash_that_sends_nothing_reaches_a_result_waited_for(js_page: Page) -> None:
    """A request waiting for its result keeps the state sent (`RestorePoint.propose(pane.sent)`): a stash that sends nothing, made meanwhile, is in it, so the settings its result commits and the state it goes back to hold the stash."""
    page = js_page
    page.evaluate(STASH)
    result = page.evaluate(
        """async () => {
          const { RestorePoint } = await import("/static/js/filters.js");
          const point = new RestorePoint();
          const waiting = point.propose(window.pane.sent);
          window.stash("h");
          point.confirm(waiting);
          const saved = JSON.parse(JSON.stringify(window.filterSettings(waiting.state)));
          const back = point.point().find((s) => s.card.name === "h").stashed;
          window.stash("h");
          window.pane.applySettings(saved);
          return {
            committed: saved.find((e) => e.name === "h").stashed,
            back,
            applied: window.shown("h"),
            sends: window.sent.length,
          };
        }"""
    )
    shown = {"stashed": True, "marked": True, "item": True}
    assert result == {"committed": True, "back": True, "applied": shown, "sends": 0}


# Right-clicks the row of the level `level` ("(null)": the (null) row) of the
# card `name` of `STASH` (Issue #752), then returns whether the browser's
# menu was kept off, the levels whose rows are ticked (under "Selected" too),
# the levels under "Selected" (null when it is hidden), the card's condition
# (null: none), the conditions sent since the last call (`window.sent`, sent
# at once, without waiting for the ticks to settle) and the text of the
# card's button.
RIGHT_CLICK = """([name, level]) => {
  const el = window.card(name).element;
  const named = (l) => l.querySelector(".filter-level-name").textContent;
  const row = [...el.querySelectorAll(".filter-level")].find((l) => named(l) === level);
  const prevented = !row.dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
  const part = el.querySelector(".filter-picked");
  const out = {
    prevented,
    ticked: [...el.querySelectorAll(".filter-level")].filter((l) => l.querySelector("input").checked).map(named),
    picked: part.hidden ? null : [...part.querySelectorAll(".filter-level")].map(named),
    condition: window.pane.conditions().find((c) => c.column === name) ?? null,
    sent: window.sent.map((conditions) => conditions.find((c) => c.column === name) ?? null),
    button: el.querySelector(".filter-note .filter-reset").textContent,
  };
  window.sent = [];
  return out;
}"""


def _right_click(page: Page, name: str, level: str) -> dict:
    """Right-click the row of `level` of the card `name` of `STASH`, as `RIGHT_CLICK` says."""
    return page.evaluate(RIGHT_CLICK, [name, level])


def _click_level(page: Page, name: str, level: str) -> None:
    """Click the box of the level `level` of the card `name` of `STASH`, then send the conditions and forget them."""
    page.evaluate(
        """([name, level]) => {
          [...window.card(name).element.querySelectorAll(".filter-level")]
            .find((l) => l.querySelector(".filter-level-name").textContent === level)
            .querySelector("input")
            .click();
          window.pane.commit();
          window.sent = [];
        }""",
        [name, level],
    )


def test_a_right_click_ticks_the_level_alone_and_again_unticks_all(js_page: Page) -> None:
    """A right-click on a level of a card of levels ticks it alone and sends at once; on the level ticked alone it unticks all, as Clear all; the browser's menu stays off."""
    page = js_page
    page.evaluate(STASH)
    page.evaluate("() => window.card('g').element.querySelector('.filter-note .filter-reset').click()")
    page.evaluate("() => { window.sent = []; }")
    alone = _right_click(page, "g", "b")
    again = _right_click(page, "g", "b")
    b = {"column": "g", "levels": ["b"]}
    assert alone == {"prevented": True, "ticked": ["b"], "picked": None, "condition": b, "sent": [b], "button": "Clear all"}
    assert again == {"prevented": True, "ticked": [], "picked": None, "condition": None, "sent": [None], "button": "Select all"}


def test_a_right_click_unticks_the_other_levels(js_page: Page) -> None:
    """From a and c ticked, a right-click on b ticks b alone; from b alone, one on a ticks a alone."""
    page = js_page
    page.evaluate(STASH)
    _click_level(page, "g", "c")
    from_two = _right_click(page, "g", "b")
    to_other = _right_click(page, "g", "a")
    assert [from_two["ticked"], from_two["condition"]] == [["b"], {"column": "g", "levels": ["b"]}]
    assert [to_other["ticked"], to_other["condition"]] == [["a"], {"column": "g", "levels": ["a"]}]


def test_a_right_click_unticks_the_levels_under_selected(js_page: Page) -> None:
    """With a and c ticked under Selected as the search lists b alone, a right-click on b ticks it alone and hides Selected; the words stay."""
    page = js_page
    page.evaluate(STASH)
    _click_level(page, "g", "c")
    page.evaluate(
        """() => {
          const input = window.card("g").element.querySelector(".filter-search input");
          input.value = "b";
          input.dispatchEvent(new Event("input"));
        }"""
    )
    picked = page.evaluate("() => [...window.card('g').element.querySelectorAll('.filter-picked .filter-level-name')].map((e) => e.textContent)")
    result = _right_click(page, "g", "b")
    words = page.evaluate("() => [window.card('g').levelQuery, window.card('g').element.querySelector('.filter-search input').value]")
    assert picked == ["a", "c"]
    assert [result["ticked"], result["picked"], result["condition"]] == [["b"], None, {"column": "g", "levels": ["b"]}]
    assert words == ["b", "b"]


def test_a_right_click_on_the_null_row_ticks_it_alone(js_page: Page) -> None:
    """A right-click on (null) unticks the levels and ticks (null) alone; again it unticks all; one on a level then unticks (null)."""
    page = js_page
    page.evaluate(STASH)
    alone = _right_click(page, "g", "(null)")
    again = _right_click(page, "g", "(null)")
    _right_click(page, "g", "(null)")
    level = _right_click(page, "g", "a")
    nulls = {"column": "g", "nulls": True}
    assert alone == {"prevented": True, "ticked": ["(null)"], "picked": None, "condition": nulls, "sent": [nulls], "button": "Clear all"}
    assert [again["ticked"], again["condition"], again["sent"]] == [[], None, [None]]
    assert [level["ticked"], level["condition"]] == [["a"], {"column": "g", "levels": ["a"]}]


def test_a_right_click_on_a_candidate_unticks_those_apart(js_page: Page) -> None:
    """On Select levels, a right-click on a candidate unticks the ticked levels the candidates lack and ticks it alone; again it unticks all."""
    page = js_page
    page.evaluate(STASH)
    before = page.evaluate("() => [...window.card('id').element.querySelectorAll('.filter-picked .filter-level-name')].map((e) => e.textContent)")
    alone = _right_click(page, "id", "v2")
    again = _right_click(page, "id", "v2")
    v2 = {"column": "id", "levels": ["v2"]}
    assert before == ["v9"]
    assert alone == {"prevented": True, "ticked": ["v2"], "picked": None, "condition": v2, "sent": [v2], "button": "Clear all"}
    assert again == {"prevented": True, "ticked": [], "picked": None, "condition": None, "sent": [None], "button": "Select all"}
