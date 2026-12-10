/*
 * The dialog of a join (docs/viewer-spec.md, "join"): the joined table's
 * path, read by `POST /api/transforms/join/source` (typed and loaded, or
 * picked with the window's dialog), the kind (by keys or by rows) and the
 * pairs of keys, each a column of the table's files and one of the joined
 * table picked in the column fields; made by `POST /api/transforms/join`,
 * its columns are added at the table's right end.
 */
import { ColumnField } from "/static/column_field.js";
import { abortTransform, failureText, makeTransform, refusalText, send } from "/static/transform_send.js";

const COLUMNS_URL = "/api/transforms/columns";
const LIST_URL = "/api/transforms";
const SOURCE_URL = "/api/transforms/join/source";
const CREATE_URL = "/api/transforms/join";
// Why the menu's item is off while a join is in the list (one at a time).
export const JOIN_EXISTS = "Remove the current join first.";

// Returns why a join cannot be started with the transforms of the listing
// (`GET /api/transforms`): `JOIN_EXISTS` when one is a join, else null.
export function joinOff(transforms) {
  return transforms.some((transform) => transform.kind === "join") ? JOIN_EXISTS : null;
}

// Returns a count written with thousands separators.
function count(n) {
  return n.toLocaleString("en-US");
}

// Returns the text shown once above the table after a join: the rows of
// the table it matched (`{rows, matched, skipped}` from the server), and
// the columns not added for holding the same values, when any.
export function joinNoticeText({ rows, matched, skipped }) {
  const joined = `Joined ${count(matched)} of ${count(rows)} rows.`;
  return skipped.length ? `${joined} Not added (same values): ${skipped.join(", ")}` : joined;
}

// Returns the text of the joined table read: its rows and columns.
export function sourceText({ rows, columns }) {
  return `${count(rows)} rows, ${count(columns.length)} columns`;
}

// Returns whether a join can be made: the joined table is `loaded`, and a
// join by keys (`kind` "key") has one pair or more, each with both columns
// picked (`keys`: `[left, right]`, null when none is picked).
export function canJoin(loaded, kind, keys) {
  if (!loaded) {
    return false;
  }
  if (kind === "rows") {
    return true;
  }
  return keys.length > 0 && keys.every(([left, right]) => left !== null && right !== null);
}

// Returns a new element of `tag` with `attributes` and `text`.
function element(tag, attributes = {}, text = "") {
  const made = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    made.setAttribute(name, value);
  }
  made.textContent = text;
  return made;
}

// Returns a radio button of the kind `value` with its label.
function kindRadio(value, text, checked) {
  const label = element("label", { class: "viewer-join-kind" });
  const input = element("input", { type: "radio", name: "viewer-join-kind", value, "data-field": "kind" });
  input.checked = checked;
  label.append(input, document.createTextNode(text));
  return { label, input };
}

// Returns the row of the joined table's path: its field and the buttons
// that read it (Load, and the window's dialogs).
function buildSource() {
  const row = element("div", { class: "viewer-join-source" });
  const label = element("label", {}, "Joined table");
  const path = element("input", { type: "text", spellcheck: "false", autocomplete: "off", "data-field": "path" });
  label.append(path);
  const load = element("button", { type: "button", "data-action": "load" }, "Load");
  const file = element("button", { type: "button", class: "viewer-window-only", "data-action": "browse-file" }, "Browse file…");
  const folder = element("button", { type: "button", class: "viewer-window-only", "data-action": "browse-folder" }, "Browse folder…");
  row.append(label, load, file, folder);
  return { row, path, load, file, folder };
}

// Returns the dialog's elements, the dialog added to the body.
function build() {
  const dialog = element("dialog", { class: "viewer-transform-dialog viewer-join-dialog", "aria-label": "Join" });
  const source = buildSource();
  const info = element("p", { class: "viewer-join-info", "data-field": "info" });
  const kinds = element("div", { class: "viewer-join-kinds", role: "radiogroup", "aria-label": "Kind" });
  const byKey = kindRadio("key", "Key", true);
  const byRows = kindRadio("rows", "Rows", false);
  kinds.append(byKey.label, byRows.label);
  const keys = element("div", { class: "viewer-join-keys" });
  const rows = element("div", { class: "viewer-duplicate-rows" });
  const add = element("button", { type: "button", "data-action": "add" }, "+ Add key");
  keys.append(rows, add);
  const problem = element("p", { class: "viewer-transform-problem", role: "status" });
  const waiting = element("span", { class: "viewer-transform-waiting" });
  const abort = element("button", { type: "button", "data-action": "abort" }, "Abort");
  waiting.append(element("span", { class: "viewer-transform-spinner", "aria-hidden": "true" }), abort);
  waiting.hidden = true;
  const create = element("button", { type: "button", "data-action": "create" }, "Join");
  const cancel = element("button", { type: "button", "data-action": "cancel" }, "Cancel");
  const buttons = element("div", { class: "viewer-transform-buttons" });
  buttons.append(waiting, create, cancel);
  dialog.append(element("h2", {}, "Join"), source.row, info, kinds, keys, problem, buttons);
  document.body.append(dialog);
  return {
    dialog, ...source, info, byKey: byKey.input, byRows: byRows.input, keys, rows, add,
    problem, waiting, abort, create, cancel,
  };
}

