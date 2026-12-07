/*
 * The dialog of a save (docs/viewer-spec.md, "保存"): the path of the
 * Parquet file the table is written to, offered by `GET
 * /api/transforms/save`, typed, or picked with the window's save dialog,
 * and written by `POST /api/transforms/save`. A typed path of a file that
 * exists is replaced only after the user answers Replace.
 */
import { abortTransform, failureText, makeTransform, refusalText, send } from "/static/transform_send.js";

const SAVE_URL = "/api/transforms/save";
// The refusal of a save without `overwrite` to a file that exists
// (ddviewer.server.transforms.EXISTS).
export const EXISTS = "exists";

// Returns the text shown once above the table after a save: the rows
// written, with thousands separators, and the file (`{rows, path}` from
// the server).
export function savedText({ rows, path }) {
  return `Saved ${rows.toLocaleString("en-US")} rows to ${path}.`;
}

// Returns the question asked before replacing the file at `path`.
export function replaceText(path) {
  return `"${path}" exists. Replace it?`;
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

// Returns the question before a replace: its text and its two buttons.
function buildConfirm() {
  const confirm = element("div", { class: "viewer-save-confirm", role: "alertdialog" });
  const question = element("span", { class: "viewer-save-question", "data-field": "question" });
  const replace = element("button", { type: "button", "data-action": "replace" }, "Replace");
  const keep = element("button", { type: "button", "data-action": "keep" }, "Cancel");
  confirm.append(question, replace, keep);
  confirm.hidden = true;
  return { confirm, question, replace, keep };
}

// Returns the dialog's elements, the dialog added to the body.
function build() {
  const dialog = element("dialog", { class: "viewer-transform-dialog viewer-save-dialog", "aria-label": "Save as" });
  const row = element("div", { class: "viewer-save-path" });
  const label = element("label", {}, "File");
  const path = element("input", { type: "text", spellcheck: "false", autocomplete: "off", "data-field": "path" });
  label.append(path);
  const browse = element("button", { type: "button", class: "viewer-window-only", "data-action": "browse" }, "Browse…");
  row.append(label, browse);
  const problem = element("p", { class: "viewer-transform-problem", role: "status" });
  const waiting = element("span", { class: "viewer-transform-waiting" });
  const abort = element("button", { type: "button", "data-action": "abort" }, "Abort");
  waiting.append(element("span", { class: "viewer-transform-spinner", "aria-hidden": "true" }), abort);
  waiting.hidden = true;
  const save = element("button", { type: "button", "data-action": "save" }, "Save");
  const cancel = element("button", { type: "button", "data-action": "cancel" }, "Cancel");
  const buttons = element("div", { class: "viewer-transform-buttons" });
  buttons.append(waiting, save, cancel);
  const confirm = buildConfirm();
  dialog.append(element("h2", {}, "Save as"), row, problem, confirm.confirm, buttons);
  document.body.append(dialog);
  return { dialog, path, browse, problem, waiting, abort, save, cancel, buttons, ...confirm };
}

// The dialog: open() shows it with the path the server offers.
// `saved({path, rows, columns})` is called after the file was written and
// the dialog closed; `running(on)` when a save starts and stops. Enter in
// the path does what Save does. A path picked with Browse… is not asked
// about again while the field keeps it. While Save waits, the field and
// the buttons are off and Escape does not close it; Abort cancels it. A
// refusal keeps Save off until the path changes.
export class SaveDialog {
  constructor({ saved, running = () => {} }) {
    this.saved = saved;
    this.running = running;
    this.parts = build();
    this.picked = null;
    this.opens = 0;
    this.saving = false;
    this.refused = false;
    this.wire();
  }

  // Listens to the field and the buttons; returns nothing.
  wire() {
    const { dialog, path, browse, save, cancel, abort, replace, keep } = this.parts;
    path.addEventListener("input", () => {
      this.picked = null;
      this.edited();
    });
    path.addEventListener("keydown", (event) => {
      if (event.key === "Enter" && !event.isComposing) {
        event.preventDefault();
        this.save(false);
      }
    });
    dialog.addEventListener("cancel", (event) => {
      if (this.saving || !this.parts.confirm.hidden) {
        event.preventDefault();
      }
      if (!this.parts.confirm.hidden) {
        this.ask(false);
      }
    });
    browse.addEventListener("click", () => this.browse());
    save.addEventListener("click", () => this.save(false));
    cancel.addEventListener("click", () => this.close());
    abort.addEventListener("click", () => this.abort());
    replace.addEventListener("click", () => this.save(true));
    keep.addEventListener("click", () => this.ask(false));
  }

  // Lets Save on again after a change; returns nothing.
  edited() {
    this.refused = false;
    this.parts.problem.textContent = "";
    this.update();
  }

  // Sets Save from the state; returns nothing.
  update() {
    this.parts.save.disabled = this.saving || this.refused;
  }

  // Shows the dialog with an empty field, then the path the server offers
  // (unless the field was typed meanwhile), focused. Returns nothing.
  async open() {
    const { dialog, path, problem } = this.parts;
    const mine = ++this.opens;
    path.value = "";
    this.picked = null;
    problem.textContent = "";
    this.ask(false);
    this.edited();
    dialog.showModal();
    path.focus();
    let answer;
    try {
      answer = await send("GET", SAVE_URL);
    } catch (error) {
      answer = { failure: failureText(error) };
    }
    if (mine !== this.opens || path.value !== "") {
      return;
    }
    if (answer.status === 200) {
      path.value = answer.data.path;
      path.select();
    } else {
      problem.textContent = answer.failure ?? refusalText(answer);
    }
  }

  // Shows the question before replacing the file of the path while `on`
  // (the field and the buttons below it off), else the buttons again;
  // returns nothing.
  ask(on) {
    const { confirm, question, buttons, path, browse, replace, save } = this.parts;
    question.textContent = on ? replaceText(path.value) : "";
    confirm.hidden = !on;
    buttons.hidden = on;
    path.disabled = on;
    browse.disabled = on;
    if (on) {
      replace.focus();
    } else if (this.parts.dialog.open && !this.saving) {
      (save.disabled ? path : save).focus();
    }
  }

  // Asks the window for the file to write, starting at the field's path,
  // and puts the path picked in the field; returns nothing.
  async browse() {
    const api = window.pywebview?.api;
    if (!api || this.saving) {
      return;
    }
    const picked = await api.choose_save(this.parts.path.value);
    if (picked) {
      this.parts.path.value = picked;
      this.picked = picked;
      this.edited();
    }
  }

  // Closes the dialog unless a save is running; returns nothing.
  close() {
    if (!this.saving) {
      this.opens += 1;
      this.ask(false);
      this.parts.dialog.close();
    }
  }

  // Turns the field and the buttons off while `on`, and shows the waiting
  // part; returns nothing.
  busy(on) {
    const { path, browse, cancel, waiting, abort } = this.parts;
    for (const field of [path, browse, cancel]) {
      field.disabled = on;
    }
    waiting.hidden = !on;
    abort.disabled = !on;
    this.update();
  }

  // Writes the file of the path, when Save is on: replacing a file there
  // when `replace`, or when the path was picked with Browse… (whose dialog
  // asked); closes the dialog and calls `saved` when written. A file that
  // exists asks Replace; anything else refused is told. Returns nothing.
  async save(replace) {
    const { path, problem, save } = this.parts;
    if (this.saving || (!replace && save.disabled)) {
      return;
    }
    const overwrite = replace || (this.picked !== null && this.picked === path.value);
    this.ask(false);
    this.opens += 1;
    this.saving = true;
    this.busy(true);
    problem.textContent = "";
    this.running(true);
    let answer;
    try {
      answer = await makeTransform(SAVE_URL, { path: path.value, overwrite });
    } finally {
      this.saving = false;
      this.busy(false);
      this.running(false);
    }
    if (answer.made) {
      this.close();
      this.saved(answer.made);
      return;
    }
    if (answer.data?.detail === EXISTS) {
      this.ask(true);
      return;
    }
    problem.textContent = answer.message;
    this.refused = !answer.cancelled;
    this.update();
    path.focus();
  }

  // Asks the server to cancel the save; returns nothing.
  async abort() {
    this.parts.abort.disabled = true;
    await abortTransform();
  }
}
