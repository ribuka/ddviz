// The flag columns (docs/spec/flags.md, "フラグ列", the frame of the dialogs):
// the frame the dialogs that make a flag share (flagdialog.js,
// flagexpressiondialog.js, selectionflagdialog.js, filterflagdialog.js): the
// generation that drops an older answer, Escape kept from closing while the
// answer is awaited, Enter, the row of Create and Cancel, the elements and
// fields, and the steps around `sendFlag`. Each dialog keeps its fields,
// their check, the body it sends and what it does with the answer.
import { sendFlag } from "./flagsend.js";
import { plainEnter } from "./keys.js";

// Whether the key `event` sends the flag by default: an Enter (`plainEnter`)
// not on a button.
function plainEnterOffButtons(event) {
  return plainEnter(event) && event.target.tagName !== "BUTTON";
}

// The frame of a flag's modal `dialog`. `send()` is the dialog's own
// sending (checks its fields, then calls the frame's `send`), which Enter
// (`enter(event)` true; by default `plainEnter` not on a button) and Create
// call; `update()` shows the dialog's state again, called once sending
// starts and once the answer comes while it is current; `answered()` is
// called once each answer comes, current or not. `generation` is raised at
// each close and each send (a dialog may raise it too): an answer after it
// changed is dropped. While `sending`, Escape does not close the dialog.
export class FlagDialogFrame {
  constructor(dialog, { send, update, answered = () => {}, enter = plainEnterOffButtons }) {
    this.dialog = dialog;
    this.update = update;
    this.answered = answered;
    this.generation = 0;
    this.sending = false;
    this.createButton = this.make("button", "primary flag-create", "Create");
    this.createButton.type = "button";
    this.cancelButton = this.make("button", "flag-cancel", "Cancel");
    this.cancelButton.type = "button";
    this.createButton.addEventListener("click", () => send());
    this.cancelButton.addEventListener("click", () => dialog.close());
    dialog.addEventListener("close", () => {
      this.generation++;
    });
    dialog.addEventListener("cancel", (event) => {
      if (this.sending) event.preventDefault();
    });
    dialog.addEventListener("keydown", (event) => {
      if (!enter(event)) return;
      event.preventDefault();
      send();
    });
  }

  // Returns a new element `tag` of the class `className` with the text
  // `text`.
  make(tag, className, text = "") {
    return Object.assign(document.createElement(tag), { className, textContent: text });
  }

  // Returns `[input, row]`: a text field of the class `className`, read as
  // `label`, without spell checking, showing `placeholder` when empty, and
  // its row `label.flag-row` titled `label`.
  field(className, label, placeholder = "") {
    const input = Object.assign(this.make("input", className), { type: "text", spellcheck: false, placeholder });
    input.setAttribute("aria-label", label);
    const row = this.make("label", "flag-row", label);
    row.append(input);
    return [input, row];
  }

  // Returns the row of the buttons, Create and Cancel.
  buttons() {
    const row = this.make("div", "join-buttons");
    row.append(this.createButton, this.cancelButton);
    return row;
  }

  // Turns the buttons off while the answer is awaited, and Create also
  // while `off`.
  updateButtons(off) {
    this.createButton.disabled = this.sending || off;
    this.cancelButton.disabled = this.sending;
  }

  // POSTs `body` to `path` with `sendFlag` (`error`, `made` and `created` as
  // it takes them) as the current generation, sending meanwhile; once
  // answered, calls `answered()`, and `update()` unless the generation
  // changed. Returns nothing.
  async send({ path, body, error, made, created }) {
    const mine = ++this.generation;
    this.sending = true;
    this.update();
    try {
      await sendFlag({ dialog: this.dialog, path, body, error, isCurrent: () => mine === this.generation, made, created });
    } finally {
      this.sending = false;
      this.answered();
      if (mine === this.generation) this.update();
    }
  }
}
