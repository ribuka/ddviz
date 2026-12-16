// Drop zones of the graph builder, laid out around the figure: Color, Symbol
// and Facet column above the figure, Y left of it, Facet row right of it, X
// below it, and Wrap in the corner right of Facet column and above Facet
// row. They are outside the scrolled figure and name its axes: X and Y by
// their name, the others by an icon (`zoneicons.js`), their name in their
// title and label. An empty zone shows its name or icon only while a column
// is dragged (the class `column-drag` of <html>). The zones edit the graph
// (`ddviz.server.encoding.Encoding`):
// - A column dropped on a zone takes that role, replacing the column there.
// - On X and Y, which hold several columns (the n-th axes), the zone is
//   split along its axis into a region per column. A column dropped in the
//   first INSERT_SHARE of the n-th region goes in before the n-th column,
//   in its last INSERT_SHARE after it, and in between it replaces it. X
//   runs left to right and Y top to bottom, as the panels of the axis
//   columns do. With two columns or more, each chip stands at the middle of
//   its region. The regions are the drawn axes of the columns where the
//   page gives them (`setAxes`): each axis's range, the gaps between them
//   split at their middle; a drop before the first goes in first, one past
//   the last goes in last. Else (one column, no drawn axes, or a direction
//   that scrolls) the zone is split into equal regions.
// - A placed column (a chip) dragged to another zone moves there; when that
//   zone holds a column, the two swap roles.
// - A chip's × button, or dropping it on the column list or outside every
//   zone, removes it.
// - Every role takes numeric and categorical columns alike: a categorical
//   column on X or Y is drawn in a band per level.
// - Wrap and the facets replace each other: a column placed on Wrap removes
//   those of Facet column and Facet row, and one placed on either removes Wrap's.
//   Wrap is refused while X or Y has an n-th axis, and an n-th axis while
//   Wrap has a column.
// While dragging, a line marks where a column would go in, and an outline
// marks the chip it would replace. Over a zone that refuses the column for
// Wrap and the n-th axes, the status bar says why (`showDropReason`).
// An edit is a candidate until the page commits it (its graph is drawn, or
// needs no figure): a failed plot rolls the zones back to the last committed
// state, with the state the page derives from them (`related`), and without
// calling `onChange` again.
// A zone of `STASHABLE` holding a column can be stashed (`toggleStash`): its
// chip stays, faded and struck through, and the graph given to `onChange`
// has the role empty until the stash is toggled off. The stash is an edit of
// its own, rolled back with the others. A change of the zone's column
// (another column placed, the chip removed, swapped or moved away, Wrap and
// the facets replacing each other) takes the stash off; a stashed chip moved
// to another zone is drawn there. The zones are as the chips show them:
// a stashed Wrap still refuses an n-th axis.
// Each zone keeps a history of the columns that left it by an edit
// (`ZoneHistory`: replaced, removed, moved or swapped away, or replaced by
// Wrap and the facets), with the settings the page kept for each
// (`columnSettings`); a stash, a load and a rollback put nothing in it. A
// chip's ▾, shown while the chip is hovered or focused and the history
// offers a column, opens the history's menu, and so does a right click on
// an empty zone: picking a column puts it in place of the chip's (of that
// n-th axis alone on X and Y), or on the empty zone, as an edit whose
// settings the page sets again (`restoredSettings`). A rollback brings the
// history back as committed, so that a failed edit leaves nothing in it nor
// drops an older column from it.

import { menuItem, Popup } from "./popup.js";
import { wrapShape, ZONE_ICONS } from "./zoneicons.js";
import { ZoneHistory } from "./zonehistory.js";

// Roles that hold a list of columns (the n-th axes after the first).
const AXES = ["x", "y"];
const LABELS = { x: "X", y: "Y", col: "Facet column", row: "Facet row", wrap: "Wrap", color: "Color", symbol: "Symbol" };
// The class of <html> while a column or a chip is dragged.
const DRAGGING = "column-drag";
// Roles that wrap replaces.
const FACETS = ["row", "col"];
// Roles that can be stashed.
export const STASHABLE = ["color", "symbol", "row", "col", "wrap"];
// The part of an axis column's region, at either end along the axis, where
// a drop goes in beside the column instead of replacing it. A part of the
// region, not of the chip: the regions split the whole zone, so the bands
// do not depend on how wide the column names are.
const INSERT_SHARE = 0.25;
// Pixels kept between two chips spread over their regions, and between a
// chip and the zone's edge (its border and padding).
const CHIP_GAP = 4;
const ZONE_INSET = 4;
// Why the history's menu cannot put a column on Wrap (`exclusion` "axes").
const WRAP_REFUSED = "Wrap is not allowed with a second axis";

