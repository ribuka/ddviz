// The flags of a card of the local filter (docs/spec/flags.md, "フィルタのカードの
// フラグ"; Issue #680): the dialog that makes one from the condition of a
// card (`POST /api/flags/filter`), and why a card cannot make one now. The
// filter pane (filters.js) opens it from `Create flag…` of a card's "…"
// menu.
import { labelsError } from "./flagdialog.js";
import { sendFlag } from "./flagsend.js";
import { filterFlagName } from "./flagtexts.js";
import { plainEnter } from "./keys.js";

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
    // Raised at each open and close: an older answer is dropped.
    this.generation = 0;
    this.sending = false;
    this.build();
    dialog.addEventListener("close", () => {
      this.generation++;
    });
    dialog.addEventListener("cancel", (event) => {
      if (this.sending) event.preventDefault();
    });
  }

  get isOpen() {
    return this.dialog.open;
  }

  // Fills the dialog: the fields, the error of the values, the server's
  // refusal and the buttons.
  build() {
    const make = (tag, className, text = "") => Object.assign(document.createElement(tag), { className, textContent: text });
    this.dialog.classList.add("join-dialog", "flag-dialog", "filter-flag-dialog");
    const title = make("h2", "join-title", "Create flag from filter");
    const field = (className, label) => {
      const input = Object.assign(make("input", className), { type: "text", spellcheck: false });
      input.setAttribute("aria-label", label);
      const row = make("label", "flag-row", label);
      row.append(input);
      return [input, row];
    };
    const [held, heldRow] = field("filter-flag-held", "Matching rows");
    const [other, otherRow] = field("filter-flag-other", "Other rows");
    const [name, nameRow] = field("filter-flag-name", "Name");
    Object.assign(this, { held, other, name });
    this.labelError = make("div", "flag-label-error");
    this.error = make("div", "join-error flag-error");
    this.button = make("button", "primary flag-create", "Create");
    this.button.type = "button";
    this.cancelButton = make("button", "flag-cancel", "Cancel");
    this.cancelButton.type = "button";
    const buttons = make("div", "join-buttons");
    buttons.append(this.button, this.cancelButton);
    this.dialog.replaceChildren(title, heldRow, otherRow, nameRow, this.labelError, this.error, buttons);
    for (const input of [held, other, name]) input.addEventListener("input", () => this.update());
    this.dialog.addEventListener("keydown", (event) => {
      if (!plainEnter(event) || event.target.tagName === "BUTTON") return;
      event.preventDefault();
      this.send();
    });
    this.button.addEventListener("click", () => this.send());
    this.cancelButton.addEventListener("click", () => this.dialog.close());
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
    for (const input of [this.held, this.other, this.name]) input.disabled = this.sending;
    this.button.disabled = this.sending || error !== null;
    this.cancelButton.disabled = this.sending;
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
    if (this.sending || this.valuesError() !== null) return;
    const mine = ++this.generation;
    const body = this.body();
    this.sending = true;
    this.error.textContent = "";
    this.update();
    try {
      await sendFlag({
        dialog: this.dialog,
        path: "/api/flags/filter",
        body: JSON.stringify(body),
        error: this.error,
        isCurrent: () => mine === this.generation,
        made: async (response) => (await response.json()).name,
        created: (name) => this.created(name),
      });
    } finally {
      this.sending = false;
      if (mine === this.generation) this.update();
    }
  }
}
