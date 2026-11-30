// The flags by expression (docs/spec.md, "式のフラグ"): the dialog where one
// polars expression is written, checked as it is typed (`POST
// /api/flags/check`) and made (`POST /api/flags/expression`), and Ctrl+Shift+J,
// which opens it. The page (app.js) wires it to `Data → Flag by
// expression…` of the window's menu (titlebar.js).
import { errorText } from "./notice.js";
import { keyTaken } from "./undo.js";

// How long typing pauses before the expression is checked.
const CHECK_WAIT_MS = 300;
const CHECKING = "確かめています…";

// Returns the text of what is wrong with an expression, `found` of
// `/api/flags/check` (`{message, start}`): `<line> 行 <column + 1>
// 文字目：<message>`, or the message alone without a place.
export function problemText({ message, start }) {
  return start ? `${start.line} 行 ${start.column + 1} 文字目：${message}` : message;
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

// Listens to Ctrl+Shift+J, in the window and in a browser, unless
// `keyTaken` (as undo's keys) or with Alt or Meta: calls `open` when
// `canOpen()`. The browser's own Ctrl+Shift+J (its console) never opens.
export function attachFlagExpressionKey(canOpen, open) {
  document.addEventListener("keydown", (event) => {
    if (!event.ctrlKey || !event.shiftKey || event.altKey || event.metaKey || event.isComposing) return;
    if (event.key.toLowerCase() !== "j" || keyTaken(event)) return;
    event.preventDefault();
    if (canOpen()) open();
  });
}

// The dialog of a flag by expression. `created(name)` is called once the
// server made it, after the dialog closed; `answered()` once Create is
// answered, made or not (its parts are written under the overlay of a
// conversion, which no plot result takes away). The expression is checked once
// typing paused; while it is wrong, unchecked or blank, Create is off. A
// refusal of Create tells the server's reason, and the dialog stays open;
// Escape and Cancel close it without making one, but not while Create
// waits: its answer would be dropped with the flag made (PR #406 review).
export class FlagExpressionDialog {
  constructor(dialog, { created, answered = () => {}, toasts = null }) {
    this.dialog = dialog;
    this.created = created;
    this.answered = answered;
    this.toasts = toasts;
    // Raised at each change of the text, open and close: an older answer
    // is dropped.
    this.generation = 0;
    this.timer = null;
    this.ok = false;
    this.sending = false;
    this.build();
    dialog.addEventListener("close", () => {
      this.generation++;
      clearTimeout(this.timer);
    });
    dialog.addEventListener("cancel", (event) => {
      if (this.sending) event.preventDefault();
    });
  }

  get isOpen() {
    return this.dialog.open;
  }

  // Fills the dialog: the field of the expression, what is wrong, the
  // server's refusal and the buttons.
  build() {
    const make = (tag, className, text = "") => Object.assign(document.createElement(tag), { className, textContent: text });
    this.dialog.classList.add("join-dialog", "flag-expression-dialog");
    const title = make("h2", "join-title", "Flag by expression");
    this.field = make("textarea", "flag-expression-text");
    Object.assign(this.field, { rows: 6, wrap: "off", spellcheck: false });
    this.field.setAttribute("aria-label", "式");
    this.field.placeholder = 'pl.when(pl.col("a") > 10)\n  .then(pl.lit("hot"))\n  .otherwise(pl.lit("cold"))\n  .alias("heat")';
    this.problem = make("div", "flag-expression-problem");
    this.error = make("div", "join-error flag-error");
    this.createButton = make("button", "primary flag-create", "Create");
    this.createButton.type = "button";
    this.cancelButton = make("button", "flag-cancel", "Cancel");
    this.cancelButton.type = "button";
    const buttons = make("div", "join-buttons");
    buttons.append(this.createButton, this.cancelButton);
    this.dialog.replaceChildren(title, this.field, this.problem, this.error, buttons);
    this.field.addEventListener("input", () => this.typed());
    this.field.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" || !event.ctrlKey || event.shiftKey || event.altKey || event.metaKey || event.isComposing) return;
      event.preventDefault();
      this.create();
    });
    this.createButton.addEventListener("click", () => this.create());
    this.cancelButton.addEventListener("click", () => this.dialog.close());
  }

  // Opens the dialog with an empty field.
  open() {
    this.field.value = "";
    this.field.disabled = false;
    this.error.textContent = "";
    this.typed();
    this.dialog.showModal();
    this.toasts?.over(this.dialog);
    this.field.focus();
  }

  // After the text changed: Create is off until the check answers; the
  // check is asked once typing paused.
  typed() {
    this.generation++;
    this.ok = false;
    this.problem.textContent = "";
    this.problem.classList.remove("checking");
    this.update();
    clearTimeout(this.timer);
    if (!this.field.value.trim()) return;
    const generation = this.generation;
    this.timer = setTimeout(() => this.check(generation), CHECK_WAIT_MS);
  }

  update() {
    this.createButton.disabled = this.sending || !this.ok;
    this.cancelButton.disabled = this.sending;
  }

  // Asks whether the expression can make a flag (`確かめています…` in the
  // hint's color meanwhile); shows what is wrong and selects where, keeping
  // the focus in the field.
  async check(generation) {
    try {
      await this.ask(generation);
    } finally {
      if (generation === this.generation) this.problem.classList.remove("checking");
    }
  }

  async ask(generation) {
    this.problem.textContent = CHECKING;
    this.problem.classList.add("checking");
    let found;
    try {
      const response = await fetch("/api/flags/check", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expr: this.field.value }),
      });
      if (generation !== this.generation) return;
      if (!response.ok) {
        this.problem.textContent = errorText(await response.text(), response.status);
        return;
      }
      found = await response.json();
    } catch (error) {
      if (generation === this.generation) this.problem.textContent = error.message;
      return;
    }
    if (generation !== this.generation) return;
    this.ok = found.ok;
    this.problem.textContent = found.ok ? "" : problemText(found);
    if (!found.ok && found.start && found.end) {
      const text = this.field.value;
      this.field.setSelectionRange(textOffset(text, found.start), textOffset(text, found.end));
    }
    this.update();
  }

  // Makes the flag; closes the dialog and calls `created` once made.
  async create() {
    if (this.sending || !this.ok) return;
    const mine = ++this.generation;
    this.sending = true;
    this.field.disabled = true;
    this.update();
    this.error.textContent = "";
    try {
      const response = await fetch("/api/flags/expression", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ expr: this.field.value }),
      });
      if (mine !== this.generation) return;
      if (!response.ok) {
        this.error.textContent = errorText(await response.text(), response.status);
        return;
      }
      const made = (await response.json()).name;
      this.dialog.close();
      await this.created(made);
    } catch (error) {
      if (mine === this.generation) this.error.textContent = error.message;
    } finally {
      this.sending = false;
      this.answered();
      if (mine === this.generation) {
        this.field.disabled = false;
        this.update();
      }
    }
  }
}
