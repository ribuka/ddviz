"""JS: the Builder commits and rolls back a whole drop."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js


BUILDER = """async () => {
  const { Builder } = await import("/static/js/builder.js");
  const root = document.createElement("div");
  for (const role of ["x", "y", "color", "symbol", "row", "col", "wrap"]) {
    const zone = document.createElement("div");
    zone.className = "zone";
    zone.dataset.role = role;
    root.append(zone);
  }
  let related = { key: "empty" };
  const changes = [];
  const builder = new Builder(root, document.createElement("div"), (e) => changes.push(e), {
    save: () => ({ ...related }),
    load: (state) => { related = { ...state }; },
  });
  const graph = () => JSON.stringify([builder.encoding.x, builder.encoding.y, builder.encoding.col, builder.encoding.wrap]);
  const chips = () => [...root.querySelectorAll(".chip-name")].map((c) => c.textContent);
  const out = {};
  builder.place("x", { name: "a", numeric: true, temporal: null }, { index: 0, insert: false });
  builder.place("y", { name: "b", numeric: true, temporal: "duration" }, { index: 0, insert: false });
  builder.place("col", { name: "f", numeric: false }, { index: 0, insert: false });
  related.key = "drawn";
  builder.commit();
  out.clean = builder.uncommitted();
  const drawn = graph();
  // One drop: a swap of x and y, then Wrap, which removes Facet column.
  builder.place("y", { name: "a", numeric: true, from: "x", index: 0 }, { index: 0, insert: false });
  builder.place("wrap", { name: "w", numeric: false }, { index: 0, insert: false });
  related.key = "candidate";
  out.candidate = [builder.uncommitted(), graph()];
  const calls = changes.length;
  builder.rollback();
  out.rolledBack = [builder.uncommitted(), graph() === drawn, related.key, changes.length - calls, chips()];
  out.kinds = [builder.numeric.get("w") ?? null, builder.temporal.get("b")];
  // A snapshot taken before the rollback is not the committed state.
  const older = builder.snapshot();
  builder.place("color", { name: "c", numeric: false }, { index: 0, insert: false });
  builder.commit(older);
  out.olderCommit = builder.uncommitted();
  return out;
}"""


def test_the_builder_commits_and_rolls_back_a_whole_drop(js_page: Page) -> None:
    """A rollback restores the graph, the kinds of its chips and the related state as committed, without calling onChange."""
    result = js_page.evaluate(BUILDER)
    assert result["clean"] is False
    assert result["candidate"] == [True, '[["b"],["a"],null,"w"]']
    assert result["rolledBack"] == [False, True, "drawn", 0, ["a", "b (s)", "f"]]
    assert result["kinds"] == [None, "duration"]
    assert result["olderCommit"] is True


STASH = """async () => {
  const { Builder } = await import("/static/js/builder.js");
  const root = document.createElement("div");
  for (const role of ["x", "y", "color", "symbol", "row", "col", "wrap"]) {
    const zone = document.createElement("div");
    zone.className = "zone";
    zone.dataset.role = role;
    root.append(zone);
  }
  const changes = [];
  const builder = new Builder(root, document.createElement("div"), (e) => changes.push(e));
  const chip = (role) => root.querySelector(`.zone[data-role="${role}"] .chip`);
  const put = (role, name, from = undefined, index = 0) =>
    builder.place(role, { name, numeric: false, from, index }, { index: 0, insert: false });
  const out = {};
  put("x", "a");
  put("y", "b");
  // An empty zone and X are not stashed, nor told to onChange.
  let calls = changes.length;
  builder.toggleStash("color");
  builder.toggleStash("x");
  out.ignored = [changes.length - calls, builder.isStashed("color"), builder.isStashed("x")];
  // A stashed role is null in the graph drawn; its chip stays, faded.
  put("color", "c");
  builder.commit();
  builder.toggleStash("color");
  out.stashed = [
    changes.at(-1).color,
    builder.encoding.color,
    builder.isStashed("color"),
    chip("color").classList.contains("stashed"),
    chip("color").title,
  ];
  // A rollback brings the committed state back, unstashed.
  builder.rollback();
  out.rolledBack = [builder.isStashed("color"), chip("color").classList.contains("stashed")];
  builder.toggleStash("color");
  builder.commit();
  builder.toggleStash("color");
  builder.rollback();
  out.rolledBackStashed = [builder.isStashed("color"), chip("color").classList.contains("stashed")];
  // Toggled again, the role is drawn.
  builder.toggleStash("color");
  out.unstashed = [changes.at(-1).color, builder.isStashed("color")];
  // Another column placed takes the stash off.
  builder.toggleStash("color");
  put("color", "d");
  out.replaced = [changes.at(-1).color, builder.isStashed("color")];
  // A swap with another zone takes it off on both; a stashed chip moved is drawn where it goes.
  put("symbol", "s");
  builder.toggleStash("color");
  builder.toggleStash("symbol");
  put("symbol", "d", "color");
  out.swapped = [changes.at(-1).color, changes.at(-1).symbol, builder.isStashed("color"), builder.isStashed("symbol")];
  builder.toggleStash("symbol");
  put("row", "s", "symbol");
  out.moved = [changes.at(-1).row, changes.at(-1).symbol, builder.isStashed("row"), builder.isStashed("symbol")];
  // Wrap removes the stashed Facet row and takes its stash off.
  builder.toggleStash("row");
  put("wrap", "w");
  out.wrapped = [changes.at(-1).row, changes.at(-1).wrap, builder.isStashed("row")];
  // A stashed Wrap is removed by a facet; a removed chip leaves no stash.
  builder.toggleStash("wrap");
  out.wrapStashed = changes.at(-1).wrap;
  put("col", "g");
  out.faceted = [changes.at(-1).wrap, changes.at(-1).col, builder.isStashed("wrap")];
  builder.toggleStash("col");
  builder.remove("col", 0);
  out.removed = [changes.at(-1).col, builder.isStashed("col")];
  return out;
}"""


def test_a_stash_draws_the_zone_empty_until_its_column_changes(js_page: Page) -> None:
    """A stash draws the role as null and fades its chip; a rollback restores it; another column, a swap, a move, Wrap or a removal takes it off."""
    result = js_page.evaluate(STASH)
    assert result["ignored"] == [0, False, False]
    assert result["stashed"] == [
        None,
        "c",
        True,
        True,
        "c (stashed: left out of the plot. Right-click > Stash to bring it back)",
    ]
    assert result["rolledBack"] == [False, False]
    assert result["rolledBackStashed"] == [True, True]
    assert result["unstashed"] == ["c", False]
    assert result["replaced"] == ["d", False]
    assert result["swapped"] == ["s", "d", False, False]
    assert result["moved"] == ["s", None, False, False]
    assert result["wrapped"] == [None, "w", False]
    assert result["wrapStashed"] is None
    assert result["faceted"] == [None, "g", False]
    assert result["removed"] == [None, False]


REASON = """async () => {
  const { Builder, beginDrag, endDrag } = await import("/static/js/builder.js");
  const holder = document.createElement("div");
  holder.innerHTML = '<span id="drop-reason" hidden></span><div id="drop-line" hidden></div>';
  const root = document.createElement("div");
  for (const role of ["x", "y", "color", "symbol", "row", "col", "wrap"]) {
    const zone = document.createElement("div");
    zone.className = "zone";
    zone.dataset.role = role;
    zone.style.cssText = "display: block; width: 200px; height: 20px";
    root.append(zone);
  }
  holder.append(root);
  document.body.append(holder);
  const builder = new Builder(root, document.createElement("div"), () => {});
  const zone = (role) => root.querySelector(`.zone[data-role="${role}"]`);
  const reason = document.getElementById("drop-reason");
  const shown = () => (reason.hidden ? null : reason.textContent);
  const fire = (target, type, share = 0.5) => {
    const box = target.getBoundingClientRect();
    target.dispatchEvent(new DragEvent(type, {
      dataTransfer: new DataTransfer(),
      bubbles: true,
      cancelable: true,
      clientX: box.left + box.width * share,
      clientY: box.top + box.height / 2,
    }));
  };
  const over = (role, column, share = 0.5) => {
    beginDrag(column);
    fire(zone(role), "dragover", share);
    return shown();
  };
  const listed = { name: "w", numeric: false, temporal: null };
  const put = (role, name, insert = false, index = 0) =>
    builder.place(role, { name, numeric: false, temporal: null }, { index, insert });
  const out = {};
  // X has a second axis: Wrap refuses a column until the pointer leaves it.
  put("x", "a");
  put("x", "b", true, 1);
  out.wrap = over("wrap", listed);
  fire(zone("wrap"), "dragleave");
  out.leftWrap = shown();
  over("wrap", listed);
  out.color = over("color", listed);
  over("wrap", listed);
  document.dispatchEvent(new DragEvent("dragend"));
  out.ended = shown();
  over("wrap", listed);
  fire(zone("wrap"), "drop");
  out.dropped = [shown(), builder.encoding.wrap];
  // Wrap has a column: X refuses a second axis at its end, and takes a
  // replacement in its middle.
  builder.remove("x", 1);
  put("wrap", "f");
  out.insert = over("x", listed, 0.9);
  out.replace = over("x", listed, 0.5);
  // A chip dragged back on its own place is refused without a reason.
  put("color", "c");
  out.samePlace = [
    over("color", { name: "c", numeric: false, temporal: null, from: "color", index: 0 }),
    zone("color").classList.contains("over"),
  ];
  endDrag();
  holder.remove();
  return out;
}"""


def test_the_status_bar_says_why_a_zone_refuses_the_column(js_page: Page) -> None:
    """Over a zone that Wrap and the n-th axes keep from taking the column, the status bar says why until the pointer leaves it, the column is dropped or the drag ends; a zone that takes the column and a drop back on a chip's own place show nothing."""
    result = js_page.evaluate(REASON)
    assert result == {
        "wrap": "Wrap is not allowed with a second axis",
        "leftWrap": None,
        "color": None,
        "ended": None,
        "dropped": [None, None],
        "insert": "A second axis is not allowed with a column on Wrap",
        "replace": None,
        "samePlace": [None, False],
    }


