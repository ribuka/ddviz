// The flags of duplicates (docs/spec/flags.md, "重複のフラグ"): the dialog where the
// columns are picked, one a row, with the values of the rows duplicated and
// of the others and the name, and the flag made (`POST
// /api/flags/duplicate`). Making it waits with a spinner and `Abort` (`POST
// /api/flags/duplicate/cancel`). The page (app.js) opens it from the
// window's `Data → Flag duplicates…` and from the column menu
// (columnmenu.js), the column clicked in the first row.
import { ColumnField } from "./columnfield.js";
import { labelsError } from "./flagdialog.js";
import { wasCancelled } from "./joindialog.js";
import { plainEnter } from "./keys.js";
import { errorText } from "./notice.js";

// The default values of the rows duplicated and of the others, and the
// default name (`DUPLICATE_LABELS`, `DUPLICATE_NAME` of ddviz.server.flags).
export const DUPLICATE_LABELS = ["duplicated", "unique"];
export const DUPLICATE_NAME = "duplicated";
const CANCELLED = "Aborted.";

// Returns the error of the columns picked `names` (null for a row not
// picked): `Column picked twice: <column>` for the first picked twice,
// null otherwise.
export function columnsError(names) {
  const seen = new Set();
  for (const name of names) {
    if (name === null) continue;
    if (seen.has(name)) return `Column picked twice: ${name}`;
    seen.add(name);
  }
  return null;
}

// Returns the body of `POST /api/flags/duplicate`: the columns in the order
// of their rows; the values `labels` when one of them was typed (`typed`),
// else null; the name, null when blank.
export function duplicateBody(columns, labels, typed, name) {
  return { columns, labels: typed ? labels : null, name: name.trim() ? name : null };
}

function element(tag, className, text) {
  const made = document.createElement(tag);
  if (className) made.className = className;
  if (text !== undefined) made.textContent = text;
  return made;
}

function button(className, text, onClick) {
  const made = element("button", className, text);
  made.type = "button";
  made.addEventListener("click", onClick);
  return made;
}

// The dialog of a flag of duplicates: rows of a column's field (`ColumnField`
// over `/api/columns`, the flag columns left out of the candidates) with ×
// (off on a single row), `+ Add column`, the values `Duplicate rows` and `Unique
// rows`, `Name`, the error of the fields, the server's refusal and the buttons.
// Create is on once every row has a column picked, none twice, and the
// values can be sent; Enter (not on a button, nor while a field lists its
// candidates) is Create. While Create waits, every field and Cancel are off
// and Escape does not close it; `Abort` cancels it, after which
// `Aborting…` shows until the answer: cancelled, the fields come back
// with `Aborted.`, refused, with the reason; made, it closes and
// `created(name)` is called. `answered()` is called once Create is
// answered, made or not (its parts are written under the overlay of a
// conversion, which no plot result takes away).
export class DuplicateFlagDialog {
  constructor(dialog, { created, answered = () => {}, toasts = null }) {
    this.dialog = dialog;
    this.created = created;
    this.answered = answered;
    this.toasts = toasts;
    this.rows = [];
    this.sending = false;
    this.cancelling = false;
    this.edited = { held: false, other: false };
    // Raised at each open and close: an older answer is dropped.
    this.generation = 0;
    this.build();
    dialog.addEventListener("cancel", (event) => {
      if (this.sending) event.preventDefault();
    });
    dialog.addEventListener("close", () => {
      this.generation++;
      for (const row of this.rows) row.field.close();
    });
  }

  get isOpen() {
    return this.dialog.open;
  }

  // Fills the dialog: the rows of the columns, the values, the name, the
  // errors and the buttons.
  build() {
    this.dialog.classList.add("join-dialog", "duplicate-flag-dialog");
    const title = element("h2", "join-title", "Flag duplicates");
    this.list = element("div", "duplicate-flag-columns");
    this.addButton = button("duplicate-flag-add", "+ Add column", () => {
      this.addRow().field.input.focus();
      this.update();
    });
    this.held = this.labelField("held", "Duplicate rows");
    this.other = this.labelField("other", "Unique rows");
    this.name = element("input", "duplicate-flag-name");
    Object.assign(this.name, { type: "text", spellcheck: false, placeholder: DUPLICATE_NAME });
    this.name.setAttribute("aria-label", "Column name");
    const rows = [
      [this.held, "Duplicate rows"],
      [this.other, "Unique rows"],
      [this.name, "Name"],
    ].map(([input, text]) => {
      const row = element("label", "flag-row", text);
      row.append(input);
      return row;
    });
    this.fieldError = element("div", "flag-label-error duplicate-flag-field-error");
    this.error = element("div", "join-error flag-error");
    this.error.setAttribute("role", "alert");
    this.spinner = element("span", "join-spinner");
    this.spinner.setAttribute("role", "status");
    this.spinner.setAttribute("aria-label", "Creating");
    this.busyText = element("span", "join-busy", "Aborting…");
    this.abortButton = button("join-abort", "Abort", () => this.abort());
    const wait = element("div", "join-wait");
    wait.append(this.spinner, this.busyText, this.abortButton);
    this.createButton = button("primary flag-create", "Create", () => this.create());
    this.cancelButton = button("flag-cancel", "Cancel", () => this.dialog.close());
    const buttons = element("div", "join-buttons");
    buttons.append(wait, this.createButton, this.cancelButton);
    this.dialog.replaceChildren(title, this.list, this.addButton, ...rows, this.fieldError, this.error, buttons);
    // Enter is Create, but on a button or while a field lists its
    // candidates (Enter picks one there): seen before the field takes it.
    this.dialog.addEventListener(
      "keydown",
      (event) => {
        if (!plainEnter(event) || event.target.tagName === "BUTTON") return;
        if (this.rows.some((row) => row.field.list !== null)) return;
        event.preventDefault();
        this.create();
      },
      true,
    );
  }