// The menu of a zone's history.
const historyPopup = new Popup();

// The column being dragged: `{name, numeric, temporal, placed}` from the
// column list, where `placed()` is called when a drop takes it, or
// `{name, numeric, temporal, from, index}` for a chip. A dragover cannot read
// the drag's data.
let dragged = null;

export function beginDrag(column) {
  dragged = column;
  document.documentElement.classList.add(DRAGGING);
}

export function endDrag() {
  dragged = null;
  document.documentElement.classList.remove(DRAGGING);
}

// The column being dragged, for drop targets outside the builder (the filter pane).
export function draggedColumn() {
  return dragged;
}

// Says in the status bar why the drop target under the pointer refuses the
// dragged column, or hides it for null: the zones and the filter pane write
// the same element.
export function showDropReason(text) {
  const reason = document.getElementById("drop-reason");
  reason.textContent = text ?? "";
  reason.hidden = !text;
}

// Returns `count` equal regions (`[start, end]` each) of a zone from
// `start` to `end` along its axis.
function equalRegions(count, start, end) {
  const size = (end - start) / count;
  return Array.from({ length: count }, (_, i) => [start + i * size, start + (i + 1) * size]);
}

// Returns the regions of axes drawn at `spans` (`[start, end]` each, in
// order along the axis): each axis's span, with the gap to the next split
// at its middle. They touch: the end of one is the start of the next.
function axisRegions(spans) {
  return spans.map(([start, end], i) => [
    i === 0 ? start : (spans[i - 1][1] + start) / 2,
    i === spans.length - 1 ? end : (end + spans[i + 1][0]) / 2,
  ]);
}

// Returns what a drop at `at` along the axis does over `regions` (touching,
// in order): one in the first INSERT_SHARE of the n-th region goes in at n,
// one in its last INSERT_SHARE goes in at n + 1, and one in between (both
// bounds included) replaces the column at n. One before the first region
// goes in first, one past the last goes in last. The end of a region and
// the start of the next go in at the same place.
function locate(regions, at) {
  if (at < regions[0][0]) return { index: 0, insert: true };
  if (at > regions.at(-1)[1]) return { index: regions.length, insert: true };
  const index = regions.findIndex(([, end]) => at <= end);
  const [start, end] = regions[index];
  const part = end > start ? (at - start) / (end - start) : 0.5;
  if (part < INSERT_SHARE) return { index, insert: true };
  if (part > 1 - INSERT_SHARE) return { index: index + 1, insert: true };
  return { index, insert: false };
}

export class Builder {
  // `root` holds the zones (`[data-role]`); `columnList` takes chips dropped
  // to remove them; `onChange` gets the graph after each edit. `related`
  // (`{save, load}`) saves and loads the page's state derived from the
  // graph, which a snapshot keeps beside it.
  constructor(root, columnList, onChange, related = null) {
    this.zones = [...root.querySelectorAll(".zone[data-role]")];
    this.onChange = onChange;
    this.related = related;
    this.encoding = { x: [], y: [], color: null, symbol: null, row: null, col: null, wrap: null, elements: ["points"] };
    // Whether each placed column is numeric, for the filter pane a chip is dragged to.
    this.numeric = new Map();
    // The temporal kind of each placed column (`ddviz.shared.temporal.KINDS`), or null.
    this.temporal = new Map();
    // The stashed roles: their chips stay, the graph drawn has them empty.
    this.stashed = new Set();
    this.line = document.getElementById("drop-line");
    // The drawn axes of a role's columns (`setAxes`): none yet.
    this.axes = () => null;
    // The name an empty Y zone shows in place of its label, or null: the
    // counts' axis of a figure of X alone, set by the page.
    this.emptyYName = () => null;
    for (const zone of this.zones) this.attachZone(zone);
    // A chip dropped on the column list or outside every zone is removed.
    for (const target of [columnList, document]) {
      target.addEventListener("dragover", (event) => {
        if (!dragged?.from) return;
        event.preventDefault();
        event.dataTransfer.dropEffect = "move";
      });
      target.addEventListener("drop", (event) => {
        if (!dragged?.from) return;
        event.preventDefault();
        event.stopPropagation();
        const { from, index } = dragged;
        this.endDrag();
        this.remove(from, index);
      });
    }
    document.addEventListener("dragend", () => this.endDrag());
    // Counts the edits, so that a snapshot tells whether an edit came after it.
    this.edits = 0;
    // The columns that left each zone, set by the page: `columnSettings(role,
    // name)` returns the settings the zone keeps for its column `name` as it
    // leaves (null for none), `available(name)` whether the data still has
    // the column.
    this.history = new ZoneHistory();
    this.columnSettings = () => null;
    this.available = () => true;
    // The column being put back from a zone's history, `{role, settings}`,
    // while its edit is told to `onChange` (`restoredSettings`).
    this.restoring = null;
    this.render();
    this.committed = this.snapshot();
  }

