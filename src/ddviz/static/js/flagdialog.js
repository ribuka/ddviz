// The flag columns (docs/spec.md, "フラグ列"): the dialog that makes one
// from a numeric column, an operator and a threshold (`POST /api/flags`),
// the confirmation of the removal of one the drawing settings use, and the
// names of the flag columns removed on this page, which the steps of undo
// and redo and the favorites applied are checked against. The page
// (app.js) opens the dialog from the column menu (columnmenu.js) and
// applies the settings.
import { reconcile, referencedColumns } from "./drawfile.js";
import { plainEnter } from "./keys.js";
import { errorText } from "./notice.js";

// The operators in the order of the dialog's choice, with their signs
// (`ddviz.shared.flags.OPS`); `ge` is the default.
export const OPERATORS = [
  ["gt", ">"],
  ["ge", ">="],
  ["lt", "<"],
  ["le", "<="],
];
const DEFAULT_OP = "ge";
const NOT_A_NUMBER = "数値を入れてください";
// How the server starts its refusal of a flag of the definition of another.
const SAME_FLAG = "同じフラグがあります：";

// Returns the digits of `text` with a decimal point put `point` digits from
// the start (left of the digits when negative, with zeros).
function placePoint(digits, point) {
  if (point <= 0) return `0.${"0".repeat(-point)}${digits}`;
  if (point >= digits.length) return digits + "0".repeat(point - digits.length);
  return `${digits.slice(0, point)}.${digits.slice(point)}`;
}

// Returns how the threshold `value` (a finite number) is written in a flag's
// name and values, as the server writes it (`ddviz.shared.flags.value_text`):
// Python's repr of a float, the shortest digits that read back as the
// number, in exponent form below 1e-4 and from 1e16 (`1e-05`, `1e+16`),
// without a trailing `.0` (`10`); -0 is `-0`.
export function flagValueText(value) {
  const sign = value < 0 || Object.is(value, -0) ? "-" : "";

  const [mantissa, power] = Math.abs(value).toExponential().split("e");
  const exponent = Number(power);
  const digits = mantissa.replace(".", "");
  if (exponent < -4 || exponent >= 16) {
    const size = String(Math.abs(exponent)).padStart(2, "0");
    return `${sign}${mantissa}e${exponent < 0 ? "-" : "+"}${size}`;
  }
  return sign + placePoint(digits, exponent + 1);
}

// Returns the body of `POST /api/flags` of the flag of `column` by `op` and
// `value`: -0 is sent as `-0.0`, which `JSON.stringify` would write as 0.
export function flagBody(column, op, value) {
  const number = Object.is(value, -0) ? "-0.0" : JSON.stringify(value);
  return `${JSON.stringify({ column, op }).slice(0, -1)},"value":${number}}`;
}

// Returns the name of the flag of `column` by `op` and `value` before a
// clash moves it (`ddviz.shared.flags.flag_name`); `<column>_<op>_` while
// the value cannot be read (null).
export function flagPreview(column, op, value) {
  return `${column}_${op}_${value === null ? "" : flagValueText(value)}`;
}

// Returns the threshold of the value field's `text` as the axis dialog reads
// a reference line's (`readNumber` of axisdialog.js): `{value}`, or
// `{error}` for text that is not a finite number.
export function readThreshold(text) {
  const trimmed = text.trim();
  const value = Number(trimmed);
  return trimmed !== "" && Number.isFinite(value) ? { value } : { error: NOT_A_NUMBER };
}

// The places of the drawing settings, in the order the confirmation names
// them, each with whether it refers to the column `name`.
const PLACES = [
  ["X", (s, name) => s.zones.encoding.x.includes(name)],
  ["Y", (s, name) => s.zones.encoding.y.includes(name)],
  ["Color", (s, name) => s.zones.encoding.color === name],
  ["Symbol", (s, name) => s.zones.encoding.symbol === name],
  ["GroupX", (s, name) => s.zones.encoding.col === name],
  ["GroupY", (s, name) => s.zones.encoding.row === name],
  ["Wrap", (s, name) => s.zones.encoding.wrap === name],
  ["Local filter", (s, name) => s.filters.some((card) => card.name === name)],
  ["軸の設定", (s, name) => axisColumns(s.axes).has(name)],
  ["凡例の設定", (s, name) => legendColumns(s.options).has(name)],
];

