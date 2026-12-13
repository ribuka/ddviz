// The flags of the selected rows (docs/spec/flags.md, "範囲選択のフラグ"): the
// dialog that makes one from the rows a box selects (`POST
// /api/flags/selection`), or paints them over on one of its name, and why it
// cannot open now. The page (app.js) opens it from `Create flag from
// selection…` of the plot's menu (plotmenu.js) and from the `F` button of
// the selection table's bar (table.js).
import { labelsError } from "./flagdialog.js";
import { FlagDialogFrame } from "./flagdialogframe.js";

// The default values of the selected rows and of the others, and the
// placeholder of the name, the server's defaults
// (`ddviz.server.flags.SELECTION_LABELS`, `SELECTION_NAME`).
export const SELECTION_LABELS = ["selected", "unselected"];
export const SELECTION_NAME = "selection";
const [LABEL, BASE] = SELECTION_LABELS;
const BLANK_LABEL = "Enter the value labels";

// Returns why a flag of the selected rows cannot be made now, the reasons
// joined by `, `, or "" when it can: no selection; its layer being asked
// for, or not held by the server for the result drawn; no row selected (the
// save button's reason); a plot in flight; a conversion's overlay shown.
export function selectionFlagBlocked({ selected, gathering, rows, plotting, converting }) {
  const reasons = [];
  if (!selected) reasons.push("No selection");
  else if (gathering) reasons.push("Aggregating selected rows");
  else if (rows === 0) reasons.push("No selected rows");
  if (plotting) reasons.push("Plotting");
  if (converting) reasons.push("Converting");
  return reasons.join(", ");
}

// The dialog of a flag of the selected rows: the value of the selected rows,
// that of the others and the name, empty for the server's default. A name
// that is that of a flag of the selected rows, white space included
// (`flags()`, `/api/columns`' `flags` by name), paints over it: the dialog
// says so, Create becomes Merge, and the value of the others is that
// flag's, not editable; another name gives back the value typed. A blank
// value, or (making one) alike values, is told under the fields and turns
// the button off. Enter does what the button does; Escape and Cancel close
// without making one, but not while the answer is awaited. `created({name,
// merged})` is called once the server made or painted it, after the dialog
// closed; `answered()` once the button is answered, done or not (its parts
// are written under the overlay of a conversion). A refusal tells the
// server's reason, and the dialog stays open.
export class SelectionFlagDialog {
  constructor(dialog, { flags, created, answered = () => {}, toasts = null }) {
    this.dialog = dialog;
    this.flags = flags;
    this.created = created;
    this.answered = answered;
    this.toasts = toasts;
    this.frame = new FlagDialogFrame(dialog, { send: () => this.send(), update: () => this.update(), answered: () => this.answered() });
    this.button = this.frame.createButton;
    // The value of the others as typed, given back once the name no longer
    // paints over a flag.
    this.typedBase = BASE;
    this.build();
  }

  get isOpen() {
    return this.dialog.open;
  }

  // Fills the dialog: the fields, the notice of painting over, the error of
  // the values, the server's refusal and the buttons.
  build() {
    const { frame } = this;
    this.dialog.classList.add("join-dialog", "flag-dialog", "selection-flag-dialog");
    const title = frame.make("h2", "join-title", "Create flag from selection");
    const [label, labelRow] = frame.field("selection-flag-label", "Selected rows");
    const [base, baseRow] = frame.field("selection-flag-base", "Other rows");
    const [name, nameRow] = frame.field("selection-flag-name", "Name", SELECTION_NAME);
    Object.assign(this, { label, base, name });
    this.notice = frame.make("div", "selection-flag-merge");
    this.labelError = frame.make("div", "flag-label-error");
    this.error = frame.make("div", "join-error flag-error");
    this.dialog.replaceChildren(title, labelRow, baseRow, nameRow, this.notice, this.labelError, this.error, frame.buttons());
    label.addEventListener("input", () => this.update());
    base.addEventListener("input", () => {
      this.typedBase = base.value;
      this.update();
    });
    name.addEventListener("input", () => this.update());
  }

  // Opens the dialog with the default values and no name, the first field
  // focused.
  open() {
    this.label.value = LABEL;
    this.typedBase = BASE;
    this.name.value = "";
    this.error.textContent = "";
    this.update();
    this.dialog.showModal();
    this.toasts?.over(this.dialog);
    this.label.focus();
  }

  // The flag of the selected rows the name paints over (`{base, labels}`),
  // or null for a new one.
  painted() {
    const flag = Object.hasOwn(this.flags(), this.name.value) ? this.flags()[this.name.value] : null;
    return flag?.kind === "selection" ? flag : null;
  }

  // Returns the error of the values, or null when they can be sent.
  valuesError(painted) {
    if (painted) return this.label.value.trim() ? null : BLANK_LABEL;
    return labelsError([this.label.value, this.base.value]);
  }

  // Shows whether the name paints over a flag, and the error of the values;
  // the button is off while there is one or the answer is awaited.
  update() {
    const painted = this.painted();
    const { sending } = this.frame;
    this.base.disabled = sending || painted !== null;
    this.base.value = painted ? painted.base : this.typedBase;
    this.notice.textContent = painted ? `Paints over ${this.name.value}` : "";
    this.button.textContent = painted ? "Merge" : "Create";
    const error = this.valuesError(painted);
    this.labelError.textContent = error ?? "";
    this.label.disabled = sending;
    this.name.disabled = sending;
    this.frame.updateButtons(error !== null);
  }

  // Returns the body of `POST /api/flags/selection`: the values as typed
  // (`base` null when painting over), and the name, null when blank.
  body() {
    const painted = this.painted();
    return {
      label: this.label.value,
      base: painted ? null : this.base.value,
      name: this.name.value.trim() ? this.name.value : null,
    };
  }

  // Makes the flag or paints it over; closes the dialog and calls `created`
  // once done.
  async send() {
    if (this.frame.sending || this.valuesError(this.painted()) !== null) return;
    const body = this.body();
    this.error.textContent = "";
    await this.frame.send({
      path: "/api/flags/selection",
      body: JSON.stringify(body),
      error: this.error,
      made: (response) => response.json(),
      created: (made) => this.created(made),
    });
  }
}