  // Returns the graph, the kinds of its columns and the related state as
  // they are now.
  snapshot() {
    return {
      encoding: structuredClone(this.encoding),
      numeric: new Map(this.numeric),
      temporal: new Map(this.temporal),
      stashed: new Set(this.stashed),
      history: this.history.copy(),
      related: this.related?.save() ?? null,
      edits: this.edits,
    };
  }

  // Returns the zones of `state` (a snapshot) as JSON values, for the
  // drawing settings of undo and redo (`history.js`): the graph, the kinds
  // of its columns (sorted by name) and the stashed roles.
  static settings(state) {
    const { encoding, numeric, temporal, stashed } = state;
    const columns = [...new Set([...encoding.x, ...encoding.y, ...STASHABLE.map((role) => encoding[role])])]
      .filter((name) => name !== null)
      .sort();
    return {
      encoding: structuredClone(encoding),
      numeric: columns.map((name) => [name, numeric.get(name) ?? null]),
      temporal: columns.map((name) => [name, temporal.get(name) ?? null]),
      stashed: [...stashed].sort(),
    };
  }

  // Sets the zones to `settings` (`Builder.settings`) as an edit, without
  // telling `onChange`: the page plots the graph itself. The related state
  // is the page's to set.
  load(settings) {
    this.encoding = structuredClone(settings.encoding);
    for (const [name, numeric] of settings.numeric) this.numeric.set(name, numeric);
    for (const [name, temporal] of settings.temporal) this.temporal.set(name, temporal);
    this.stashed = new Set(settings.stashed);
    this.edits += 1;
    this.render();
  }

  // Makes `state` (a snapshot; by default the state now) the one a rollback
  // goes back to.
  commit(state = this.snapshot()) {
    this.committed = state;
  }

  // Whether an edit came after the committed state: it is still a candidate.
  uncommitted() {
    return this.edits !== this.committed.edits;
  }

  // Takes `history` (a `ZoneHistory`) as the zones' history, committed
  // too: that of another graph tab shown (docs/spec/ui-state.md, "グラフのタブ").
  setHistory(history) {
    this.history = history;
    this.committed = { ...this.committed, history: history.copy() };
  }

  // Goes back to the committed state, the related state and the zones'
  // history too, without telling `onChange`: nothing is plotted again.
  rollback() {
    const { encoding, numeric, temporal, stashed, history, related } = this.committed;
    this.encoding = structuredClone(encoding);
    this.numeric = new Map(numeric);
    this.temporal = new Map(temporal);
    this.stashed = new Set(stashed);
    this.history = history.copy();
    if (related !== null) this.related?.load(related);
    // The committed state again, under a new count: an older snapshot of
    // the same count is not taken for it.
    this.edits += 1;
    this.committed = { ...this.committed, edits: this.edits };
    this.render();
  }

  endDrag() {
    endDrag();
    showDropReason(null);
    this.mark(null, null);
    for (const zone of this.zones) zone.classList.remove("over");
  }

