/*
 * The dialog of a flag of duplicates (docs/viewer-spec.md, "重複のフラグ"):
 * one column or more of those a transform may read (`GET
 * /api/transforms/columns`), each picked in a field of its own row, the
 * values of the rows duplicated and of the others, and a name; made by
 * `POST /api/transforms/duplicate`, the flag is added at the table's right
 * end.
 */
import { ColumnField } from "/static/column_field.js";
import { abortTransform, failureText, makeTransform, refusalText, send } from "/static/transform_send.js";

const COLUMNS_URL = "/api/transforms/columns";
const CREATE_URL = "/api/transforms/duplicate";
// The values and the name the dialog starts with (the server's defaults).
export const DEFAULT_LABELS = ["duplicated", "unique"];
export const DEFAULT_NAME = "duplicated";

// Returns the text shown once above the table after a flag named `name`
// was made, whose rows duplicated hold `duplicated`.
export function noticeText(name, duplicated) {
  return `To see only the duplicated rows, filter "${name}" by "${duplicated}" in its column menu.`;
}

// Returns whether a flag can be made of `columns` (the column of each row,
// null when none is picked) and `labels` (the two values as typed): every
// row has a column, none twice, and the two values, without white space at
// either end, are not empty and differ.
export function canCreate(columns, labels) {
  if (columns.length === 0 || columns.some((column) => column === null)) {
    return false;
  }
  if (new Set(columns).size !== columns.length) {
    return false;
  }
  const [duplicated, unique] = labels.map((label) => label.trim());
  return duplicated !== "" && unique !== "" && duplicated !== unique;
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

// Returns a labelled text box, its `data-field` set to `field`.
function textField(text, field, attributes = {}) {
  const label = element("label", {}, text);
  const input = element("input", { type: "text", spellcheck: "false", autocomplete: "off", "data-field": field, ...attributes });
  label.append(input);
  return { label, input };
}

// Returns the dialog's elements, the dialog added to the body.
function build() {
  const dialog = element("dialog", { class: "viewer-transform-dialog viewer-duplicate-dialog", "aria-label": "Flag duplicates" });
  const rows = element("div", { class: "viewer-duplicate-rows" });
  const add = element("button", { type: "button", "data-action": "add" }, "+ Add column");
  const duplicated = textField("Duplicated rows", "duplicated");
  const unique = textField("Unique rows", "unique");
  const name = textField("Name", "name", { placeholder: DEFAULT_NAME });
  const problem = element("p", { class: "viewer-transform-problem", role: "status" });
  const waiting = element("span", { class: "viewer-transform-waiting" });
  const abort = element("button", { type: "button", "data-action": "abort" }, "Abort");
  waiting.append(element("span", { class: "viewer-transform-spinner", "aria-hidden": "true" }), abort);
  waiting.hidden = true;
  const create = element("button", { type: "button", "data-action": "create" }, "Create");
  const cancel = element("button", { type: "button", "data-action": "cancel" }, "Cancel");
  const buttons = element("div", { class: "viewer-transform-buttons" });
  buttons.append(waiting, create, cancel);
  const labels = element("div", { class: "viewer-duplicate-labels" });
  labels.append(duplicated.label, unique.label);
  dialog.append(element("h2", {}, "Flag duplicates"), rows, add, labels, name.label, problem, buttons);
  document.body.append(dialog);
  return {
    dialog, rows, add, duplicated: duplicated.input, unique: unique.input, name: name.input,
    problem, waiting, abort, create, cancel,
  };
}

// The dialog: open() shows it with one empty row and the default values.
// `created({id, columns, duplicated})` is called after the server made the
// flag and the dialog closed (`duplicated`: the value of its rows
// duplicated); `running(on)` when a flag starts and stops being made.
// Create is on only while `canCreate` holds, and Enter does what it does
// unless a column's list is open. While Create waits, the fields and the
// buttons are off and Escape does not close it; Abort cancels it. A refusal
// keeps Create off until a field changes.
export class DuplicateDialog {
  constructor({ created, running = () => {} }) {
    this.created = created;
    this.running = running;
    this.parts = build();
    this.fields = [];
    this.columns = [];
    this.creating = false;
    this.refused = false;
    this.wire();
  }

  // Listens to the fields, the keys and the buttons; returns nothing.
  wire() {
    const { dialog, add, duplicated, unique, name, create, cancel, abort } = this.parts;
    for (const field of [duplicated, unique, name]) {
      field.addEventListener("input", () => this.edited());
    }
    dialog.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.isComposing && event.target.matches("input")) {
        event.preventDefault();
        this.create();
      }
    });
    dialog.addEventListener("cancel", (event) => {
      if (this.creating) {
        event.preventDefault();
      }
    });
    add.addEventListener("click", () => this.addRow().focus());
    create.addEventListener("click", () => this.create());
    cancel.addEventListener("click", () => this.close());
    abort.addEventListener("click", () => this.abort());
  }

  // Adds a row with an empty column field; returns the field.
  addRow() {
    const field = new ColumnField({ changed: () => this.edited() });
    field.setColumns(this.columns);
    const row = element("div", { class: "viewer-duplicate-row" });
    const remove = element("button", { type: "button", "data-action": "remove", "aria-label": "Remove column", title: "Remove column" }, "×");
    remove.addEventListener("click", () => this.removeRow(field, row));
    row.append(field.element, remove);
    this.parts.rows.append(row);
    this.fields.push(field);
    this.edited();
    return field;
  }

  // Removes the row of `field`, unless it is the only one; returns nothing.
  removeRow(field, row) {
    if (this.fields.length === 1) {
      return;
    }
    this.fields = this.fields.filter((other) => other !== field);
    row.remove();
    this.edited();
    this.parts.add.focus();
  }

  // Turns Create on or off after a change, and the rows' × off when one is
  // left; returns nothing.
  edited() {
    this.refused = false;
    this.update();
  }

  // Sets Create and the rows' × from the fields; returns nothing.
  update() {
    const { create, rows, duplicated, unique } = this.parts;
    const ready = canCreate(this.fields.map((field) => field.value), [duplicated.value, unique.value]);
    create.disabled = this.creating || this.refused || !ready;
    for (const remove of rows.querySelectorAll("[data-action='remove']")) {
      remove.disabled = this.creating || this.fields.length === 1;
    }
  }

  // Shows the dialog with one empty row, the default values and no name,
  // the first field focused; reads the columns it may pick. Returns nothing.
  async open() {
    const { dialog, rows, duplicated, unique, name, problem } = this.parts;
    rows.replaceChildren();
    this.fields = [];
    this.columns = [];
    [duplicated.value, unique.value] = DEFAULT_LABELS;
    name.value = "";
    problem.textContent = "";
    const field = this.addRow();
    dialog.showModal();
    field.focus();
    await this.loadColumns();
  }

  // Reads the columns a transform may read and gives them to the fields,
  // or tells why it cannot; returns nothing.
  async loadColumns() {
    let answer;
    try {
      answer = await send("GET", COLUMNS_URL);
    } catch (error) {
      this.parts.problem.textContent = failureText(error);
      return;
    }
    if (answer.status !== 200) {
      this.parts.problem.textContent = refusalText(answer);
      return;
    }
    this.columns = answer.data.columns;
    for (const field of this.fields) {
      field.setColumns(this.columns);
    }
    this.update();
  }

  // Closes the dialog unless a flag is being made; returns nothing.
  close() {
    if (!this.creating) {
      this.parts.dialog.close();
    }
  }

  // Turns the fields and the buttons off while `on`, and shows the waiting
  // part; returns nothing.
  busy(on) {
    const { add, duplicated, unique, name, cancel, waiting, abort } = this.parts;
    for (const field of [add, duplicated, unique, name, cancel, ...this.fields.map((f) => f.input)]) {
      field.disabled = on;
    }
    waiting.hidden = !on;
    abort.disabled = !on;
    this.update();
  }

  // Makes the flag, when Create is on: closes the dialog and calls
  // `created` when made; else tells why and stays open. Returns nothing.
  async create() {
    const { create, duplicated, unique, name, problem } = this.parts;
    if (create.disabled || this.creating || this.fields.some((field) => field.isOpen())) {
      return;
    }
    const labels = [duplicated.value, unique.value];
    const body = { columns: this.fields.map((field) => field.value), labels, name: name.value };
    this.creating = true;
    this.busy(true);
    problem.textContent = "";
    this.running(true);
    let answer;
    try {
      answer = await makeTransform(CREATE_URL, body);
    } finally {
      this.creating = false;
      this.busy(false);
      this.running(false);
    }
    if (answer.made) {
      this.close();
      this.created({ ...answer.made, duplicated: labels[0].trim() });
      return;
    }
    problem.textContent = answer.message;
    this.refused = !answer.cancelled;
    this.update();
  }

  // Asks the server to cancel the flag being made; returns nothing.
  async abort() {
    this.parts.abort.disabled = true;
    await abortTransform();
  }
}
