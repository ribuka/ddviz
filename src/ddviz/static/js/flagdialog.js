// The flag columns (docs/spec/flags.md, "フラグ列"): the dialog that makes one
// from a column and a condition, with its values and name (`POST
// /api/flags`), the confirmation of the removal of one the drawing settings
// use, and the names of the flag columns removed on this page, which the
// steps of undo and redo and the favorites applied are checked against. The
// page (app.js) opens the dialog from the column menu (columnmenu.js) and
// applies the settings.
import { holdsKind, reconcile, referencedColumns } from "./drawfile.js";
import { columnOperators, flagBody, flagName, flagTexts } from "./flagtexts.js";
import { sendFlag } from "./flagsend.js";
import { FlagValues } from "./flagvalues.js";
import { plainEnter } from "./keys.js";
import { errorText } from "./notice.js";

// How the server starts its refusal of a flag of the definition of another,
// by condition and by expression (`SAME_FLAG`, `SAME_EXPRESSION` of
// ddviz.server.flags).
export const SAME_FLAGS = ["The same flag already exists: ", "A flag column of the same expression already exists: "];
const BLANK_LABEL = "Enter the value labels";
const SAME_LABELS = "Make the two value labels different";

// Returns the error of the values `labels` of a flag: blank, or alike
// (without white space at either end); null when they can be sent.
export function labelsError([held, other]) {
  if (!held.trim() || !other.trim()) return BLANK_LABEL;
  return held.trim() === other.trim() ? SAME_LABELS : null;
}

// The places of the drawing settings, in the order the confirmation names
// them, each with whether it refers to the column `name`.
const PLACES = [
  ["X", (s, name) => s.zones.encoding.x.includes(name)],
  ["Y", (s, name) => s.zones.encoding.y.includes(name)],
  ["Color", (s, name) => s.zones.encoding.color === name],
  ["Symbol", (s, name) => s.zones.encoding.symbol === name],
  ["Facet column", (s, name) => s.zones.encoding.col === name],
  ["Facet row", (s, name) => s.zones.encoding.row === name],
  ["Wrap", (s, name) => s.zones.encoding.wrap === name],
  ["Local filter", (s, name) => s.filters.some((card) => (card.expr === undefined ? card.name === name : card.columns.includes(name)))],
  ["Axis settings", (s, name) => axisColumns(s.axes).has(name)],
  ["Legend settings", (s, name) => legendColumns(s.options).has(name)],
];

// Returns the columns of the axes' settings: the dialog's, the angles', the
// log and reversed ones and those keeping their levels.
function axisColumns(axes) {
  const names = new Set(axes.dialog.map(([column]) => column));
  for (const [key] of axes.angles) names.add(key.slice(key.indexOf(":") + 1));
  for (const axis of ["x", "y"]) for (const column of [...axes.logs[axis], ...axes.reversed[axis]]) names.add(column);
  for (const column of axes.keepLevels) names.add(column);
  return names;
}

// Returns the columns of the legend's settings: the sizes and the shapes of
// the symbol levels.
function legendColumns(options) {
  const names = new Set(options.levelSizes.map(([column]) => column));
  if (options.levelShapes) names.add(options.levelShapes.column);
  return names;
}

// Returns the places of the drawing settings `settings` that refer to the
// column `name` (`referencedColumns` of drawfile.js), in the order of the
// confirmation: empty when none does. A stashed role counts as its role.
export function flagPlaces(settings, name) {
  if (!referencedColumns(settings).includes(name)) return [];
  return PLACES.filter(([, refers]) => refers(settings, name)).map(([place]) => place);
}

// Returns the text of the confirmation of the removal of the flag column
// `name` the places `places` use.
export function deleteText(name, places) {
  return `Deleting ${name} also removes it from these settings that use it: ${places.join(", ")}`;
}