LABELS = """async () => {
  const { Builder, beginDrag, endDrag } = await import("/static/js/builder.js");
  const root = document.createElement("div");
  for (const role of ["x", "y", "color", "symbol", "row", "col", "wrap"]) {
    const zone = document.createElement("div");
    zone.className = "zone";
    zone.dataset.role = role;
    if (role === "wrap") zone.title = "Wrap：説明";
    root.append(zone);
  }
  const builder = new Builder(root, document.createElement("div"), () => {});
  const zone = (role) => root.querySelector(`.zone[data-role="${role}"]`);
  const names = (role) => ({
    title: zone(role).getAttribute("title"),
    label: zone(role).getAttribute("aria-label"),
    icon: zone(role).querySelectorAll(":scope > .zone-icon svg").length,
    text: zone(role).querySelector(":scope > .zone-label")?.textContent ?? null,
  });
  const out = {};
  for (const role of ["x", "color", "symbol", "col", "row", "wrap"]) out[role] = names(role);
  out.wrapShape = [zone("wrap").querySelectorAll(".wrap-outline path").length, zone("wrap").querySelectorAll(".wrap-leg").length];
  builder.place("color", { name: "c", numeric: false }, { index: 0, insert: false });
  out.colorFilled = [...zone("color").children].map((e) => e.className);
  builder.place("wrap", { name: "w", numeric: false }, { index: 0, insert: false });
  out.wrapFilled = [zone("wrap").querySelectorAll(".wrap-leg").length, zone("wrap").querySelectorAll(".zone-icon").length];
  builder.emptyYName = () => "Count";
  builder.render();
  out.y = [zone("y").querySelector(".zone-label").textContent, zone("y").querySelector(".zone-label").classList.contains("axis-name")];
  beginDrag({ name: "a", numeric: true });
  out.dragging = document.documentElement.classList.contains("column-drag");
  endDrag();
  out.ended = document.documentElement.classList.contains("column-drag");
  return out;
}"""


