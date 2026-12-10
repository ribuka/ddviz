/*
 * The dialog of a column by expression (docs/viewer-spec.md, "加工"): a
 * name and one polars expression, checked as they are typed (`POST
 * /api/transforms/expression/check`) and made (`POST
 * /api/transforms/expression`); the made column is added at the table's
 * right end. The same dialog, without the name, replaces a column's values
 * (`Transform column…`, `POST /api/transforms/replace/check` and `POST
 * /api/transforms/replace`); the column keeps its name and place. Without
 * the name too, it filters the table's rows (`Filter rows by expression…`,
 * checked by `POST /api/table/filter/check`): Apply hands the expression
 * to the page, which sets it on the table, and Clear removes it.
 */
import { abortTransform, failureText, makeTransform, refusalText, send } from "/static/transform_send.js";

// How long typing pauses before the expression is checked.
export const CHECK_WAIT_MS = 300;
const PLACEHOLDER = 'pl.col("price") * pl.col("quantity")';
// What tells a column by expression, a replacement and a filter of the
// rows apart: their title, their button, whether they have a name, the
// expression they start with (given what `open` got), their routes (a
// filter makes nothing on the server: `createUrl` null), and the body they
// send.
const MODES = {
  expression: {
    label: "Add column by expression",
    className: "viewer-expression-dialog",
    title: () => "Add column by expression",
    button: "Create",
    named: true,
    start: () => "",
    checkUrl: "/api/transforms/expression/check",
    createUrl: "/api/transforms/expression",
    body: ({ name, expr }) => ({ expr, name }),
  },
  replace: {
    label: "Transform column",
    className: "viewer-replace-dialog",
    title: (column) => `Transform "${column}"`,
    button: "Apply",
    named: false,
    start: (column) => columnExpression(column),
    checkUrl: "/api/transforms/replace/check",
    createUrl: "/api/transforms/replace",
    body: ({ column, expr }) => ({ column, expr }),
  },
  filter: {
    label: "Filter rows by expression",
    className: "viewer-filter-dialog",
    title: () => "Filter rows by expression",
    button: "Apply",
    named: false,
    start: (current) => current ?? "",
    checkUrl: "/api/table/filter/check",
    createUrl: null,
    body: ({ expr }) => ({ expr }),
  },
};

// Returns the expression a replacement of `column` starts with: the
// column as it is (`pl.col("<column>")`, the name written as a string).
export function columnExpression(column) {
  return `pl.col(${JSON.stringify(column)})`;
}