// Returns the columns of the axes' settings: the dialog's, the angles', the
// log and reversed ones and those keeping their levels.
function axisColumns(axes) {
  const names = new Set(axes.dialog.map(([column]) => column));
  for (const [key] of axes.angles) names.add(key.slice(key.indexOf(":") + 1));
  for (const axis of ["x", "y"]) for (const column of [...axes.logs[axis], ...axes.reversed[axis]]) names.add(column);
  for (const column of axes.keepLevels) names.add(column);
  return names;
}

// Returns the columns of the legend's settings: the sizes and the shapes of
// the symbol levels.
function legendColumns(options) {
  const names = new Set(options.levelSizes.map(([column]) => column));
  if (options.levelShapes) names.add(options.levelShapes.column);
  return names;
}

// Returns the places of the drawing settings `settings` that refer to the
// column `name` (`referencedColumns` of drawfile.js), in the order of the
// confirmation: empty when none does. A stashed role counts as its role.
export function flagPlaces(settings, name) {
  if (!referencedColumns(settings).includes(name)) return [];
  return PLACES.filter(([, refers]) => refers(settings, name)).map(([place]) => place);
}

// Returns the text of the confirmation of the removal of the flag column
// `name` the places `places` use.
export function deleteText(name, places) {
  return `${name} を削除します。使っている次の設定から外します：${places.join("、")}`;
}

// Returns `{settings, dropped}`: the drawing settings `settings` without the
// columns of `names` they refer to, taken out as `reconcile` takes out a
// column the data lacks; `dropped` those taken out, sorted.
export function withoutColumns(settings, names) {
  const gone = new Set(names);
  const referenced = referencedColumns(settings);
  const columns = Object.fromEntries(referenced.map((name) => [name, "kept"]));
  const kinds = Object.fromEntries(referenced.filter((name) => !gone.has(name)).map((name) => [name, "kept"]));
  return reconcile(settings, columns, kinds);
}

// Returns the toast of the flag columns removed, `dropped`, taken out of
// settings applied.
export function droppedFlagsText(dropped) {
  return `削除したフラグ列を外しました：${dropped.join(", ")}`;
}

// The names of the flag columns removed on this page: one made again under
// its name is forgotten.
export class DeletedFlags {
  #names = new Set();

  add(name) {
    this.#names.add(name);
  }

  forget(name) {
    this.#names.delete(name);
  }

  // Returns `{settings, dropped}`: `settings` without the columns removed
  // they refer to (`withoutColumns`); `dropped` empty when none.
  strip(settings) {
    const gone = referencedColumns(settings).filter((name) => this.#names.has(name));
    if (!gone.length) return { settings, dropped: [] };
    return withoutColumns(settings, gone);
  }
}

// The dialog that makes a flag column. `created(name)` is called once the
// server made it, after the dialog closed. A refusal (400, 409) tells the
// server's reason in the dialog, which stays open; Escape and Cancel close
// it without making one.
export class FlagDialog {
  constructor(dialog, { created, toasts = null }) {
    this.dialog = dialog;
    this.created = created;
    this.toasts = toasts;
    this.column = null;
    // Raised at each open and close: an older answer is dropped.
    this.generation = 0;
    // Whether a flag sent waits for its answer: Enter and Create send no
    // other meanwhile.
    this.sending = false;
    this.build();
    dialog.addEventListener("close", () => {
      this.generation++;
    });
  }

  get isOpen() {
    return this.dialog.open;
  }

  // Fills the dialog: the column, the operator, the value with its error,
  // the name of the column to make, the server's refusal and the buttons.
  build() {
    const make = (tag, className, text = "") => Object.assign(document.createElement(tag), { className, textContent: text });
    this.dialog.classList.add("join-dialog", "flag-dialog");
    const title = make("h2", "join-title", "Create flag");
    this.columnName = make("div", "flag-column");
    this.op = make("select", "flag-op");
    for (const [op, sign] of OPERATORS) this.op.append(new Option(sign, op));
    this.value = make("input", "flag-value");
    this.value.type = "text";
    this.value.setAttribute("aria-label", "値");
    this.valueError = make("span", "flag-value-error");
    const condition = make("div", "flag-condition");
    condition.append(this.op, this.value, this.valueError);
    this.preview = make("div", "flag-preview");
    this.error = make("div", "join-error flag-error");
    this.createButton = make("button", "primary flag-create", "Create");
    this.createButton.type = "button";
    const cancel = make("button", "flag-cancel", "Cancel");
    cancel.type = "button";
    const buttons = make("div", "join-buttons");
    buttons.append(this.createButton, cancel);
    this.dialog.replaceChildren(title, this.columnName, condition, this.preview, this.error, buttons);
    this.op.addEventListener("change", () => this.update());
    this.value.addEventListener("input", () => this.update());
    this.dialog.addEventListener("keydown", (event) => {
      if (!plainEnter(event)) return;
      event.preventDefault();
      this.create();
    });
    this.createButton.addEventListener("click", () => this.create());
    cancel.addEventListener("click", () => this.dialog.close());
  }