// The dialog: open() shows it with no joined table, the kind Key and one
// empty pair. `created({id, columns, rows, matched, skipped})` is called
// after the server made the join and the dialog closed; `running(on)` when
// a join starts and stops being made. Join is on only while `canJoin`
// holds; Enter in the path loads it, elsewhere it does what Join does
// unless a column's list is open. While Join waits, the fields and the
// buttons are off and Escape does not close it; Abort cancels it. A refusal
// keeps Join off until a field changes.
export class JoinDialog {
  constructor({ created, running = () => {} }) {
    this.created = created;
    this.running = running;
    this.parts = build();
    this.pairs = [];
    this.tableColumns = [];
    this.source = null;
    this.loads = 0;
    this.creating = false;
    this.refused = false;
    this.wire();
  }

  // Listens to the fields, the keys and the buttons; returns nothing.
  wire() {
    const { dialog, path, load, file, folder, byKey, byRows, add, create, cancel, abort } = this.parts;
    path.addEventListener("input", () => this.forget());
    for (const radio of [byKey, byRows]) {
      radio.addEventListener("change", () => this.edited());
    }
    dialog.addEventListener("keydown", (event) => this.key(event));
    dialog.addEventListener("cancel", (event) => {
      if (this.creating) {
        event.preventDefault();
      }
    });
    load.addEventListener("click", () => this.load());
    file.addEventListener("click", () => this.browse("file"));
    folder.addEventListener("click", () => this.browse("folder"));
    add.addEventListener("click", () => this.addPair().left.focus());
    create.addEventListener("click", () => this.create());
    cancel.addEventListener("click", () => this.close());
    abort.addEventListener("click", () => this.abort());
  }

  // Answers Enter in a text box: Load in the path, Join elsewhere (a
  // column's list takes its own Enter); returns nothing.
  key(event) {
    if (event.key !== "Enter" || event.isComposing || !event.target.matches("input[type='text']")) {
      return;
    }
    event.preventDefault();
    if (event.target === this.parts.path) {
      this.load();
    } else {
      this.create();
    }
  }

  // Returns the kind chosen: "key" or "rows".
  get kind() {
    return this.parts.byRows.checked ? "rows" : "key";
  }

  // Adds a pair of empty column fields; returns `{left, right}`.
  addPair() {
    const left = new ColumnField({ changed: () => this.edited(), label: "Column of the table" });
    const right = new ColumnField({ changed: () => this.edited(), label: "Column of the joined table" });
    left.setColumns(this.tableColumns);
    right.setColumns(this.source ? this.source.columns.map((column) => column.name) : []);
    const row = element("div", { class: "viewer-duplicate-row viewer-join-pair" });
    const remove = element("button", { type: "button", "data-action": "remove", "aria-label": "Remove key", title: "Remove key" }, "×");
    const pair = { left, right, row };
    remove.addEventListener("click", () => this.removePair(pair));
    row.append(left.element, element("span", { class: "viewer-join-equals" }, "="), right.element, remove);
    this.parts.rows.append(row);
    this.pairs.push(pair);
    this.edited();
    return pair;
  }

  // Removes `pair`, unless it is the only one; returns nothing.
  removePair(pair) {
    if (this.pairs.length === 1) {
      return;
    }
    this.pairs = this.pairs.filter((other) => other !== pair);
    pair.row.remove();
    this.edited();
    this.parts.add.focus();
  }

  // Lets Join on again after a change; returns nothing.
  edited() {
    this.refused = false;
    this.update();
  }

  // Sets Join, the keys' part (hidden by rows) and the pairs' × from the
  // fields; returns nothing.
  update() {
    const { create, keys, rows } = this.parts;
    keys.hidden = this.kind === "rows";
    const pairs = this.pairs.map(({ left, right }) => [left.value, right.value]);
    create.disabled = this.creating || this.refused || !canJoin(this.source !== null, this.kind, pairs);
    for (const remove of rows.querySelectorAll("[data-action='remove']")) {
      remove.disabled = this.creating || this.pairs.length === 1;
    }
  }

  // Shows the dialog with no joined table, the kind Key and one empty
  // pair, the path focused; reads the columns of the table's files. Returns
  // nothing.
  async open() {
    const { dialog, path, load, info, byKey, rows, problem } = this.parts;
    rows.replaceChildren();
    this.pairs = [];
    this.tableColumns = [];
    this.source = null;
    this.loads += 1;
    path.value = "";
    load.disabled = false;
    info.textContent = "";
    byKey.checked = true;
    problem.textContent = "";
    this.addPair();
    dialog.showModal();
    path.focus();
    await this.loadTableColumns();
  }

