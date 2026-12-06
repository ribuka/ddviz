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
        "c（Stash 中：描画では無いものとして扱う。右クリックの Stash で戻す）",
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
        "wrap": "第 n 軸があると Wrap に置けない",
        "leftWrap": None,
        "color": None,
        "ended": None,
        "dropped": [None, None],
        "insert": "Wrap に列があると第 n 軸を置けない",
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