def test_the_zones_other_than_x_and_y_are_named_by_an_icon(js_page: Page) -> None:
    """Color, Symbol and the facets show an icon, their name in their title and label; Wrap keeps its title and has its ¬; X shows its name, an empty Y the counts' axis; a drag marks the page."""
    result = js_page.evaluate(LABELS)
    assert result["x"] == {"title": None, "label": None, "icon": 0, "text": "X"}
    for role, name in [("color", "Color"), ("symbol", "Symbol"), ("col", "Facet column"), ("row", "Facet row")]:
        assert result[role] == {"title": name, "label": name, "icon": 1, "text": None}
    assert result["wrap"] == {"title": "Wrap：説明", "label": "Wrap", "icon": 1, "text": None}
    assert result["wrapShape"] == [1, 1]
    assert result["colorFilled"] == ["zone-icon", "chip"]
    assert result["wrapFilled"] == [1, 1]
    assert result["y"] == ["Count", True]
    assert result["dragging"] is True
    assert result["ended"] is False


# A builder whose zones keep a history; `settings` is what the page keeps
# for each column (`columnSettings`), `put` drops a listed column.
HISTORY_BUILDER = """
  const { Builder, beginDrag } = await import("/static/js/builder.js");
  const root = document.createElement("div");
  for (const role of ["x", "y", "color", "symbol", "row", "col", "wrap"]) {
    const zone = document.createElement("div");
    zone.className = "zone";
    zone.dataset.role = role;
    root.append(zone);
  }
  const columnList = document.createElement("div");
  const changes = [];
  let builder = null;
  const restored = [];
  builder = new Builder(root, columnList, (e) => {
    changes.push(e);
    restored.push(Object.fromEntries(["x", "color", "symbol", "wrap"].map((r) => [r, builder.restoredSettings(r)])));
  });
  builder.columnSettings = (role, name) => ({ role, name });
  const put = (role, name, index = 0, insert = false) =>
    builder.place(role, { name, numeric: false, temporal: null }, { index, insert });
  const offered = (role) => builder.historyNames(role);
  const zone = (role) => root.querySelector(`.zone[data-role="${role}"]`);
"""


