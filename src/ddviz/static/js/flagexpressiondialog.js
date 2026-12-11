// The flags by expression (docs/spec.md, "式のフラグ"): the dialog where a
// name and one polars expression are written, checked as they are typed (`POST
// /api/flags/check`) and made (`POST /api/flags/expression`), and Ctrl+Shift+J,
// which opens it. The page (app.js) wires it to `Data → Flag by
// expression…` of the window's menu (titlebar.js). The same dialog, made
// with `transform`, transforms a column (docs/spec.md, "列の置き換え"): no
// name, the expression checked (`POST /api/transforms/check`) and applied
// (`POST /api/transforms`) to the column it opened for.
import { BracketLayer } from "./brackets.js";
import { attachIndent } from "./codeindent.js";
import { FlagHelp } from "./flaghelp.js";
import { sendFlag } from "./flagsend.js";
import { errorText } from "./notice.js";
import { keyTaken } from "./undo.js";

// How long typing pauses before the expression is checked.
const CHECK_WAIT_MS = 300;
const CHECKING = "確かめています…";
const SVG = "http://www.w3.org/2000/svg";

// Returns the mark of an expression with nothing wrong: a white check in a
// green circle, read as `問題ありません`.
function okMark() {
  const mark = document.createElementNS(SVG, "svg");
  mark.setAttribute("class", "flag-expression-ok");
  mark.setAttribute("viewBox", "0 0 16 16");
  mark.setAttribute("role", "img");
  mark.setAttribute("aria-label", "問題ありません");
  const circle = document.createElementNS(SVG, "circle");
  Object.entries({ cx: 8, cy: 8, r: 8 }).forEach(([key, value]) => circle.setAttribute(key, value));
  const check = document.createElementNS(SVG, "path");
  check.setAttribute("d", "M4.5 8.3 7 10.8 11.6 5.6");
  mark.append(circle, check);
  return mark;
}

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