// Returns the offset in `text` of a place `{line, column}` (the line from 1,
// the column in characters from 0), kept within the text.
export function textOffset(text, { line, column }) {
  const lines = text.split("\n");
  const row = Math.min(Math.max(line, 1), lines.length);
  let offset = 0;
  for (let i = 0; i < row - 1; i++) offset += lines[i].length + 1;
  return offset + Math.min(Math.max(column, 0), lines[row - 1].length);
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

// Returns the dialog's elements, the dialog added to the body; a
// replacement's and a filter's have no name (`name` null), and only a
// filter's has Clear (`clear` null else).
function build(mode) {
  const { label, className, named } = MODES[mode];
  const dialog = element("dialog", { class: `viewer-transform-dialog ${className}`, "aria-label": label });
  const nameLabel = element("label", {}, "Name");
  const name = named ? element("input", { type: "text", spellcheck: "false", autocomplete: "off", "data-field": "name" }) : null;
  if (name) nameLabel.append(name);
  const expr = element("textarea", { rows: "6", wrap: "off", spellcheck: "false", placeholder: PLACEHOLDER, "aria-label": "Expression", "data-field": "expr" });
  const problem = element("p", { class: "viewer-transform-problem", role: "status" });
  const waiting = element("span", { class: "viewer-transform-waiting" });
  const abort = element("button", { type: "button", "data-action": "abort" }, "Abort");
  waiting.append(element("span", { class: "viewer-transform-spinner", "aria-hidden": "true" }), abort);
  waiting.hidden = true;
  const create = element("button", { type: "button", "data-action": "create" }, MODES[mode].button);
  const clear = mode === "filter" ? element("button", { type: "button", "data-action": "clear" }, "Clear") : null;
  const cancel = element("button", { type: "button", "data-action": "cancel" }, "Cancel");
  const row = element("div", { class: "viewer-transform-buttons" });
  row.append(waiting, create, ...(clear ? [clear] : []), cancel);
  const title = element("h2", {}, MODES[mode].title());
  dialog.append(title, ...(name ? [nameLabel] : []), expr, problem, row);
  document.body.append(dialog);
  return { dialog, title, name, expr, problem, waiting, abort, create, clear, cancel };
}

// The dialog: open() shows it empty. With `mode` "replace", it has no name,
// its button is Apply, and open(column) shows it for `column` with the
// expression `pl.col("<column>")`, checked at once. With `mode` "filter",
// it has no name, its buttons are Apply, Clear (on only when a filter is
// in use) and Cancel, and open(current) shows it with the filter in use
// (null for none), checked at once; Apply closes it and calls
// `applied(text)`, Clear closes it and calls `cleared()`. `created({id,
// columns})` is called after the server made the column and the dialog
// closed; `running(on)` when a column starts and stops being made. The name
// and the expression
// are checked once typing paused; Create is on only while the latest check
// passed, and an older answer is dropped. What is wrong is told below the
// expression; clicking it selects its place in the expression (an answer
// never moves the caret while it is typed). While Create waits, the fields
// and the buttons are off and Escape does not close it; Abort cancels it.
export class ExpressionDialog {
  constructor({ created = () => {}, running = () => {}, mode = "expression", applied = () => {}, cleared = () => {} }) {
    this.created = created;
    this.running = running;
    this.applied = applied;
    this.cleared = cleared;
    this.mode = MODES[mode];
    // The column a replacement replaces.
    this.column = null;
    this.parts = build(mode);
    this.seq = 0;
    this.timer = 0;
    this.creating = false;
    // The place of what is wrong in the expression ({start, end}), or null.
    this.place = null;
    this.wire();
  }

  // Listens to the fields, the keys and the buttons; returns nothing.
  wire() {
    const { dialog, name, expr, problem, abort, create, clear, cancel } = this.parts;
    name?.addEventListener("input", () => this.schedule());
    expr.addEventListener("input", () => this.schedule());
    name?.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.isComposing) {
        event.preventDefault();
        this.create();
      }
    });
    expr.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && event.ctrlKey && !event.isComposing) {
        event.preventDefault();
        this.create();
      }
    });
    dialog.addEventListener("cancel", (event) => {
      if (this.creating) {
        event.preventDefault();
      }
    });
    problem.addEventListener("click", () => this.selectPlace());
    create.addEventListener("click", () => this.create());
    clear?.addEventListener("click", () => {
      this.close();
      this.cleared();
    });
    cancel.addEventListener("click", () => this.close());
    abort.addEventListener("click", () => this.abort());
  }

  // Shows the dialog with empty fields and the name focused; for a
  // replacement, of `column`, with the expression of the column as it is,
  // focused and checked; for a filter, with the filter in use (`target`,
  // null for none), focused and checked when there is one. Returns nothing.
  open(target = null) {
    const { dialog, title, name, expr, clear } = this.parts;
    this.column = target;
    title.textContent = this.mode.title(target);
    if (name) name.value = "";
    expr.value = this.mode.start(target);
    if (clear) clear.disabled = target === null;
    this.tell("", null);
    this.parts.create.disabled = true;
    this.seq += 1;
    dialog.showModal();
    (name ?? expr).focus();
    if (!name && expr.value !== "") this.schedule();
  }

  // Returns the body of the check and of the making, from the fields.
  body() {
    const { name, expr } = this.parts;
    return this.mode.body({ name: name?.value, column: this.column, expr: expr.value });
  }

  // Closes the dialog unless a column is being made; returns nothing.
  close() {
    if (this.creating) {
      return;
    }
    clearTimeout(this.timer);
    this.seq += 1;
    this.parts.dialog.close();
  }

  // Shows `message` below the expression, with the place it tells (`{start,
  // end}` of the server, or null); returns nothing.
  tell(message, place) {
    const { problem } = this.parts;
    problem.textContent = message;
    this.place = place?.start ? { start: place.start, end: place.end ?? place.start } : null;
    problem.classList.toggle("viewer-transform-placed", this.place !== null);
    problem.title = this.place ? "Click to select it in the expression" : "";
  }

  // Selects the place of what is wrong in the expression; returns nothing.
  selectPlace() {
    if (this.place === null) {
      return;
    }
    const { expr } = this.parts;
    expr.focus();
    expr.setSelectionRange(textOffset(expr.value, this.place.start), textOffset(expr.value, this.place.end));
  }

  // Turns Create off and checks the fields once typing pauses; returns nothing.
  schedule() {
    this.parts.create.disabled = true;
    this.seq += 1;
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.check(), CHECK_WAIT_MS);
  }

  // Checks the name and the expression; tells what is wrong, or turns
  // Create on. An answer to an older check is dropped. Returns nothing.
  async check() {
    const seq = ++this.seq;
    const { create } = this.parts;
    let answer;
    try {
      answer = await send("POST", this.mode.checkUrl, this.body());
    } catch (error) {
      if (seq === this.seq) this.tell(failureText(error), null);
      return;
    }
    if (seq !== this.seq || this.creating) {
      return;
    }
    if (answer.status !== 200) {
      this.tell(refusalText(answer), null);
      return;
    }
    if (answer.data.ok) {
      this.tell("", null);
      create.disabled = false;
      return;
    }
    this.tell(answer.data.message, answer.data);
  }

  // Turns the fields and the buttons off while `on`, and shows the waiting
  // part; returns nothing.
  busy(on) {
    const { name, expr, create, cancel, waiting, abort } = this.parts;
    for (const field of [name, expr, cancel]) {
      if (field) field.disabled = on;
    }
    create.disabled = true;
    waiting.hidden = !on;
    abort.disabled = !on;
  }

  // Makes the column, when Create is on: closes the dialog and calls
  // `created` when made; else tells why and stays open. A filter makes
  // nothing on the server: it closes and calls `applied`. Returns nothing.
  async create() {
    const { expr, create } = this.parts;
    if (create.disabled || this.creating) {
      return;
    }
    if (this.mode.createUrl === null) {
      this.close();
      this.applied(expr.value);
      return;
    }
    clearTimeout(this.timer);
    this.seq += 1;
    this.creating = true;
    this.busy(true);
    this.tell("", null);
    this.running(true);
    let answer;
    try {
      answer = await makeTransform(this.mode.createUrl, this.body());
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
    this.tell(answer.message, answer.data);
    create.disabled = !answer.cancelled;
    expr.focus();
  }

  // Asks the server to cancel the column being made; returns nothing.
  async abort() {
    this.parts.abort.disabled = true;
    await abortTransform();
  }
}