def _history(page: Page, body: str) -> object:
    """Return what `body` returns, run after `HISTORY_BUILDER`."""
    return page.evaluate(f"async () => {{ {HISTORY_BUILDER} {body} }}")


def test_a_column_replaced_by_a_drop_goes_into_the_zones_history(js_page: Page) -> None:
    """A drop replacing a chip puts the replaced column first in that zone's history, with its settings; an insert puts nothing."""
    result = _history(
        js_page,
        """put("color", "a");
        const first = offered("color");
        put("color", "b");
        put("color", "c");
        put("x", "p");
        put("x", "q", 1, true);
        return [first, offered("color"), builder.history.settings("color", "b"), offered("x")];""",
    )
    assert result == [[], ["b", "a"], {"role": "color", "name": "b"}, []]


def test_a_chip_removed_or_dropped_out_goes_into_the_history(js_page: Page) -> None:
    """The ×, a chip dropped on the column list and the column list's menu all put the column that left in the history."""
    result = _history(
        js_page,
        """put("y", "a");
        put("y", "b", 1, true);
        zone("y").querySelectorAll(".chip-remove")[1].click();
        const removed = offered("y");
        // The end of a drag hides the status bar's reason and the drop line.
        const holder = document.createElement("div");
        holder.innerHTML = '<span id="drop-reason" hidden></span><div id="drop-line" hidden></div>';
        document.body.append(holder);
        builder.line = document.getElementById("drop-line");
        beginDrag({ name: "a", numeric: false, temporal: null, from: "y", index: 0 });
        columnList.dispatchEvent(new DragEvent("drop", { bubbles: true, cancelable: true }));
        holder.remove();
        const dropped = [builder.encoding.y, offered("y")];
        put("symbol", "s");
        builder.menuPlace("symbol", "set", { name: "t", numeric: false, temporal: null }, 0);
        return [removed, dropped, offered("symbol")];""",
    )
    assert result == [["b"], [[], ["a", "b"]], ["s"]]