// Returns `{settings, dropped}`: the drawing settings `settings` without the
// columns of `names` they refer to, taken out as `reconcile` takes out a
// column the data lacks; `dropped` those taken out, sorted.
export function withoutColumns(settings, names) {
  const gone = new Set(names);
  const referenced = referencedColumns(settings);
  const columns = Object.fromEntries(referenced.map((name) => [name, "kept"]));
  const kinds = Object.fromEntries(referenced.filter((name) => !gone.has(name)).map((name) => [name, "kept"]));
  return reconcile(settings, columns, kinds);
}

// Returns the toast of the flag columns removed, `dropped`, taken out of
// settings applied.
export function droppedFlagsText(dropped) {
  return `Removed the deleted flag columns: ${dropped.join(", ")}`;
}

// The names of the flag columns removed on this page: one made again under
// its name is forgotten, but settings that hold it of another kind than it
// is made again lose it.
export class DeletedFlags {
  #names = new Set();
  // The kind of each flag column made again under a removed name.
  #remade = new Map();

  add(name) {
    this.#names.add(name);
  }

  // The flag column `name` is made again (or anew), of the kind `kind`
  // (`/api/column-kinds`), or null when it is not known: a flag by
  // expression may be of another kind than the one removed (Issue #534).
  forget(name, kind) {
    if (!this.#names.delete(name)) return;
    if (kind === null) this.#remade.delete(name);
    else this.#remade.set(name, kind);
  }

  // Whether the flag column `name` was removed (and not made again).
  has(name) {
    return this.#names.has(name);
  }

  // Returns `{settings, dropped}`: `settings` without the columns removed
  // they refer to, and those made again they hold of another kind
  // (`holdsKind`), as `withoutColumns` takes them out; `dropped` empty when
  // none.
  strip(settings) {
    const changed = (name) => this.#remade.has(name) && !holdsKind(settings, name, this.#remade.get(name));
    const gone = referencedColumns(settings).filter((name) => this.#names.has(name) || changed(name));
    if (!gone.length) return { settings, dropped: [] };
    return withoutColumns(settings, gone);
  }
}

// The dialog that makes a flag column. `created(name)` is called once the
// server made it, after the dialog closed. A refusal (400, 409) tells the
// server's reason in the dialog, which stays open; Escape and Cancel close
// it without making one. The values and the name follow the condition
// until typed in; a field typed blank follows it again.
export class FlagDialog {
  constructor(dialog, { created, toasts = null }) {
    this.dialog = dialog;
    this.created = created;
    this.toasts = toasts;
    this.column = null;
    // Raised at each open and close: an older answer is dropped.
    this.generation = 0;
    // Whether a flag sent waits for its answer: Enter and Create send no
    // other meanwhile.
    this.sending = false;
    this.edited = { held: false, other: false, name: false };
    this.build();
    dialog.addEventListener("close", () => {
      this.generation++;
      this.values.close();
    });
  }

  get isOpen() {
    return this.dialog.open;
  }

  // Fills the dialog: the column, the operator, the value, the values of
  // the flag, its name, the server's refusal and the buttons.
  build() {
    const make = (tag, className, text = "") => Object.assign(document.createElement(tag), { className, textContent: text });
    this.dialog.classList.add("join-dialog", "flag-dialog");
    const title = make("h2", "join-title", "Create flag");
    this.columnName = make("div", "flag-column");
    this.op = make("select", "flag-op");
    this.values = new FlagValues(() => this.update());
    const condition = make("div", "flag-condition");
    condition.append(this.op, this.values.element);
    this.held = this.textField("held", "Label when true");
    this.other = this.textField("other", "Label when false");
    this.labelError = make("div", "flag-label-error");
    this.name = this.textField("name", "Column name");
    this.error = make("div", "join-error flag-error");
    this.createButton = make("button", "primary flag-create", "Create");
    this.createButton.type = "button";
    const cancel = make("button", "flag-cancel", "Cancel");
    cancel.type = "button";
    const buttons = make("div", "join-buttons");
    buttons.append(this.createButton, cancel);
    const rows = [this.held, this.other, this.name].map((input) => {
      const row = make("label", "flag-row", input.getAttribute("aria-label"));
      row.append(input);
      return row;
    });
    this.dialog.replaceChildren(title, this.columnName, condition, rows[0], rows[1], this.labelError, rows[2], this.error, buttons);
    this.op.addEventListener("change", () => {
      this.values.setOp(this.op.value);
      this.update();
    });
    this.dialog.addEventListener("keydown", (event) => {
      if (!plainEnter(event) || event.target.tagName === "BUTTON") return;
      event.preventDefault();
      this.create();
    });
    this.createButton.addEventListener("click", () => this.create());
    cancel.addEventListener("click", () => this.dialog.close());
  }

  // Returns the field of the flag's `key` (`held`, `other` or `name`): typed
  // in, it no longer follows the condition until typed blank, and is
  // filled again once left blank.
  textField(key, label) {
    const input = document.createElement("input");
    input.type = "text";
    input.className = `flag-${key}`;
    input.setAttribute("aria-label", label);
    input.addEventListener("input", () => {
      this.edited[key] = input.value.trim() !== "";
      this.update();
    });
    input.addEventListener("change", () => this.update());
    return input;
  }

  // Opens the dialog for the column `column` (`{name, numeric, temporal}`),
  // with its first operator and no value.
  open(column) {
    this.column = column;
    this.columnName.textContent = column.name;
    const { ops, first } = columnOperators(column);
    this.op.replaceChildren(...ops.map(([op, text]) => new Option(text, op)));
    this.op.value = first;
    this.edited = { held: false, other: false, name: false };
    for (const input of [this.held, this.other, this.name]) input.value = "";
    this.error.textContent = "";
    this.values.open(column, first);
    this.update();
    this.dialog.showModal();
    this.toasts?.over(this.dialog);
    this.values.focus();
  }

  // Returns the temporal kind of the column's values (null for a number or
  // a text).
  get temporal() {
    return this.column.numeric ? this.column.temporal : null;
  }

  // Returns `{value, texts, labels, name}`: the value read (null while it
  // cannot be), the values of the condition, the values to send (those
  // typed in, the condition's otherwise) and the name typed in (null for
  // the default).
  chosen() {
    const found = this.values.read();
    const value = found.value === undefined ? null : found.value;
    const texts = value === null ? ["", ""] : flagTexts(this.op.value, value, this.temporal);
    const labels = [this.edited.held ? this.held.value : texts[0], this.edited.other ? this.other.value : texts[1]];
    return { value, texts, labels, name: this.edited.name ? this.name.value : null };
  }

  // Fills the fields that follow the condition (not one being typed blank),
  // shows the error of the values typed, and turns Create on once the
  // value is read and the values can be sent.
  update() {
    const { value, texts, labels } = this.chosen();
    const auto = [
      [this.held, "held", texts[0]],
      [this.other, "other", texts[1]],
      [this.name, "name", flagName(this.column.name, this.op.value, value, this.temporal)],
    ];
    for (const [input, key, text] of auto) {
      const blanking = document.activeElement === input && input.value.trim() === "";
      if (!this.edited[key] && !blanking) input.value = text;
    }
    const error = value === null ? null : labelsError(labels);
    this.labelError.textContent = this.edited.held || this.edited.other ? (error ?? "") : "";
    this.createButton.disabled = this.sending || value === null || error !== null;
  }

  // Sends the flag; closes the dialog and calls `created` once made.
  async create() {
    if (this.sending) return;
    const { value, labels, name } = this.chosen();
    if (value === null || labelsError(labels) !== null) {
      this.values.showError();
      return;
    }
    const typed = this.edited.held || this.edited.other;
    const mine = ++this.generation;
    this.sending = true;
    this.createButton.disabled = true;
    try {
      await sendFlag({
        dialog: this.dialog,
        path: "/api/flags",
        body: flagBody({ column: this.column.name, op: this.op.value, value, labels: typed ? labels : null, name }),
        error: this.error,
        isCurrent: () => mine === this.generation,
        made: async (response) => (await response.json()).name,
        created: (made) => this.created(made),
      });
    } finally {
      this.sending = false;
      if (mine === this.generation) this.update();
    }
  }
}

// Asks in the modal `dialog` whether to remove the flag column `name` the
// places `places` use (`deleteText`); resolves true on Delete, false on
// Cancel and Escape.
export function confirmDelete(dialog, name, places, toasts = null) {
  const text = Object.assign(document.createElement("p"), { className: "flag-delete-text", textContent: deleteText(name, places) });
  const remove = Object.assign(document.createElement("button"), { type: "button", className: "primary flag-delete", textContent: "Delete" });
  const cancel = Object.assign(document.createElement("button"), { type: "button", className: "flag-delete-cancel", textContent: "Cancel" });
  const buttons = Object.assign(document.createElement("div"), { className: "join-buttons" });
  buttons.append(remove, cancel);
  dialog.classList.add("join-dialog", "flag-delete-dialog");
  dialog.replaceChildren(text, buttons);
  return new Promise((resolve) => {
    let answer = false;
    remove.addEventListener("click", () => {
      answer = true;
      dialog.close();
    });
    cancel.addEventListener("click", () => dialog.close());
    dialog.addEventListener("close", () => resolve(answer), { once: true });
    dialog.showModal();
    toasts?.over(dialog);
    cancel.focus();
  });
}

// Returns the request that makes the flag `flag` of a file of the drawing
// settings: `[url, body]`, one by expression its expression and name, one
// of duplicates its columns, values and name, one of a card of the local
// filter its card's condition, values and name, another its condition,
// values and name; a transformation of a column its column and expression.
function flagRequest(flag) {
  if (flag.kind === "transform") return ["/api/transforms", JSON.stringify({ column: flag.column, expr: flag.expr })];
  if (flag.kind === "expression") return ["/api/flags/expression", JSON.stringify({ expr: flag.expr, name: flag.name })];
  if (flag.kind === "duplicate") {
    const { columns, labels, name } = flag;
    return ["/api/flags/duplicate", JSON.stringify({ columns, labels, name })];
  }
  if (flag.kind === "filter") {
    const { filter, labels, name } = flag;
    return ["/api/flags/filter", JSON.stringify({ filter, labels, name })];
  }
  if (flag.kind === "selection") {
    const { name, base, steps } = flag;
    return ["/api/flags/selection/restore", JSON.stringify({ name, base, steps })];
  }
  const { column, op, value, labels, name } = flag;
  return ["/api/flags", flagBody({ column, op, value, labels, name })];
}

// Makes the flag columns of a file of the drawing settings (`source.flags`,
// `[{kind, column, op, value, labels, name}]`, `[{kind, expr, name}]` by
// expression, `[{kind, name, base, steps}]` of the selected rows,
// `[{kind, columns, labels, name}]` of duplicates and `[{kind, filter,
// labels, name}]` of a card of the local filter) and its transformations
// of columns (`{kind: "transform", column, expr}`, made when `transforms`)
// in their order (`POST /api/flags`, `POST /api/flags/expression`, `POST
// /api/flags/selection/restore`, `POST /api/flags/duplicate`, `POST
// /api/flags/filter`, `POST /api/transforms`), flags under their names, and returns those refused,
// `[{name, detail, transform}]` (a transformation's `name` its column): a
// flag the server has already (the page loaded again) is not refused.
export async function createFlags(flags, transforms = true) {
  const refused = [];
  for (const flag of flags) {
    const transform = flag.kind === "transform";
    if (transform && !transforms) continue;
    const name = transform ? flag.column : flag.name;
    const [url, body] = flagRequest(flag);
    const response = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body });
    if (response.ok) continue;
    const detail = errorText(await response.text(), response.status);
    if (!SAME_FLAGS.some((start) => detail.startsWith(start))) refused.push({ name, detail, transform });
  }
  return refused;
}

// Returns the error of the flag `name` of a file of the drawing settings
// that could not be made, refused with `detail`; of the transformation of
// the column `name` with `transform`.
export function refusedFlagText({ name, detail, transform = false }) {
  return `Could not make the ${transform ? "transform" : "flag"} of the drawing settings (${name}: ${detail})`;
}