  // Opens the dialog for the column `column`, with `>=` and no value.
  open(column) {
    this.column = column;
    this.columnName.textContent = column;
    this.op.value = DEFAULT_OP;
    this.value.value = "";
    this.error.textContent = "";
    this.update();
    this.dialog.showModal();
    this.toasts?.over(this.dialog);
    this.value.focus();
  }

  // Returns the threshold read from the field (`readThreshold`).
  read() {
    return readThreshold(this.value.value);
  }

  // Shows the error of the value (none while the field is empty, but Create
  // stays off) and the name of the column to make.
  update() {
    const found = this.read();
    this.valueError.textContent = found.error && this.value.value.trim() !== "" ? found.error : "";
    this.createButton.disabled = this.sending || found.error !== undefined;
    this.preview.textContent = flagPreview(this.column, this.op.value, found.error ? null : found.value);
  }

  // Sends the flag; closes the dialog and calls `created` once made.
  async create() {
    if (this.sending) return;
    const found = this.read();
    if (found.error) {
      this.valueError.textContent = found.error;
      return;
    }
    const mine = ++this.generation;
    this.sending = true;
    this.createButton.disabled = true;
    try {
      const response = await fetch("/api/flags", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: flagBody(this.column, this.op.value, found.value),
      });
      if (mine !== this.generation) return;
      if (!response.ok) {
        this.error.textContent = errorText(await response.text(), response.status);
        return;
      }
      const { name } = await response.json();
      this.dialog.close();
      await this.created(name);
    } catch (error) {
      if (mine === this.generation) this.error.textContent = error.message;
    } finally {
      this.sending = false;
      if (mine === this.generation) this.update();
    }
  }
}

// Asks in the modal `dialog` whether to remove the flag column `name` the
// places `places` use (`deleteText`); resolves true on Delete, false on
// Cancel and Escape.
export function confirmDelete(dialog, name, places, toasts = null) {
  const text = Object.assign(document.createElement("p"), { className: "flag-delete-text", textContent: deleteText(name, places) });
  const remove = Object.assign(document.createElement("button"), { type: "button", className: "primary flag-delete", textContent: "Delete" });
  const cancel = Object.assign(document.createElement("button"), { type: "button", className: "flag-delete-cancel", textContent: "Cancel" });
  const buttons = Object.assign(document.createElement("div"), { className: "join-buttons" });
  buttons.append(remove, cancel);
  dialog.classList.add("join-dialog", "flag-delete-dialog");
  dialog.replaceChildren(text, buttons);
  return new Promise((resolve) => {
    let answer = false;
    remove.addEventListener("click", () => {
      answer = true;
      dialog.close();
    });
    cancel.addEventListener("click", () => dialog.close());
    dialog.addEventListener("close", () => resolve(answer), { once: true });
    dialog.showModal();
    toasts?.over(dialog);
    cancel.focus();
  });
}

// Makes the flag columns of a file of the drawing settings (`source.flags`,
// `[{column, op, value, name}]`) in their order (`POST /api/flags`), and
// returns those refused, `[{name, detail}]`: one the server has already
// (the page loaded again) is not refused.
export async function createFlags(flags) {
  const refused = [];
  for (const { column, op, value, name } of flags) {
    const response = await fetch("/api/flags", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: flagBody(column, op, value),

    });
    if (response.ok) continue;
    const detail = errorText(await response.text(), response.status);
    if (!detail.startsWith(SAME_FLAG)) refused.push({ name, detail });
  }
  return refused;
}

// Returns the error of the flag `name` of a file of the drawing settings
// that could not be made, refused with `detail`.
export function refusedFlagText(name, detail) {
  return `描画設定のフラグを作れませんでした（${name}：${detail}）`;
}