def test_a_chip_moved_or_swapped_leaves_its_column_in_the_history_it_left(js_page: Page) -> None:
    """A chip moved to another zone, or swapped with its chip, goes into the history of the zone it left; a move within X puts nothing."""
    result = _history(
        js_page,
        """put("color", "a");
        put("symbol", "s");
        builder.place("symbol", { name: "a", numeric: false, from: "color", index: 0 }, { index: 0, insert: false });
        const swapped = [builder.encoding.color, builder.encoding.symbol, offered("color"), offered("symbol")];
        builder.place("row", { name: "a", numeric: false, from: "symbol", index: 0 }, { index: 0, insert: false });
        const moved = [builder.encoding.symbol, offered("symbol")];
        put("x", "p");
        put("x", "q", 1, true);
        builder.place("x", { name: "q", numeric: false, from: "x", index: 1 }, { index: 0, insert: true });
        return [swapped, moved, builder.encoding.x, offered("x")];""",
    )
    assert result == [
        ["s", "a", ["a"], ["s"]],
        [None, ["a", "s"]],
        ["q", "p"],
        [],
    ]


def test_wrap_and_the_facets_put_the_columns_they_replace_in_the_history(js_page: Page) -> None:
    """A column on Wrap puts the facets' columns in their histories, and a facet the Wrap column in Wrap's."""
    result = _history(
        js_page,
        """put("row", "r");
        put("col", "c");
        put("wrap", "w");
        const wrapped = [offered("row"), offered("col")];
        put("col", "d");
        return [wrapped, offered("wrap")];""",
    )
    assert result == [[["r"], ["c"]], ["w"]]


def test_a_stash_a_load_and_a_rollback_put_nothing_in_the_history(js_page: Page) -> None:
    """Stash keeps the chip; undo, a favorite or a file (`load`) and a failed plot (`rollback`) are no edit of the zones by hand."""
    result = _history(
        js_page,
        """put("color", "a");
        builder.toggleStash("color");
        builder.toggleStash("color");
        const stashed = offered("color");
        const settings = Builder.settings(builder.snapshot());
        builder.load({ ...settings, encoding: { ...settings.encoding, color: "b" } });
        const loaded = offered("color");
        builder.commit();
        put("symbol", "s");
        builder.rollback();
        return [stashed, loaded, builder.encoding.symbol, offered("symbol"), offered("color")];""",
    )
    assert result == [[], [], None, [], []]


def test_a_rollback_gives_back_the_history_as_committed(js_page: Page) -> None:
    """A failed replacement on a full history drops none of its columns: the rollback brings back the five, in their order, with their settings."""
    result = _history(
        js_page,
        """for (const name of ["b", "c", "d", "e", "f", "a"]) put("color", name);
        builder.commit();
        const committed = offered("color");
        put("color", "z");
        const candidate = offered("color");
        builder.rollback();
        return [committed, candidate, builder.encoding.color, offered("color"), builder.history.settings("color", "b")];""",
    )
    assert result == [
        ["f", "e", "d", "c", "b"],
        ["a", "f", "e", "d", "c"],
        "a",
        ["f", "e", "d", "c", "b"],
        {"role": "color", "name": "b"},
    ]