  // Marks where a drop on `zone` goes: a line where the column goes in, or
  // an outline around the chip it replaces; nothing for a null action.
  mark(zone, action) {
    for (const chip of document.querySelectorAll(".chip.target")) chip.classList.remove("target");
    this.line.hidden = true;
    if (!zone || !action || action.refused) return;
    const chips = [...zone.querySelectorAll(".chip")];
    if (!action.insert) {
      chips[action.index]?.classList.add("target");
      return;
    }
    if (!chips.length) return;
    const role = zone.dataset.role;
    const box = zone.getBoundingClientRect();
    const spans = chips.map((chip) => this.span(role, chip.getBoundingClientRect()));
    const at =
      action.index === 0
        ? spans[0][0] - 3
        : action.index === spans.length
          ? spans.at(-1)[1] + 3
          : (spans[action.index - 1][1] + spans[action.index][0]) / 2;
    const style = this.line.style;
    if (role === "x") {
      Object.assign(style, { left: `${at - 1}px`, top: `${box.top + 2}px`, width: "2px", height: `${box.height - 4}px` });
    } else {
      Object.assign(style, { left: `${box.left + 2}px`, top: `${at - 1}px`, width: `${box.width - 4}px`, height: "2px" });
    }
    this.line.hidden = false;
  }

  // Returns the start and end of a box along an axis role: x runs left to
  // right on the screen, y top to bottom.
  span(role, rect) {
    return role === "x" ? [rect.left, rect.right] : [rect.top, rect.bottom];
  }

  // Returns the columns of a role as a list.
  placed(role) {
    const value = this.encoding[role];
    if (AXES.includes(role)) return value;
    return value === null ? [] : [value];
  }

  // Returns what a drop of the dragged column on `zone` at `event` does:
  // `{index, insert}` (go in at `index` of the role's columns, or replace
  // the column there), or `{refused, reason}`: `reason` is what the status
  // bar says, none for a drop back on the column's own place, which changes
  // nothing.
  action(zone, event) {
    const role = zone.dataset.role;
    const column = dragged;
    if (role === "wrap" && this.exclusion(role, false, column.from) === "axes") {
      return { refused: true, reason: WRAP_REFUSED };
    }
    const placed = this.placed(role);
    let index = 0;
    let insert = false;
    if (AXES.includes(role) && placed.length > 0) {
      ({ index, insert } = this.position(zone, event));
    }
    if (this.exclusion(role, insert, column.from) === "wrap") {
      return { refused: true, reason: "A second axis is not allowed with a column on Wrap" };
    }
    if (insert) {
      // Where the column ends up once a chip of this role has left its place.
      const moved = column.from === role;
      const final = moved && index > column.index ? index - 1 : index;
      if (moved && final === column.index) return { refused: true };
      return { index, insert };
    }
    if (column.from === role && index === column.index) return { refused: true };
    return { index, insert };
  }

  // Returns what Wrap and the n-th axes, which exclude each other, refuse
  // of a column placed on `role` (going in beside the columns there when
  // `insert`): "axes" for Wrap while X or Y has an n-th axis, "wrap" for an
  // n-th axis while Wrap has a column, or null. `from` is the role of a
  // chip moved, which leaves its place.
  exclusion(role, insert, from = null) {
    if (role === "wrap" && AXES.some((axis) => this.placed(axis).length - (from === axis ? 1 : 0) > 1)) {
      return "axes";
    }
    if (AXES.includes(role) && insert && this.encoding.wrap !== null && from !== "wrap" && from !== role) {
      return "wrap";
    }
    return null;
  }

  // Returns why the column list's menu (columnmenu.js) cannot place the
  // column `name` on `role` by `mode` ("overwrite" or "append" on X and Y,
  // "set" on the others): the reasons, none when it can. A column already
  // in the role cannot go there again; Overwrite needs an axis to replace;
  // Append beside an axis makes an n-th axis, which Wrap refuses; Wrap is
  // refused while there is an n-th axis.
  menuRefusals(role, mode, name) {
    const placed = this.placed(role);
    const reasons = [];
    if (placed.includes(name)) reasons.push("Already placed");
    if (mode === "overwrite" && placed.length === 0) reasons.push("No axis to replace");
    const exclusion = this.exclusion(role, mode === "append" && placed.length > 0);
    if (exclusion === "wrap") reasons.push("Wrap has a column");
    if (exclusion === "axes") reasons.push("There is a second axis");
    return reasons;
  }

