// The tabs of the window's graph screen (docs/spec/ui-state.md, "グラフのタブ"):
// the Table tab, fixed first, and the graph tabs right of it; their order,
// names, files of the drawing settings, which one is shown and the limit of
// the graph tabs' number. Pure: the page keeps each tab's state of the page
// (`page`, app.js) and draws the row of the tabs (tabstrip.js).

// The longest name a tab takes, in characters.
export const MAX_NAME = 40;

// The id of the Table tab: the graph tabs' ids start at 1, and the server
// keeps the table of every row of each tab by its id.
export const TABLE_ID = 0;

// Returns the place a tab dragged to `x` goes to among the tabs' `centers`
// (their middles along the row, in order, the dragged one's included, at
// `from`): the number of the other tabs whose middle is left of `x`.
export function dropIndex(centers, from, x) {
  return centers.filter((center, i) => i !== from && center < x).length;
}

export class GraphTabs {
  // `max` is the most graph tabs (`plot.max_tabs`), null until the page
  // knows it; `table` the state of the page of the Table tab, and `page`
  // that of the first graph tab, `Graph 1`, which is shown.
  constructor(max, table, page) {
    this.max = max;
    // The number of the next default name: it only grows, so that a closed
    // tab's number is not given again.
    this.number = 1;
    // `{id, kind, name, file, page}`, in the order of the row: `kind` is
    // "table" for the Table tab, first, and "graph" for the others; `file`
    // is the path of a graph tab's file of the drawing settings, which `Save
    // drawing settings` writes (the one it opened with or last saved to), or
    // null.
    this.list = [{ id: TABLE_ID, kind: "table", name: "Table", file: null, page: table }, this.make(page)];
    this.shown = this.list[1].id;
  }

  // Returns a new graph tab of `page`, named `Graph <n>`, without a file.
  make(page) {
    const id = this.number;
    const tab = { id, kind: "graph", name: `Graph ${id}`, file: null, page };
    this.number += 1;
    return tab;
  }

  // Returns the graph tabs, in the order of the row.
  get graphs() {
    return this.list.filter((tab) => tab.kind === "graph");
  }

  // Whether another graph tab can be made: not before the limit is known.
  get canAdd() {
    return this.max !== null && this.graphs.length < this.max;
  }

  // Whether the tab `id` can be closed: a graph tab, not the last one.
  closable(id) {
    return this.get(id)?.kind === "graph" && this.graphs.length > 1;
  }

  // Returns the tab of `id`, or undefined.
  get(id) {
    return this.list.find((tab) => tab.id === id);
  }

  // Returns the tab shown.
  get active() {
    return this.get(this.shown);
  }

  // Adds a graph tab of `page` at the end; returns it, or null at the limit.
  // A tab of a file of the drawing settings is named `name` (cut at
  // MAX_NAME characters) and keeps its `file`; it takes a number all the
  // same.
  add(page, name = null, file = null) {
    if (!this.canAdd) return null;
    const tab = this.make(page);
    if (name !== null) tab.name = [...name].slice(0, MAX_NAME).join("") || tab.name;
    tab.file = file;
    this.list.push(tab);
    return tab;
  }

  // Adds a graph tab of `page` right of the graph tab `id`, without its
  // file; returns it, or null at the limit or for a graph tab not there.
  duplicate(id, page) {
    const at = this.list.findIndex((tab) => tab.id === id && tab.kind === "graph");
    if (!this.canAdd || at < 0) return null;
    const tab = this.make(page);
    this.list.splice(at + 1, 0, tab);
    return tab;
  }

  // Removes the tab `id`, unless it cannot close (`closable`); returns the
  // tab shown after: the one right of a tab shown that closes, else the one
  // left of it, and the same tab when another closes. Null when nothing
  // closed.
  close(id) {
    if (!this.closable(id)) return null;
    const at = this.list.findIndex((tab) => tab.id === id);
    this.list.splice(at, 1);
    if (id === this.shown) this.shown = this.list[Math.min(at, this.list.length - 1)].id;
    return this.active;
  }

  // Renames the graph tab `id` to `text` trimmed and cut at MAX_NAME
  // characters; a blank text leaves the name. Returns whether the name
  // changed.
  rename(id, text) {
    const tab = this.get(id);
    const name = [...text.trim()].slice(0, MAX_NAME).join("");
    if (tab?.kind !== "graph" || name === "" || name === tab.name) return false;
    tab.name = name;
    return true;
  }

  // Moves the graph tab at `from` to `to` (both places in the row, `to`
  // among the others: `dropIndex`); the Table tab stays first, and a tab
  // put left of it goes right of it. Returns whether the order changed.
  move(from, to) {
    if (from < 1 || from >= this.list.length) return false;
    const place = Math.max(1, to);
    if (place === from) return false;
    const [tab] = this.list.splice(from, 1);
    this.list.splice(Math.min(place, this.list.length), 0, tab);
    return true;
  }

  // Returns the tab `step` places right (negative: left) of the tab shown,
  // round from one end to the other, the Table tab among them.
  beside(step) {
    const at = this.list.findIndex((tab) => tab.id === this.shown);
    const n = this.list.length;
    return this.list[(((at + step) % n) + n) % n];
  }
}