def test_a_column_put_back_replaces_the_chip_with_its_settings(js_page: Page) -> None:
    """Picking a column of the history replaces the chip, gives the page the kept settings during that edit alone, and puts the replaced column in the history."""
    result = _history(
        js_page,
        """put("color", "a");
        put("color", "b");
        builder.restore("color", 0, "a");
        const back = [builder.encoding.color, offered("color"), restored.at(-1).color, restored.at(-1).symbol];
        put("color", "c");
        return [back, restored.at(-1).color, changes.length];""",
    )
    assert result == [["a", ["b"], {"role": "color", "name": "a"}, None], None, 4]


def test_a_column_put_back_on_x_replaces_that_axis_alone(js_page: Page) -> None:
    """On X, the column picked replaces the axis of the chip whose ▾ was pressed; the others stay."""
    result = _history(
        js_page,
        """put("x", "p");
        put("x", "q", 1, true);
        put("x", "r", 1);
        zone("x").querySelectorAll(".chip-history")[1].click();
        const items = [...document.querySelectorAll(".zone-history-menu .scale-menu-item")].map((i) => i.textContent);
        document.querySelector('.zone-history-menu [data-column="q"]').click();
        return [items, builder.encoding.x, offered("x"), document.querySelectorAll(".zone-history-menu").length];""",
    )
    assert result == [["q"], ["p", "q"], ["r"], 0]


def test_the_chips_show_a_history_button_only_when_the_history_offers_a_column(js_page: Page) -> None:
    """A chip has the ▾ only while its zone's history offers a column: none gone from the data nor on the zone."""
    result = _history(
        js_page,
        """const buttons = (role) => zone(role).querySelectorAll(".chip-history").length;
        put("color", "a");
        const none = buttons("color");
        put("color", "b");
        const one = buttons("color");
        builder.available = (name) => name !== "a";
        builder.render();
        const gone = buttons("color");
        return [none, one, gone, zone("color").querySelector(".chip-remove + .chip-history") === null];""",
    )
    assert result == [0, 1, 0, True]


def test_a_right_click_on_an_empty_zone_opens_its_history(js_page: Page) -> None:
    """An empty zone's right click opens the history's menu, whose column is placed when picked; an empty history opens nothing."""
    result = _history(
        js_page,
        """document.body.append(root);
        const click = (role) => {
          const event = new MouseEvent("contextmenu", { bubbles: true, cancelable: true, clientX: 10, clientY: 10 });
          zone(role).dispatchEvent(event);
          return event.defaultPrevented;
        };
        const menus = () => document.querySelectorAll(".zone-history-menu");
        const empty = [click("row"), menus().length];
        put("row", "r");
        builder.remove("row", 0);
        const opened = [click("row"), [...menus()[0].querySelectorAll(".scale-menu-item")].map((i) => i.textContent)];
        menus()[0].querySelector('[data-column="r"]').click();
        const placed = [builder.encoding.row, menus().length];
        const filled = [click("row"), menus().length];
        root.remove();
        return [empty, opened, placed, filled];""",
    )
    assert result == [[False, 0], [True, ["r"]], ["r", 0], [False, 0]]


def test_wrap_history_cannot_be_picked_while_x_has_an_nth_axis(js_page: Page) -> None:
    """While X has a second axis, the empty Wrap zone's history shows its columns, which cannot be picked."""
    result = _history(
        js_page,
        """document.body.append(root);
        put("wrap", "w");
        builder.remove("wrap", 0);
        put("x", "p");
        put("x", "q", 1, true);
        zone("wrap").dispatchEvent(new MouseEvent("contextmenu", { bubbles: true, cancelable: true }));
        const menu = document.querySelector(".zone-history-menu");
        const items = [...menu.querySelectorAll(".scale-menu-item")].map((i) => [i.textContent, i.disabled]);
        const title = menu.title;
        menu.remove();
        root.remove();
        return [items, title, builder.encoding.wrap];""",
    )
    assert result == [[["w", True]], "Wrap is not allowed with a second axis", None]
