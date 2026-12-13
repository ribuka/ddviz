// The flags of a card of the local filter (docs/spec/flags.md, "フィルタのカードの
// フラグ"; Issue #680): the dialog that makes one from the condition of a
// card (`POST /api/flags/filter`), and why a card cannot make one now. The
// filter pane (filters.js) opens it from `Create flag…` of a card's "…"
// menu.
import { labelsError } from "./flagdialog.js";
import { FlagDialogFrame } from "./flagdialogframe.js";
import { filterFlagName } from "./flagtexts.js";

// The default values of the rows the condition keeps and of the others, the
// server's (`ddviz.server.flags.FILTER_LABELS`).
export const FILTER_LABELS = ["True", "False"];

// Returns why the card of a filter cannot make a flag now, the reasons
// joined by `, `, or "" when it can: a card of a flag column, or of an
// expression reading one (`columns` are those it reads, `flags` the flag
// columns by name, `/api/columns`' `flags`); a card without a condition
// (not `active`); a conversion's overlay shown.
export function filterFlagBlocked({ expression, columns, active, flags, converting }) {
  const reasons = [];
  if (columns.some((column) => Object.hasOwn(flags, column))) {
    reasons.push(expression ? "Not for expressions reading flag columns" : "Not for flag columns");
  }
  if (!active) reasons.push("No condition");
  if (converting) reasons.push("Converting");
  return reasons.join(", ");
}

// The dialog of a flag of a card of the local filter: the value of the rows
// the card's condition keeps, that of the others and the name, empty for
// the default one (`filterFlagName`, the placeholder). Blank or alike values
// are told under the fields and turn the button off. Enter does what the
// button does; Escape and Cancel close without making one, but not while
// the answer is awaited. `created(name)` is called once the server made it,
// after the dialog closed. A refusal tells the server's reason, and the
// dialog stays open.
export class FilterFlagDialog {
  constructor(dialog, { created, toasts = null }) {
    this.dialog = dialog;
    this.created = created;
    this.toasts = toasts;
    // The condition of the card the dialog is open for.
    this.condition = null;
    this.frame = new FlagDialogFrame(dialog, { send: () => this.send(), update: () => this.update() });
    this.button = this.frame.createButton;
    this.build();
  }

  get isOpen() {
    return this.dialog.open;
  }

  // Fills the dialog: the fields, the error of the values, the server's
  // refusal and the buttons.
  build() {
    const { frame } = this;
    this.dialog.classList.add("join-dialog", "flag-dialog", "filter-flag-dialog");
    const title = frame.make("h2", "join-title", "Create flag from filter");
    const [held, heldRow] = frame.field("filter-flag-held", "Matching rows");
    const [other, otherRow] = frame.field("filter-flag-other", "Other rows");
    const [name, nameRow] = frame.field("filter-flag-name", "Name");
    Object.assign(this, { held, other, name });
    this.labelError = frame.make("div", "flag-label-error");
    this.error = frame.make("div", "join-error flag-error");
    this.dialog.replaceChildren(title, heldRow, otherRow, nameRow, this.labelError, this.error, frame.buttons());
    for (const input of [held, other, name]) input.addEventListener("input", () => this.update());
  }

  // Opens the dialog for a card's `condition` (as the page sends it) on a
  // column of the temporal kind `temporal` (null for another): the default
  // values, no name and its default name as the placeholder, the first
  // field focused.
  open(condition, temporal = null) {
    this.condition = condition;
    [this.held.value, this.other.value] = FILTER_LABELS;
    this.name.value = "";
    this.name.placeholder = filterFlagName(condition, temporal);
    this.error.textContent = "";
    this.update();
    this.dialog.showModal();
    this.toasts?.over(this.dialog);
    this.held.focus();
  }

  // Returns the error of the values, or null when they can be sent.
  valuesError() {
    return labelsError([this.held.value, this.other.value]);
  }

  // Shows the error of the values; the button is off while there is one
  // or the answer is awaited.
  update() {
    const error = this.valuesError();
    this.labelError.textContent = error ?? "";
    for (const input of [this.held, this.other, this.name]) input.disabled = this.frame.sending;
    this.frame.updateButtons(error !== null);
  }

  // Returns the body of `POST /api/flags/filter`: the card's condition, the
  // values as typed, and the name, null when blank.
  body() {
    return {
      filter: this.condition,
      labels: [this.held.value, this.other.value],
      name: this.name.value.trim() ? this.name.value : null,
    };
  }

  // Makes the flag; closes the dialog and calls `created` once done.
  async send() {
    if (this.frame.sending || this.valuesError() !== null) return;
    const body = this.body();
    this.error.textContent = "";
    await this.frame.send({
      path: "/api/flags/filter",
      body: JSON.stringify(body),
      error: this.error,
      made: async (response) => (await response.json()).name,
      created: (name) => this.created(name),
    });
  }
}