// The dialog of a flag by expression, or with `transform` of a column
// transformed: its name (none to transform), and the expression without
// `.alias`, where Tab indents and the brackets are matched (codeindent.js,
// brackets.js); an expression with nothing wrong is marked with a check, and
// the ? button by the title lists what may be written (flaghelp.js).
// `created(name)` is called once the server made it (transformed: the
// column's name), after the dialog closed; `answered()` once Create is
// answered, made or not (its parts are written under the overlay of a
// conversion, which no plot result takes away). The expression and the name
// are checked once typing paused; while they are wrong or unchecked, or the
// expression is blank, Create is off. Its
// place is selected in the field only when what is wrong is clicked: an
// answer never moves the caret while it is typed. A
// refusal of Create tells the server's reason, and the dialog stays open;
// Escape and Cancel close it without making one, but not while Create
// waits: its answer would be dropped with the flag made (PR #406 review).
export class FlagExpressionDialog {
  constructor(dialog, { created, answered = () => {}, toasts = null, transform = false }) {
    this.dialog = dialog;
    this.created = created;
    this.answered = answered;
    this.toasts = toasts;
    this.transform = transform;
    // The column transformed, while open to transform one.
    this.column = null;
    // Raised at each change of the text, open and close: an older answer
    // is dropped.
    this.generation = 0;
    this.timer = null;
    this.ok = false;
    // Where the expression is wrong (`{start, end}` of the check), or null.
    this.place = null;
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

  // Fills the dialog: the field of the name, that of the expression, what
  // is wrong, the server's refusal and the buttons.
  build() {
    const make = (tag, className, text = "") => Object.assign(document.createElement(tag), { className, textContent: text });
    this.dialog.classList.add("join-dialog", "flag-expression-dialog");
    if (this.transform) this.dialog.classList.add("transform-dialog");
    const title = make("h2", "join-title", "Flag by expression");
    this.title = title;
    this.help = new FlagHelp();
    const head = make("div", "flag-expression-head");
    head.append(title, this.help.button);
    this.name = make("input", "flag-expression-name");
    Object.assign(this.name, { type: "text", spellcheck: false, placeholder: "heat" });
    this.name.setAttribute("aria-label", "列名");
    const nameRow = make("label", "flag-row", "Name");
    nameRow.append(this.name);
    this.field = make("textarea", "flag-expression-text");
    Object.assign(this.field, { rows: 6, wrap: "off", spellcheck: false });
    this.field.setAttribute("aria-label", "式");
    this.field.placeholder = 'pl.when(pl.col("a") > 10)\n    .then(pl.lit("hot"))\n    .otherwise(pl.lit("cold"))';
    attachIndent(this.field);
    this.brackets = new BracketLayer(this.field);
    this.problem = make("div", "flag-expression-problem");
    this.error = make("div", "join-error flag-error");
    this.createButton = make("button", "primary flag-create", this.transform ? "Apply" : "Create");
    this.createButton.type = "button";
    this.cancelButton = make("button", "flag-cancel", "Cancel");
    this.cancelButton.type = "button";
    const buttons = make("div", "join-buttons");
    buttons.append(this.createButton, this.cancelButton);
    const fields = this.transform ? [] : [nameRow];
    this.dialog.replaceChildren(head, ...fields, this.brackets.mount(), this.problem, this.error, this.help.panel, buttons);
    this.name.addEventListener("input", () => this.typed());
    this.field.addEventListener("input", () => this.typed());
    this.problem.addEventListener("click", () => this.select());
    // Ctrl+Enter makes the flag from either field; Enter, from the name's
    // only (in the expression's it breaks the line).
    this.dialog.addEventListener("keydown", (event) => {
      if (event.key !== "Enter" || event.shiftKey || event.altKey || event.metaKey || event.isComposing) return;
      if (event.target !== this.name && !(event.target === this.field && event.ctrlKey)) return;
      event.preventDefault();
      this.create();
    });
    this.createButton.addEventListener("click", () => this.create());
    this.cancelButton.addEventListener("click", () => this.dialog.close());
  }

  // Opens the dialog with empty fields, the name's focused, and the list of
  // what may be written closed. To transform the column `column` (`{name}`):
  // titled `Transform "<name>"`, the expression `pl.col("<name>")` focused
  // and checked soon.
  open(column = null) {
    this.column = column?.name ?? null;
    if (this.transform) this.title.textContent = `Transform "${this.column}"`;
    this.name.value = "";
    this.field.value = this.transform ? `pl.col(${JSON.stringify(this.column)})` : "";
    this.name.disabled = false;
    this.field.disabled = false;
    this.error.textContent = "";
    this.help.reset();
    this.typed();
    this.dialog.showModal();
    this.toasts?.over(this.dialog);
    (this.transform ? this.field : this.name).focus();
  }

  // The path and the JSON body of the check (`checking`) or of Create.
  request(checking) {
    if (this.transform) {
      const body = JSON.stringify({ column: this.column, expr: this.field.value });
      return [checking ? "/api/transforms/check" : "/api/transforms", body];
    }
    const body = JSON.stringify({ expr: this.field.value, name: this.name.value });
    return [checking ? "/api/flags/check" : "/api/flags/expression", body];
  }

  // After the expression or the name changed: Create is off until the
  // check answers; the check is asked once typing paused, unless the
  // expression is blank.
  typed() {
    this.generation++;
    this.ok = false;
    this.showPlace(null);
    this.problem.textContent = "";
    this.problem.classList.remove("checking");
    this.brackets.refresh();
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

  // Asks whether the expression and the name can make a flag (`確かめています…` in the
  // hint's color meanwhile); shows what is wrong, its place kept for
  // `select`.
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
      const [path, body] = this.request(true);
      const response = await fetch(path, { method: "POST", headers: { "Content-Type": "application/json" }, body });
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
    if (found.ok) this.problem.replaceChildren(okMark());
    else this.problem.textContent = problemText(found);
    this.showPlace(!found.ok && found.start && found.end ? { start: found.start, end: found.end } : null);
    this.update();
  }

  // Keeps where the expression is wrong; what is wrong is clickable while
  // there is one.
  showPlace(place) {
    this.place = place;
    this.problem.classList.toggle("placed", place !== null);
    this.problem.title = place ? "クリックで式の該当箇所を選択" : "";
  }

  // Selects where the expression is wrong in the field, focused.
  select() {
    if (!this.place) return;
    const text = this.field.value;
    this.field.focus();
    this.field.setSelectionRange(textOffset(text, this.place.start), textOffset(text, this.place.end));
  }

  // Makes the flag; closes the dialog and calls `created` once made.
  async create() {
    if (this.sending || !this.ok) return;
    const mine = ++this.generation;
    this.sending = true;
    this.name.disabled = true;
    this.field.disabled = true;
    this.update();
    this.error.textContent = "";
    const [path, body] = this.request(false);
    const column = this.column;
    try {
      await sendFlag({
        dialog: this.dialog,
        path,
        body,
        error: this.error,
        isCurrent: () => mine === this.generation,
        made: async (response) => (this.transform ? column : (await response.json()).name),
        created: (made) => this.created(made),
      });
    } finally {
      this.sending = false;
      this.answered();
      if (mine === this.generation) {
        this.name.disabled = false;
        this.field.disabled = false;
        this.update();
      }
    }
  }
}