  // Returns the field of the value `key` (`held` or `other`): typed in, its
  // value is sent.
  labelField(key, label) {
    const input = element("input", `duplicate-flag-${key}`);
    Object.assign(input, { type: "text", spellcheck: false });
    input.setAttribute("aria-label", label);
    input.addEventListener("input", () => {
      this.edited[key] = true;
      this.update();
    });
    return input;
  }

  // Adds a row of a column, empty, at the end; returns it.
  addRow() {
    const row = {};
    row.field = new ColumnField("/api/columns", "Column", {
      onPick: () => this.update(),
      onEdit: () => this.update(),
      shown: (column) => !column.flag,
    });
    row.remove = button("join-remove-column", "×", () => {
      row.field.close();
      this.rows = this.rows.filter((other) => other !== row);
      row.element.remove();
      this.update();
    });
    row.remove.title = "Remove this column";
    row.remove.setAttribute("aria-label", "Remove this column");
    row.element = element("div", "join-added-column duplicate-flag-column");
    row.element.append(row.field.input, row.remove);
    this.rows.push(row);
    this.list.append(row.element);
    return row;
  }

  // Opens the dialog with one row, holding `column` (`{name}`) when given,
  // the default values and no name; the empty field is focused, or else
  // `+ Add column`.
  open(column = null) {
    this.generation++;
    for (const row of this.rows) row.field.close();
    this.rows = [];
    this.list.replaceChildren();
    const first = this.addRow();
    if (column !== null) first.field.set(column.name);
    this.held.value = DUPLICATE_LABELS[0];
    this.other.value = DUPLICATE_LABELS[1];
    this.edited = { held: false, other: false };
    this.name.value = "";
    this.sending = false;
    this.cancelling = false;
    this.showError("");
    this.update();
    this.dialog.showModal();
    this.toasts?.over(this.dialog);
    if (column === null) first.field.input.focus();
    else this.addButton.focus();
  }

  // The columns picked, in the order of their rows (null for a row not picked).
  columns() {
    return this.rows.map((row) => row.field.value);
  }

  // Returns the error of the fields (the values, then the columns), or null.
  fieldsError() {
    return labelsError([this.held.value, this.other.value]) ?? columnsError(this.columns());
  }

  // Whether Create may be pressed: every row picked, the fields without
  // error, nothing waited for.
  ready() {
    const columns = this.columns();
    return !this.sending && columns.length > 0 && !columns.includes(null) && this.fieldsError() === null;
  }

  // Shows the error of the fields, and turns the fields and the buttons on
  // or off: off while Create waits.
  update() {
    const locked = this.sending;
    this.fieldError.textContent = this.fieldsError() ?? "";
    for (const row of this.rows) {
      row.field.disabled = locked;
      row.remove.disabled = locked || this.rows.length === 1;
    }
    for (const input of [this.addButton, this.held, this.other, this.name, this.cancelButton]) input.disabled = locked;
    this.createButton.disabled = !this.ready();
    this.spinner.hidden = !locked;
    this.busyText.hidden = !(locked && this.cancelling);
    this.abortButton.hidden = !locked;
    this.abortButton.disabled = this.cancelling;
  }

  // Shows the server's refusal in red, or a notice plainly.
  showError(text, notice = false) {
    this.error.textContent = text;
    this.error.classList.toggle("join-notice", notice);
  }

  // Makes the flag: everything waits meanwhile; made, the dialog closes and
  // `created` is called; refused or cancelled, it tells it and the fields
  // come back.
  async create() {
    if (!this.ready()) return;
    const mine = ++this.generation;
    const typed = this.edited.held || this.edited.other;
    const body = duplicateBody(this.columns(), [this.held.value, this.other.value], typed, this.name.value);
    this.sending = true;
    this.cancelling = false;
    this.showError("");
    this.update();
    let answer;
    try {
      const response = await fetch("/api/flags/duplicate", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      answer = { ok: response.ok, status: response.status, text: await response.text() };
    } catch (error) {
      answer = { ok: false, status: undefined, text: error?.message ?? String(error) };
    } finally {
      this.sending = false;
      this.cancelling = false;
      this.answered();
    }
    if (mine !== this.generation) return;
    if (answer.ok) {
      this.dialog.close();
      await this.created(JSON.parse(answer.text).name);
      return;
    }
    if (wasCancelled(answer)) this.showError(CANCELLED, true);
    else this.showError(errorText(answer.text, answer.status));
    this.update();
    if (!this.dialog.contains(document.activeElement)) this.createButton.focus();
  }

  // Cancels the flag waited for; its answer then tells how it ended. A
  // cancel the server did not take may be sent again.
  async abort() {
    if (!this.sending || this.cancelling) return;
    this.cancelling = true;
    this.update();
    let ok = false;
    try {
      ok = (await fetch("/api/flags/duplicate/cancel", { method: "POST" })).ok;
    } catch (error) {
      console.error(error);
    }
    if (!ok && this.sending) {
      this.cancelling = false;
      this.update();
    }
  }
}
