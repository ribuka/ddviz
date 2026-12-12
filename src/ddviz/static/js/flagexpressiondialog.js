// The flags by expression (docs/spec/flags.md, "式のフラグ"): the dialog where a
// name and one polars expression are written, checked as they are typed (`POST
// /api/flags/check`) and made (`POST /api/flags/expression`), and Ctrl+Shift+J,
// which opens it. The page (app.js) wires it to `Data → Flag by
// expression…` of the window's menu (titlebar.js). The same dialog, made
// with the mode `TRANSFORM`, transforms a column (docs/spec/flags.md, "列の置き換え"): no
// name, the expression checked (`POST /api/transforms/check`) and applied
// (`POST /api/transforms`) to the column it opened for. With the mode
// `FILTER`, it writes the expression of a filter of the rows (docs/spec/filters.md,
// "ローカルフィルタ", Issue #633): checked (`POST /api/filters/check`), and
// given to the filter pane, which makes nothing on the server.
import { BracketLayer } from "./brackets.js";
import { attachIndent } from "./codeindent.js";
import { FlagHelp } from "./flaghelp.js";
import { sendFlag } from "./flagsend.js";
import { errorText } from "./notice.js";
import { keyTaken } from "./undo.js";

// How long typing pauses before the expression is checked.
const CHECK_WAIT_MS = 300;
const CHECKING = "Checking…";
const SVG = "http://www.w3.org/2000/svg";

// Returns the mark of an expression with nothing wrong: a white check in a
// green circle, read as `No problems`.
function okMark() {
  const mark = document.createElementNS(SVG, "svg");
  mark.setAttribute("class", "flag-expression-ok");
  mark.setAttribute("viewBox", "0 0 16 16");
  mark.setAttribute("role", "img");
  mark.setAttribute("aria-label", "No problems");
  const circle = document.createElementNS(SVG, "circle");
  Object.entries({ cx: 8, cy: 8, r: 8 }).forEach(([key, value]) => circle.setAttribute(key, value));
  const check = document.createElementNS(SVG, "path");
  check.setAttribute("d", "M4.5 8.3 7 10.8 11.6 5.6");
  mark.append(circle, check);
  return mark;
}