  // Places a listed `column` (`{name, numeric, temporal, placed}`) on `role`
  // by `mode`, as the column list's menu asks: Overwrite replaces the axis at
  // `index`, Append goes in after the last axis, and the others replace the
  // role's column. Checked again against the graph now; returns whether it
  // was placed, and calls `placed()` when it was.
  menuPlace(role, mode, column, index) {
    if (this.menuRefusals(role, mode, column.name).length) return false;
    const count = this.placed(role).length;
    if (mode === "overwrite" && index >= count) return false;
    const action = mode === "append" ? { index: count, insert: count > 0 } : { index: mode === "overwrite" ? index : 0, insert: false };
    this.place(role, { name: column.name, numeric: column.numeric, temporal: column.temporal }, action);
    column.placed?.();
    return true;
  }

  // Returns what a drop at the pointer on an axis zone does (`locate` over
  // the zone's regions): go in at `index`, or replace the column at `index`.
  position(zone, event) {
    const role = zone.dataset.role;
    const at = role === "x" ? event.clientX : event.clientY;
    return locate(this.regions(zone).regions, at);
  }

  // Sets where the columns of X and Y are drawn: `axes(role)` returns the
  // span (`[start, end]` in client coordinates along the axis) of each of
  // the role's columns, in their order, or null when the drawn figure does
  // not give them (no figure, a figure of other columns, or a direction that
  // scrolls). Call `layout` when they change.
  setAxes(axes) {
    this.axes = axes;
    this.layout();
  }

  // Returns the regions of an axis zone's columns (`{regions, spans}`):
  // those of the drawn axes, with their spans, for two columns or more when
  // the page gives them; else equal regions of the zone, without spans.
  regions(zone) {
    const role = zone.dataset.role;
    const count = this.placed(role).length;
    const spans = count > 1 ? this.axes(role) : null;
    if (spans?.length === count) return { regions: axisRegions(spans), spans };
    const [start, end] = this.span(role, zone.getBoundingClientRect());
    return { regions: equalRegions(count, start, end), spans: null };
  }

  // Puts each chip of X and Y, when they hold two columns or more, at the
  // middle of its region (of its drawn axis's span when there is one),
  // within the region and the zone; a long name is cut to fit. One chip is
  // centered by the zone's flex layout.
  layout() {
    for (const zone of this.zones) {
      const role = zone.dataset.role;
      if (!AXES.includes(role)) continue;
      const chips = [...zone.querySelectorAll(".chip")];
      const spread = chips.length > 1;
      zone.classList.toggle("spread", spread);
      if (!spread) continue;
      const box = zone.getBoundingClientRect();
      const [zoneStart, zoneEnd] = this.span(role, box);
      const { regions, spans } = this.regions(zone);
      chips.forEach((chip, i) => {
        const start = Math.max(regions[i][0] + (i > 0 ? CHIP_GAP / 2 : 0), zoneStart + ZONE_INSET);
        const end = Math.min(regions[i][1] - (i < chips.length - 1 ? CHIP_GAP / 2 : 0), zoneEnd - ZONE_INSET);
        chip.style.maxInlineSize = `${Math.max(end - start, 0)}px`;
        const size = role === "x" ? chip.offsetWidth : chip.offsetHeight;
        const middle = spans ? (spans[i][0] + spans[i][1]) / 2 : (regions[i][0] + regions[i][1]) / 2;
        // Its start in client coordinates, within the room left for it.
        const from = Math.min(Math.max(middle - size / 2, start), Math.max(end - size, start));
        if (role === "x") {
          chip.style.left = `${from - box.left - zone.clientLeft}px`;
        } else {
          // The rotated zone (app.css) turns its box upside down.
          chip.style.top = `${box.height - size - (from - box.top) - zone.clientTop}px`;
        }
      });
    }
  }

  attachZone(zone) {
    const role = zone.dataset.role;
    if (ZONE_ICONS[role]) {
      zone.setAttribute("aria-label", LABELS[role]);
      // Wrap's title explains it (index.html).
      zone.title ||= LABELS[role];
    }
    if (role === "wrap") zone.prepend(...wrapShape());
    // A right click on an empty zone opens its history's menu, when it
    // offers a column; one on a zone holding a column is the zone's menu's.
    zone.addEventListener("contextmenu", (event) => {
      if (this.placed(role).length) return;
      if (!this.openHistory(role, 0, (menu) => historyPopup.open(menu, event))) return;
      event.preventDefault();
      event.stopPropagation();
    });
    zone.addEventListener("dragover", (event) => {
      if (!dragged) return;
      event.preventDefault();
      event.stopPropagation();
      const action = this.action(zone, event);
      zone.classList.toggle("over", !action.refused);
      event.dataTransfer.dropEffect = action.refused ? "none" : dragged.from ? "move" : "copy";
      showDropReason(action.reason);
      this.mark(zone, action);
    });
    zone.addEventListener("dragleave", (event) => {
      if (zone.contains(event.relatedTarget)) return;
      zone.classList.remove("over");
      this.mark(null, null);
      showDropReason(null);
    });
    zone.addEventListener("drop", (event) => {
      if (!dragged) return;
      event.preventDefault();
      event.stopPropagation();
      const action = this.action(zone, event);
      const column = dragged;
      this.endDrag();
      if (action.refused) return;
      this.place(zone.dataset.role, column, action);
      column.placed?.();
    });
  }