  // Reads the columns of the table's files (those a transform may read,
  // without the columns the transforms added; a column of the files
  // replaced is still one of them) and gives them to the left
  // fields, or tells why it cannot; returns nothing.
  async loadTableColumns() {
    let readable;
    let listed;
    try {
      [readable, listed] = await Promise.all([send("GET", COLUMNS_URL), send("GET", LIST_URL)]);
    } catch (error) {
      this.parts.problem.textContent = failureText(error);
      return;
    }
    const refused = [readable, listed].find((answer) => answer.status !== 200);
    if (refused) {
      this.parts.problem.textContent = refusalText(refused);
      return;
    }
    const added = new Set(
      listed.data.transforms.filter((transform) => transform.kind !== "replace").flatMap((transform) => transform.columns),
    );
    this.tableColumns = readable.data.columns.filter((column) => !added.has(column));
    for (const { left } of this.pairs) {
      left.setColumns(this.tableColumns);
    }
    this.update();
  }

  // Forgets the joined table read, as its path changed; returns nothing.
  forget() {
    this.loads += 1;
    this.parts.load.disabled = false;
    this.setSource(null);
    this.parts.info.textContent = "";
    this.edited();
  }

  // Keeps `source` (`{path, rows, columns}` or null) and gives its columns
  // to the right fields; returns nothing.
  setSource(source) {
    this.source = source;
    const names = source ? source.columns.map((column) => column.name) : [];
    for (const { right } of this.pairs) {
      right.setColumns(names);
    }
  }

  // Reads the joined table of the path; tells its rows and columns, or why
  // it cannot. An answer to an older load is dropped. Returns nothing.
  async load() {
    const { path, info, problem, load } = this.parts;
    if (this.creating || load.disabled) {
      return;
    }
    const mine = ++this.loads;
    this.setSource(null);
    info.textContent = "Loading…";
    problem.textContent = "";
    load.disabled = true;
    this.update();
    let answer;
    try {
      answer = await send("POST", SOURCE_URL, { path: path.value });
    } catch (error) {
      answer = { failure: failureText(error) };
    }
    if (mine !== this.loads) {
      return;
    }
    load.disabled = false;
    info.textContent = answer.status === 200 ? sourceText(answer.data) : "";
    if (answer.status === 200) {
      this.setSource(answer.data);
    } else {
      problem.textContent = answer.failure ?? refusalText(answer);
    }
    this.edited();
  }

  // Asks the window for a file or a folder (`kind`), puts it in the path
  // and reads it; returns nothing.
  async browse(kind) {
    const api = window.pywebview?.api;
    if (!api || this.creating) {
      return;
    }
    const picked = await api.choose_join(kind);
    if (picked) {
      this.parts.path.value = picked;
      this.forget();
      await this.load();
    }
  }

  // Closes the dialog unless a join is being made; returns nothing.
  close() {
    if (!this.creating) {
      this.loads += 1;
      this.parts.load.disabled = false;
      this.parts.dialog.close();
    }
  }

  // Turns the fields and the buttons off while `on`, and shows the waiting
  // part; returns nothing.
  busy(on) {
    const { path, load, file, folder, byKey, byRows, add, cancel, waiting, abort } = this.parts;
    const fields = this.pairs.flatMap(({ left, right }) => [left.input, right.input]);
    for (const field of [path, load, file, folder, byKey, byRows, add, cancel, ...fields]) {
      field.disabled = on;
    }
    waiting.hidden = !on;
    abort.disabled = !on;
    this.update();
  }

  // Makes the join, when Join is on: closes the dialog and calls `created`
  // when made; else tells why and stays open. Returns nothing.
  async create() {
    const { create, problem } = this.parts;
    if (create.disabled || this.creating || this.pairs.some(({ left, right }) => left.isOpen() || right.isOpen())) {
      return;
    }
    const keys = this.kind === "rows" ? [] : this.pairs.map(({ left, right }) => ({ left: left.value, right: right.value }));
    this.creating = true;
    this.busy(true);
    problem.textContent = "";
    this.running(true);
    let answer;
    try {
      answer = await makeTransform(CREATE_URL, { kind: this.kind, keys });
    } finally {
      this.creating = false;
      this.busy(false);
      this.running(false);
    }
    if (answer.made) {
      this.close();
      this.created(answer.made);
      return;
    }
    problem.textContent = answer.message;
    this.refused = !answer.cancelled;
    this.update();
  }

  // Asks the server to cancel the join being made; returns nothing.
  async abort() {
    this.parts.abort.disabled = true;
    await abortTransform();
  }
}