// Returns the text of what is wrong with an expression, `found` of
// `/api/flags/check` (`{message, start}`): `Line <line>, column <column + 1>:
// <message>`, or the message alone without a place.
export function problemText({ message, start }) {
  return start ? `Line ${start.line}, column ${start.column + 1}: ${message}` : message;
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

// The example in an empty field of the expression of a column.
const VALUES_EXAMPLE = 'pl.when(pl.col("a") > 10)\n    .then(pl.lit("hot"))\n    .otherwise(pl.lit("cold"))';

// What the dialog makes, which its `mode` tells: the title it opens with
// for its target (`open`), whether it has the field of the name, the
// expression it opens with and the example in its empty field, the text of
// Create, the path and the body of the check (`checking`) and of Create, and
// what Create gives `created` from the server's answer (`made(response,
// {target, expr})`, which throws what to tell for a refusal).
//
// A flag by expression: named, made by the server; `created` gets its name.
export const FLAG = {
  className: null,
  title: () => "Flag by expression",
  named: true,
  text: () => "",
  placeholder: VALUES_EXAMPLE,
  createText: () => "Create",
  request: (checking, { expr, name }) => [checking ? "/api/flags/check" : "/api/flags/expression", { expr, name }],
  made: async (response) => (await response.json()).name,
};

// A column transformed: the target is its column (`{name}`), whose
// expression is the column itself; `created` gets the column's name.
export const TRANSFORM = {
  className: "transform-dialog",
  title: (column) => `Transform "${column.name}"`,
  named: false,
  text: (column) => `pl.col(${JSON.stringify(column.name)})`,
  placeholder: VALUES_EXAMPLE,
  createText: () => "Apply",
  request: (checking, { expr, target }) => [checking ? "/api/transforms/check" : "/api/transforms", { column: target.name, expr }],
  made: async (response, { target }) => target.name,
};

// A filter of the rows by an expression: the target is the card edited
// (`{expr}`), none for a new one. Create checks the expression again, as
// typing does, and nothing is made on the server: `created` gets `{card,
// expr, columns}`, `card` the target and `columns` those it reads.
export const FILTER = {
  className: "filter-expression-dialog",
  title: (card) => (card ? "Edit expression filter" : "Filter by expression"),
  named: false,
  text: (card) => card?.expr ?? "",
  placeholder: '(pl.col("a") > pl.col("b")) | pl.col("c").is_null()',
  createText: (card) => (card ? "Apply" : "Add"),
  request: (checking, { expr }) => ["/api/filters/check", { expr }],
  made: async (response, { target, expr }) => {
    const found = await response.json();
    if (!found.ok) throw new Error(problemText(found));
    return { card: target, expr, columns: found.columns };
  },
};

// The dialog of a flag by expression, or of another `mode`: its name (none
// to transform), and the expression without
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
  constructor(dialog, { created, answered = () => {}, toasts = null, mode = FLAG }) {
    this.dialog = dialog;
    this.created = created;
    this.answered = answered;
    this.toasts = toasts;
    this.mode = mode;
    // What the dialog opened for (`open`): the column transformed.
    this.target = null;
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
    if (this.mode.className) this.dialog.classList.add(this.mode.className);
    const title = make("h2", "join-title", "Flag by expression");
    this.title = title;
    this.help = new FlagHelp();
    const head = make("div", "flag-expression-head");
    head.append(title, this.help.button);
    this.name = make("input", "flag-expression-name");
    Object.assign(this.name, { type: "text", spellcheck: false, placeholder: "heat" });
    this.name.setAttribute("aria-label", "Column name");
    const nameRow = make("label", "flag-row", "Name");
    nameRow.append(this.name);
    this.field = make("textarea", "flag-expression-text");
    Object.assign(this.field, { rows: 6, wrap: "off", spellcheck: false });
    this.field.setAttribute("aria-label", "Expression");
    this.field.placeholder = this.mode.placeholder;
    attachIndent(this.field);
    this.brackets = new BracketLayer(this.field);
    this.problem = make("div", "flag-expression-problem");
    this.error = make("div", "join-error flag-error");
    this.createButton = make("button", "primary flag-create", "Create");
    this.createButton.type = "button";
    this.cancelButton = make("button", "flag-cancel", "Cancel");
    this.cancelButton.type = "button";
    const buttons = make("div", "join-buttons");
    buttons.append(this.createButton, this.cancelButton);
    const fields = this.mode.named ? [nameRow] : [];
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

  // Opens the dialog for `target` (the mode's: none for a flag), titled and
  // with the expression of its mode, the name empty, and the list of what
  // may be written closed. The name is focused, or without one the
  // expression, checked soon when it is not blank: to transform the column
  // `{name}`, titled `Transform "<name>"` with the expression
  // `pl.col("<name>")`.
  open(target = null) {
    this.target = target;
    this.title.textContent = this.mode.title(target);
    this.createButton.textContent = this.mode.createText(target);
    this.name.value = "";
    this.field.value = this.mode.text(target);
    this.name.disabled = false;
    this.field.disabled = false;
    this.error.textContent = "";
    this.help.reset();
    this.typed();
    this.dialog.showModal();
    this.toasts?.over(this.dialog);
    (this.mode.named ? this.name : this.field).focus();
  }

  // The path and the JSON body of the check (`checking`) or of Create.
  request(checking) {
    const [path, body] = this.mode.request(checking, { expr: this.field.value, name: this.name.value, target: this.target });
    return [path, JSON.stringify(body)];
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

  // Asks whether the expression and the name can make a flag (`Checking…` in the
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
    this.problem.title = place ? "Click to select the place in the expression" : "";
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
    const target = this.target;
    const expr = this.field.value;
    try {
      await sendFlag({
        dialog: this.dialog,
        path,
        body,
        error: this.error,
        isCurrent: () => mine === this.generation,
        made: (response) => this.mode.made(response, { target, expr }),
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