  // Places `column` on `role` as `action` says, swapping with a chip's role.
  // Within one role, a chip goes in at its new place or swaps with the
  // chip it replaces.
  place(role, column, { index, insert }) { // noqa: C901
    this.numeric.set(column.name, column.numeric);
    this.temporal.set(column.name, column.temporal ?? null);
    const list = this.placed(role).slice();
    if (column.from === role) {
      if (insert) {
        list.splice(index, 0, column.name);
        list.splice(index > column.index ? column.index : column.index + 1, 1);
      } else {
        [list[index], list[column.index]] = [list[column.index], list[index]];
      }
      this.setRole(role, list);
      return this.changed();
    }
    const displaced = insert ? undefined : list[index];
    if (insert) list.splice(index, 0, column.name);
    else list[index] = column.name;
    this.setRole(role, list);
    if (column.from) {
      const source = this.placed(column.from).slice();
      if (displaced !== undefined) source[column.index] = displaced;
      else source.splice(column.index, 1);
      this.setRole(column.from, source);
    }
    if (role === "wrap") for (const facet of FACETS) this.setRole(facet, []);
    if (FACETS.includes(role)) this.setRole("wrap", []);
    this.changed();
  }

  // Sets the elements drawn (`ddviz.server.encoding.ELEMENTS`), in their order.
  setElements(elements) {
    this.encoding.elements = elements;
    this.changed();
  }

  // Sets the elements drawn as an edit, without telling `onChange`: the
  // page plots the graph itself (an axis put on a log scale that blocks an
  // element, app.js). A rollback brings the elements committed back.
  setElementsQuietly(elements) {
    this.encoding.elements = elements;
    this.edits += 1;
    this.render();
  }

  remove(role, index) {
    const list = this.placed(role).slice();
    list.splice(index, 1);
    this.setRole(role, list);
    this.changed();
  }

  // Sets the columns of `role`; a change of its column takes its stash off.
  // The columns that leave go first in its history, with their settings.
  setRole(role, list) {
    const before = this.placed(role);
    const value = AXES.includes(role) ? list : (list[0] ?? null);
    if (value !== this.encoding[role]) this.stashed.delete(role);
    for (const name of before) {
      if (!list.includes(name)) this.history.add(role, name, this.columnSettings(role, name));
    }
    this.encoding[role] = value;
  }

  // Returns the columns the history of `role` offers to put back, newest
  // first: none on the zone now nor gone from the data.
  historyNames(role) {
    return this.history.names(role, this.placed(role), this.available);
  }

  // Puts `name` back from the history of `role` in place of the column at
  // `index` (on an empty zone, as its column), as an edit told to
  // `onChange`, during which `restoredSettings` gives the settings kept
  // with it.
  restore(role, index, name) {
    this.restoring = { role, settings: this.history.settings(role, name) };
    try {
      const column = { name, numeric: this.numeric.get(name), temporal: this.temporal.get(name) };
      this.place(role, column, { index, insert: false });
    } finally {
      this.restoring = null;
    }
  }

  // Returns the settings to set again for the column of `role` in the edit
  // being told to `onChange`: those kept in its history with the column
  // put back, or null for any other edit (the defaults).
  restoredSettings(role) {
    return this.restoring?.role === role ? this.restoring.settings : null;
  }

  // Opens the menu of the history of `role` (`historyNames`) with `open(menu)`,
  // unless it offers nothing; picking a column puts it back in place of the
  // column at `index`. On Wrap while X or Y has an n-th axis, the columns
  // are shown but cannot be picked. Returns whether it opened.
  openHistory(role, index, open) {
    const names = this.historyNames(role);
    if (!names.length) return false;
    const refused = role === "wrap" && this.exclusion(role, false) === "axes";
    const menu = document.createElement("div");
    menu.className = "scale-menu zone-history-menu";
    menu.setAttribute("role", "menu");
    if (refused) menu.title = WRAP_REFUSED;
    for (const name of names) {
      const item = menuItem(
        name,
        () => {
          historyPopup.close();
          this.restore(role, index, name);
        },
        { disabled: refused },
      );
      item.setAttribute("role", "menuitem");
      item.dataset.column = name;
      menu.append(item);
    }
    open(menu);
    return true;
  }

  isStashed(role) {
    return this.stashed.has(role);
  }

  // Stashes the column of `role`, or takes its stash off, as an edit told
  // to `onChange`; nothing for a role that cannot be stashed or holds no
  // column.
  toggleStash(role) {
    if (!STASHABLE.includes(role) || this.encoding[role] === null) return;
    if (!this.stashed.delete(role)) this.stashed.add(role);
    this.changed();
  }

  // Returns the graph drawn: the zones' with the stashed roles empty.
  drawn() {
    const encoding = structuredClone(this.encoding);
    for (const role of this.stashed) encoding[role] = null;
    return encoding;
  }

  changed() {
    this.edits += 1;
    this.render();
    this.onChange(this.drawn());
  }

  render() {
    for (const zone of this.zones) {
      const role = zone.dataset.role;
      const placed = this.placed(role);
      const chips = placed.map((name, index) => this.chip(role, name, index));
      for (const old of zone.querySelectorAll(":scope > .zone-label, :scope > .zone-icon, :scope > .chip")) old.remove();
      zone.append(this.label(role, placed), ...chips);
      zone.classList.toggle("filled", placed.length > 0);
    }
    this.layout();
  }

  // Returns what names the zone of `role`: its icon, or for X and Y its
  // name; an empty Y zone of a figure of X alone names the counts' axis
  // instead (`emptyYName`), shown whether a column is dragged or not.
  label(role, placed) {
    const label = document.createElement("span");
    if (ZONE_ICONS[role]) {
      label.className = "zone-icon";
      label.innerHTML = ZONE_ICONS[role];
      return label;
    }
    const axisName = role === "y" && !placed.length && this.emptyYName();
    label.className = axisName ? "zone-label axis-name" : "zone-label";
    label.textContent = axisName || LABELS[role];
    return label;
  }

  chip(role, name, index) {
    const chip = document.createElement("span");
    chip.className = "chip";
    chip.draggable = true;
    chip.title = name;
    if (this.stashed.has(role)) {
      chip.classList.add("stashed");
      chip.title = `${name} (stashed: left out of the plot. Right-click > Stash to bring it back)`;
    }
    const text = document.createElement("span");
    text.className = "chip-name";
    // A duration is drawn as seconds.
    text.textContent = this.temporal.get(name) === "duration" ? `${name} (s)` : name;
    const close = document.createElement("button");
    close.className = "chip-remove";
    close.type = "button";
    close.textContent = "×";
    close.title = "Remove";
    close.addEventListener("click", () => this.remove(role, index));
    chip.append(text, close);
    if (this.historyNames(role).length) chip.append(this.historyButton(role, index));
    chip.addEventListener("dragstart", (event) => {
      event.stopPropagation();
      beginDrag({ name, numeric: this.numeric.get(name), temporal: this.temporal.get(name), from: role, index });
      event.dataTransfer.setData("text/plain", name);
      // A move to a role or out of the builder; a copy to the filter pane, which keeps the chip.
      event.dataTransfer.effectAllowed = "copyMove";
    });
    return chip;
  }

  // Returns the ▾ of the chip at `index` of `role`, which opens the menu of
  // the role's history under it, or closes the menu it opened.
  historyButton(role, index) {
    const button = document.createElement("button");
    button.className = "chip-history";
    button.type = "button";
    button.textContent = "▾";
    button.title = "Recent columns";
    button.setAttribute("aria-label", "Recent columns");
    button.setAttribute("aria-haspopup", "menu");
    button.addEventListener("click", () => {
      if (historyPopup.anchor === button) {
        historyPopup.close();
        return;
      }
      // The history offers nothing any more (its columns gone from the data).
      if (!this.openHistory(role, index, (menu) => historyPopup.openUnder(menu, button))) this.render();
    });
    return button;
  }
}
