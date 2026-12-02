// The dialog of the join (docs/spec.md, "横の結合"): it reads the table to
// join (`POST /api/join/source`) as soon as its paths are given (picked with
// the window's OS dialog, or in a browser typed in a field and read once the
// typing pauses), its columns cast told behind a warning, takes the kind
// and, for a join by keys, the pairs of keys picked from the columns of both
// tables, the columns to add (all, maybe but those named like the input's,
// or but those of the same values too, or those picked), and joins
// (`POST /api/join`). By keys, it joins only after a dry run of the keys
// (`Dry run`, `POST /api/join/check`), whose table tells the rows of both
// tables that match and whose lists the keys that match none, and whose
// save button's menu (`datamenu.js`) saves the rows of both tables with
// their state (`POST /api/plot-data/join-rows`, as the plot's data is saved:
// `saves.js`); a change of the keys or the kind drops it. A dry run or a
// join waits with a spinner and `Abort` (`POST /api/join/cancel`).
// The page (app.js) opens it from the window's `Data → Join…` or Ctrl+J, and
// takes the answer of a join.
// A refused read or join tells the server's reason in the dialog, which
// stays open; Esc and `Cancel` close it without joining, but not while it
// waits. It starts empty each time it opens: the table the server read stays
// there until the next read.
import { showCasts } from "./casts.js";
import { closeDataMenu, openJoinRowsMenu } from "./datamenu.js";
import { plainEnter } from "./keys.js";
import { errorText } from "./notice.js";
import { placeUnder } from "./popup.js";

const SEARCH_DELAY_MS = 150;

// How long the typed paths wait after the last input before they are read.
export const READ_DELAY_MS = 500;

// The save button's disk (Plotly.Icons.disk), as the selection table's.
const DISK =
  '<svg viewBox="0 0 857.1 857.1" aria-hidden="true"><path transform="matrix(1 0 0 -1 0 850)" d="m214-7h429v214h-429v-214z m500 0h72v500q0 8-6 21t-11 20l-157 156q-5 6-19 12t-22 5v-232q0-22-15-38t-38-16h-322q-22 0-37 16t-16 38v232h-72v-714h72v232q0 22 16 38t37 16h465q22 0 38-16t15-38v-232z m-214 518v178q0 8-5 13t-13 5h-107q-7 0-13-5t-5-13v-178q0-8 5-13t13-5h107q7 0 13 5t5 13z m357-18v-518q0-22-15-38t-38-16h-750q-23 0-38 16t-16 38v750q0 22 16 38t38 16h517q23 0 50-12t42-26l156-157q16-15 27-42t11-49z"/></svg>';

// Told by Ctrl+J after the join (`app.js`).
export const JOIN_ONCE = "結合は 1 回だけです。やり直すには File → New で開き直してください。";

// The paths of the field: one a line, without the blank lines and the
// spaces around them.
export function parsePaths(text) {
  return text
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line !== "");
}

// The table read, under the paths: its files, rows and columns.
export function sourceText(found) {
  return `${found.files.toLocaleString()} ファイル・${found.rows.toLocaleString()} 行・${found.columns.toLocaleString()} 列`;
}

// The toast of a join of `kind` sent with `sameNames` (its `same_names`)
// that answered `answer` (`{added, rows, matched, skipped}`): the columns
// added, by keys the share of the input's rows that matched, to one decimal,
// and the columns left out by name, or by name and values.
export function joinedText(answer, kind, sameNames) {
  let text = `${answer.added.length.toLocaleString()} 列を結合しました。`;
  if (kind === "key") {
    const share = answer.rows > 0 ? (answer.matched / answer.rows) * 100 : 0;
    text += `元の表の ${share.toFixed(1)}% の行が結合できました。`;
  }
  const skipped = answer.skipped?.length ?? 0;
  if (skipped === 0) return text;
  const count = skipped.toLocaleString();
  if (sameNames === "skip_equal") return `${text}元の表と名前も中身も同じ ${count} 列は保持しませんでした。`;
  return `${text}元の表と同じ名前の ${count} 列は保持しませんでした。`;
}

// The overlay's text of a progress of the comparison of the columns named
// like the input's (`{done, total, column}`, stage `"compare"`).
export function comparingText(message) {
  return `同じ名前の列を比べています（${message.done + 1} / ${message.total}）：${message.column}`;
}

// The most sets of keys matching none a dry run lists per table
// (`ddviz.compute.joinsummary.UNMATCHED_EXAMPLES`).
export const UNMATCHED_EXAMPLES = 20;

// The heading of the table of a dry run: the names of its rows, then the
// rows' states (`_joined`'s values) and their total.
export const CHECK_HEADS = ["", "both", "left_only", "right_only", "total"];

// The cells of the counts of a table's rows (`[both, left_only, right_only,
// total]`, null for a state the table has none of, "---"): each count with
// its share of the total to one decimal, as `joinedText` gives it,
// "1,500 (75.0%)"; no share when the total is 0, and none for the total.
function countCells(counts) {
  const total = counts[3];
  const cell = (n) => {
    if (n === null) return "---";
    return total > 0 ? `${n.toLocaleString()} (${((n / total) * 100).toFixed(1)}%)` : n.toLocaleString();
  };
  return [...counts.slice(0, 3).map(cell), total.toLocaleString()];
}

// The rows of the table of a dry run's answer (`{rows, matched, right_rows,
// right_matched}`), under `CHECK_HEADS`: the input's rows that join and do
// not, and the joined table's rows that match a row of the input and do not.
export function checkRows(answer) {
  const left = [answer.matched, answer.rows - answer.matched, null, answer.rows];
  const right = [answer.right_matched, null, answer.right_rows - answer.right_matched, answer.right_rows];
  return [
    ["left (元の表)", ...countCells(left)],
    ["right (結合する表)", ...countCells(right)],
  ];
}

// The heading of the table of the sets of keys of `side` (`"left"`, the
// input, or `"right"`) that match none, of `sets` sets.
export function unmatchedHeading(side, sets) {
  const what = side === "left" ? "元の表で結合できなかったキー" : "結合する表で一致しなかったキー";
  return `${what}（${sets.toLocaleString()} 組。行の多い順に最大 ${UNMATCHED_EXAMPLES} 組）`;
}

// The cells of each row of that table (`{sets, top}` of the answer): the
// values of the set, null as "null", then its rows.
export function unmatchedRows(found) {
  return found.top.map((set) => [...set.values.map((value) => value ?? "null"), set.rows.toLocaleString()]);
}

// Whether the answer of a request (`post`) is that of one cancelled
// (`POST /api/join/cancel`): 409 `cancelled`.
export function wasCancelled(answer) {
  if (answer.status !== 409) return false;
  try {
    return JSON.parse(answer.text).detail === "cancelled";
  } catch {
    return false;
  }
}

// Whether `Join` may be pressed: a table read; by keys, both columns of
// every pair picked (`keys` of `{left, right}`, null while not picked) and a
// dry run of these keys (`checked`); and, for the columns picked (`columns`
// of the names, null while not picked; null for all the columns), at least
// one, each picked.
export function joinReady(read, kind, keys, columns = null, checked = false) {
  if (!read) return false;
  if (columns !== null && (columns.length === 0 || columns.includes(null))) return false;
  if (kind === "rows") return true;
  return checked && keysPicked(keys);
}

// Whether both columns of every pair of keys are picked.
function keysPicked(keys) {
  return keys.length > 0 && keys.every((key) => key.left !== null && key.right !== null);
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

// Posts `body` as JSON to `url`; resolves to `{ok, status, text}`, with the
// error's message as the text when the request did not reach the server.
async function post(url, body) {
  try {
    const response = await fetch(url, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(body),
    });
    return { ok: response.ok, status: response.status, text: await response.text() };
  } catch (error) {
    return { ok: false, status: undefined, text: error?.message ?? String(error) };
  }
}

// A field of a column's name with the search of the columns (`url`, `GET`
// with `q`, as the column list searches): only a name picked from the
// candidates is taken (`value`); text typed stays unconfirmed (null) until
// one is picked. `onPick(name)` is called when one is, `onEdit()` when the
// text is typed.
export class ColumnField {
  constructor(url, placeholder, { onPick = () => {}, onEdit = () => {} } = {}) {
    this.url = url;
    this.value = null;
    this.onPick = onPick;
    this.onEdit = onEdit;
    this.list = null;
    this.active = -1;
    this.timer = null;
    // Generation of the latest search, so that an older answer is dropped.
    this.generation = 0;
    const input = element("input", "join-key-input");
    Object.assign(input, { type: "text", placeholder, spellcheck: false, autocomplete: "off" });
    input.setAttribute("role", "combobox");
    input.setAttribute("aria-autocomplete", "list");
    input.setAttribute("aria-expanded", "false");
    this.input = input;
    input.addEventListener("input", () => {
      this.value = null;
      input.classList.remove("confirmed");
      this.onEdit();
      this.searchSoon();
    });
    input.addEventListener("focus", () => this.search());
    input.addEventListener("blur", () => this.close());
    input.addEventListener("keydown", (event) => this.key(event));
  }

  set disabled(on) {
    this.input.disabled = on;
    if (on) this.close();
  }

  // Takes `name` as picked (null empties the field).
  set(name) {
    this.value = name;
    this.input.value = name ?? "";
    this.input.classList.toggle("confirmed", name !== null);
  }

  pick(name) {
    this.set(name);
    this.close();
    this.onPick(name);
  }

  searchSoon() {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.search(), SEARCH_DELAY_MS);
  }

  async search() {
    clearTimeout(this.timer);
    const mine = ++this.generation;
    let columns = null;
    try {
      // The column of the name typed comes first: the limit of the list
      // never leaves it out.
      const query = new URLSearchParams({ q: this.input.value, exact: this.input.value });
      const response = await fetch(`${this.url}?${query}`);
      if (response.ok) columns = (await response.json()).columns;
    } catch (error) {
      console.error(error);
    }
    if (mine !== this.generation || document.activeElement !== this.input) return;
    if (columns === null) this.close();
    else this.show(columns);
  }

  // Lists `columns` under the field, in the dialog (the top layer).
  show(columns) {
    if (this.list === null) {
      this.list = element("div", "join-candidates");
      this.list.setAttribute("role", "listbox");
      this.input.closest("dialog").append(this.list);
      this.input.setAttribute("aria-expanded", "true");
    }
    const items = columns.map((column) => {
      const item = element("div", "join-candidate", column.name);
      item.setAttribute("role", "option");
      item.dataset.name = column.name;
      item.title = `${column.name}（${column.dtype}）`;
      // The press keeps the focus in the field, which a blur would close.
      item.addEventListener("mousedown", (event) => event.preventDefault());
      item.addEventListener("click", () => this.pick(column.name));
      return item;
    });
    if (!items.length) items.push(element("div", "join-candidate-none", "該当する列はありません"));
    this.list.replaceChildren(...items);
    this.list.style.minWidth = `${this.input.offsetWidth}px`;
    this.active = -1;
    placeUnder(this.list, this.input);
  }

  close() {
    clearTimeout(this.timer);
    this.generation++;
    if (this.list === null) return;
    this.list.remove();
    this.list = null;
    this.active = -1;
    this.input.setAttribute("aria-expanded", "false");
  }

  // The arrows move among the candidates, Enter picks, Esc closes the list
  // (the dialog stays), Tab leaves.
  key(event) {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (this.list === null) {
        this.search();
        return;
      }
      const options = [...this.list.querySelectorAll(".join-candidate")];
      if (!options.length) return;
      const step = event.key === "ArrowDown" ? 1 : -1;
      this.active = (this.active + step + options.length) % options.length;
      options.forEach((option, i) => option.classList.toggle("active", i === this.active));
      options[this.active].scrollIntoView({ block: "nearest" });
    } else if (plainEnter(event)) {
      event.preventDefault();
      const option = this.list?.querySelectorAll(".join-candidate")[this.active];
      if (option) this.pick(option.dataset.name);
    } else if (event.key === "Escape" && !event.isComposing && this.list !== null) {
      event.preventDefault();
      event.stopPropagation();
      this.close();
    } else if (event.key === "Tab") {
      this.close();
    }
  }
}

// The section `保持する列` of the dialog (`element`): all the columns of the
// joined table (the radios of `結合する表の列：`), with those named like the
// input's left out when of the same values and kept renamed otherwise, or
// left out (the radios of `元の表と同じ名前の列：`, their label as wide), or
// those picked, one a line. `onChange()` is called at every change of the
// choice.
export class AddedColumns {
  constructor(onChange) {
    this.onChange = onChange;
    this.picked = false;
    this.rows = [];
    this.element = element("section", "join-section join-added");
    const modes = element("div", "join-added-modes join-choice");
    modes.append(element("span", "join-added-modes-label join-choice-label", "結合する表の列："));
    this.modeInputs = [];
    for (const [value, text] of [
      ["all", "すべての列"],
      ["picked", "選んだ列だけ"],
    ]) {
      const label = element("label", "join-added-mode");
      const radio = element("input");
      Object.assign(radio, { type: "radio", name: "join-added", value });
      radio.addEventListener("change", () => {
        if (!radio.checked) return;
        this.picked = value === "picked";
        this.onChange();
      });
      this.modeInputs.push(radio);
      label.append(radio, ` ${text}`);
      modes.append(label);
    }
    this.sameNames = element("div", "join-same-names join-choice");
    this.sameNames.append(element("span", "join-same-names-label join-choice-label", "元の表と同じ名前の列："));
    this.sameInputs = [];
    for (const [value, text] of [
      ["skip_equal", "中身が違えば保持"],
      ["skip", "保持しない"],
    ]) {
      const label = element("label", "join-same-name");
      const radio = element("input");
      Object.assign(radio, { type: "radio", name: "join-same-names", value });
      radio.addEventListener("change", () => this.onChange());
      this.sameInputs.push(radio);
      label.append(radio, ` ${text}`);
      this.sameNames.append(label);
    }
    this.list = element("div", "join-added-columns");
    this.addButton = button("join-add-column", "+ 列を足す", () => {
      const row = this.addRow();
      this.onChange();
      row.field.input.focus();
    });
    this.element.append(element("h3", "", "保持する列"), modes, this.sameNames, this.list, this.addButton);
    this.reset();
  }

  // Back to all the columns, those named like the input's kept when their
  // values differ, with one empty line of a column.
  reset() {
    this.close();
    this.picked = false;
    for (const radio of this.modeInputs) radio.checked = radio.value === "all";
    for (const radio of this.sameInputs) radio.checked = radio.value === "skip_equal";
    this.rows = [];
    this.list.replaceChildren();
    this.addRow();
  }

  // Adds a line of a column, empty, at the end. Returns it.
  addRow() {
    const row = {};
    row.field = new ColumnField("/api/join/columns", "結合する表の列", {
      onPick: () => this.onChange(),
      onEdit: () => this.onChange(),
    });
    row.remove = button("join-remove-column", "×", () => {
      row.field.close();
      this.rows = this.rows.filter((other) => other !== row);
      row.element.remove();
      this.onChange();
    });
    row.remove.title = "この列を外す";
    row.remove.setAttribute("aria-label", "この列を外す");
    row.element = element("div", "join-added-column");
    row.element.append(row.field.input, row.remove);
    this.rows.push(row);
    this.list.append(row.element);
    return row;
  }

  // Closes the candidates of every field.
  close() {
    for (const row of this.rows) row.field.close();
  }

  // Shows the radios of the same names for all the columns, the lines for
  // those picked, and disables them all while `off`.
  show(off) {
    for (const radio of [...this.modeInputs, ...this.sameInputs]) radio.disabled = off;
    this.sameNames.hidden = this.picked;
    this.list.hidden = !this.picked;
    this.addButton.hidden = !this.picked;
    for (const row of this.rows) {
      row.field.disabled = off;
      row.remove.disabled = off || this.rows.length === 1;
    }
    this.addButton.disabled = off;
  }

  // The columns picked, in the order of the lines (null while one is not
  // picked), or null for all the columns.
  columns() {
    return this.picked ? this.rows.map((row) => row.field.value) : null;
  }

  // What `POST /api/join` takes of the choice: `{columns, same_names}`.
  body() {
    const columns = this.columns();
    const same = this.sameInputs.find((radio) => radio.checked).value;
    return { columns, same_names: columns === null ? same : null };
  }
}

// The join dialog in `dialog` (an empty `<dialog>`). `choose(kind)`, given
// in the window only, asks for the table with the OS dialog (`"files"` or
// `"folder"`) and resolves to its paths or null: the window lists the paths
// picked, a browser (no `choose`) has a field to type them in; `joined(answer,
// kind, sameNames)` takes the answer of a join and the `same_names` sent,
// once the dialog is closed; `answered()` is called at every answer of
// `POST /api/join/check` and `POST /api/join`, done, refused or cancelled:
// the conversions of the keys it ran are over. `saves` (`saves.js`) saves
// the rows of both tables; `toasts` (`notice.js`) are shown above the dialog
// while it is open.
export class JoinDialog {
  constructor(dialog, { choose = null, joined, answered = () => {}, saves, toasts }) {
    this.dialog = dialog;
    this.choose = choose;
    this.joined = joined;
    this.answered = answered;
    this.saves = saves;
    this.toasts = toasts;
    this.kind = "key";
    this.rows = [];
    // The paths picked with the OS dialog (the window's).
    this.chosen = [];
    // Whether the table is read or being read.
    this.read = false;
    this.reading = false;
    // The read waiting for the typing to pause.
    this.readTimer = null;
    // The answer of the read with columns cast (`GET /api/join/source`), or
    // null: its warning shows them.
    this.castsFound = null;
    // What the dialog waits for: `"check"` (a dry run) or `"join"`, or null;
    // and whether its cancel was sent.
    this.waiting = null;
    this.cancelling = false;
    // The dry run of the keys in the fields: `{keys, answer}`, or null.
    this.checked = null;
    // The columns of the rows of both tables to save (`datamenu.js`).
    this.rowsPicked = { columns: "key" };
    // Whether a save of the rows of both tables started here runs. It
    // outlives a close of the dialog.
    this.saving = false;
    // Raised at each open, close and read: an older answer is dropped.
    this.generation = 0;
    // The paths and `recursive` read or being read (`sourceKey`).
    this.readKey = null;
    this.build();
    dialog.addEventListener("cancel", (event) => {
      if (this.busy) event.preventDefault();
    });
    // Esc closes neither the dialog while it waits, nor it but the save's
    // menu; the dialog of the columns cast closes by itself.
    dialog.addEventListener(
      "keydown",
      (event) => {
        if (event.key !== "Escape" || this.castsDialog.open) return;
        if (this.busy || this.dialog.querySelector(":scope > .data-menu")) event.preventDefault();
      },
      true,
    );
    dialog.addEventListener("close", () => {
      this.generation++;
      clearTimeout(this.readTimer);
      for (const row of this.rows) for (const field of [row.left, row.right]) field.close();
      this.added.close();
      closeDataMenu();
    });
  }

  get isOpen() {
    return this.dialog.open;
  }

  // Whether a dry run or a join is waited for: the fields wait meanwhile.
  get busy() {
    return this.waiting !== null;
  }

  open() {
    this.reset();
    this.dialog.showModal();
    this.toasts?.over(this.dialog);
    (this.paths ?? this.chooseButtons[0])?.focus();
  }

  // Fills the dialog with its sections, in order.
  build() {
    const dialog = this.dialog;
    dialog.classList.add("join-dialog");
    dialog.setAttribute("aria-label", "結合");
    const title = element("h2", "join-title", "結合");
    this.added = new AddedColumns(() => this.update());
    const sections = [this.buildSource(), this.buildKinds(), this.buildKeys(), this.buildCheck(), this.added.element];
    dialog.replaceChildren(title, ...sections, ...this.buildEnd());
  }

  // The section of the table to join: in the window the buttons of the OS
  // dialog, the choice of its subfolders and the list of the paths picked;
  // in a browser the field of its paths over that choice; then what was
  // read, with the warning of its columns cast. Returns the section.
  buildSource() {
    const source = element("section", "join-section join-source");
    const controls = element("div", "join-source-controls");
    this.chooseButtons = [];
    for (const [kind, text] of this.choose === null ? [] : [["files", "ファイル…"], ["folder", "フォルダ…"]]) {
      const chooser = button(`join-choose join-choose-${kind}`, text, () => this.chooseSource(kind));
      this.chooseButtons.push(chooser);
      controls.append(chooser);
    }
    const recursiveLabel = element("label", "join-recursive-label");
    this.recursive = element("input", "join-recursive");
    this.recursive.type = "checkbox";
    this.recursive.addEventListener("change", () => this.sourceEdited(0));
    recursiveLabel.append(this.recursive, " フォルダのサブフォルダの Parquet も読む");
    controls.append(recursiveLabel);
    const paths = this.choose === null ? this.buildPathsField() : this.buildPathsList();
    const read = element("div", "join-source-line");
    this.sourceResult = element("span", "join-source-result");
    this.sourceResult.setAttribute("role", "status");
    this.castsButton = button("join-casts-warning", "", () => showCasts(this.castsDialog, this.castsFound));
    this.castsButton.title = "型を揃えた列があります";
    this.castsButton.setAttribute("aria-label", "型を揃えた列があります");
    read.append(this.sourceResult, this.castsButton);
    const parts = this.choose === null ? [paths, controls] : [controls, paths];
    source.append(element("h3", "", "結合するデータ"), ...parts, read, this.buildCastsDialog());
    return source;
  }

  // The field of the paths (a browser's): read once the typing pauses.
  buildPathsField() {
    this.paths = element("textarea", "join-paths");
    Object.assign(this.paths, { rows: 3, spellcheck: false, placeholder: "Parquet のファイルかフォルダのパス（1 行に 1 つ）" });
    this.paths.addEventListener("input", () => this.sourceEdited(READ_DELAY_MS));
    this.pathsList = null;
    return this.paths;
  }

  // The list of the paths picked (the window's), not to be edited.
  buildPathsList() {
    this.paths = null;
    this.pathsList = element("div", "join-paths-list");
    this.pathsList.setAttribute("aria-label", "結合するデータのパス");
    return this.pathsList;
  }

  // Shows the paths picked in the list, one a line, or `未選択`.
  showChosen() {
    if (this.pathsList === null) return;
    const none = this.chosen.length === 0;
    this.pathsList.classList.toggle("join-paths-none", none);
    if (none) this.pathsList.textContent = "未選択";
    else this.pathsList.replaceChildren(...this.chosen.map((path) => element("div", "join-path", path)));
  }

  // The dialog of the columns cast, over the join's: as Load's (`#casts`,
  // casts.js), closed by `OK` or Esc alone. Returns it.
  buildCastsDialog() {
    this.castsDialog = element("dialog", "join-casts-dialog");
    this.castsDialog.setAttribute("aria-label", "型を揃えた列");
    const list = element("div", "casts-list");
    list.append(table("", ["列", "ファイルでの型", "読む型"], []));
    const form = element("form");
    form.method = "dialog";
    form.append(element("button", "", "OK"));
    this.castsDialog.append(element("p", "casts-text"), list, form);
    return this.castsDialog;
  }

  // The section of the kind of the join. Returns the section.
  buildKinds() {
    const kinds = element("section", "join-section join-kinds");
    kinds.append(element("h3", "", "種類"));
    this.kindInputs = [];
    for (const [kind, text] of [
      ["key", "キーで結合"],
      ["rows", "行の順で並べる"],
    ]) {
      const label = element("label", "join-kind");
      const radio = element("input");
      Object.assign(radio, { type: "radio", name: "join-kind", value: kind });
      radio.addEventListener("change", () => {
        if (!radio.checked) return;
        this.kind = kind;
        this.clearCheck();
        this.update();
      });
      this.kindInputs.push(radio);
      label.append(radio, ` ${text}`);
      kinds.append(label);
    }
    return kinds;
  }

  // The section of the pairs of keys. Returns the section.
  buildKeys() {
    this.keysSection = element("section", "join-section join-keys-section");
    this.keyList = element("div", "join-keys");
    this.addButton = button("join-add-key", "+ キーを足す", () => {
      const row = this.addRow();
      this.keysEdited();
      row.left.input.focus();
    });
    const keysHead = element("div", "join-keys-head");
    keysHead.append(element("span", "", "元の表の列"), element("span", ""), element("span", "", "結合する表の列"));
    this.keysSection.append(element("h3", "", "キー"), keysHead, this.keyList, this.addButton);
    return this.keysSection;
  }

  // The section of the dry run's answer: its heading with the save button
  // of the rows of both tables at the right, then its tables. Returns the
  // section.
  buildCheck() {
    this.checkSection = element("section", "join-section join-check");
    const head = element("div", "join-check-head");
    this.saveButton = button("join-rows-save", "", () => this.openRowsMenu());
    this.saveButton.innerHTML = DISK;
    this.saveButton.title = "行の一覧を保存（CSV / Parquet）";
    this.saveButton.setAttribute("aria-label", "行の一覧を保存");
    head.append(element("h3", "", "Dry run の結果"), this.saveButton);
    this.checkResult = element("div", "join-check-result");
    this.checkResult.setAttribute("role", "status");
    this.checkSection.append(head, this.checkResult);
    return this.checkSection;
  }

  // The field of the error and the buttons: `Dry run` at the left, what the
  // dialog waits for (a spinner, `中止しています…` once cancelled, and
  // `Abort`), `Join` and `Cancel`. Returns both.
  buildEnd() {
    this.error = element("div", "join-error");
    this.error.setAttribute("role", "alert");
    const buttons = element("div", "join-buttons");
    this.checkButton = button("join-check-run", "Dry run", () => this.check());
    this.spinner = element("span", "join-spinner");
    this.spinner.setAttribute("role", "status");
    this.busyText = element("span", "join-busy", "中止しています…");
    this.abortButton = button("join-abort", "Abort", () => this.abort());
    const wait = element("div", "join-wait");
    wait.append(this.spinner, this.busyText, this.abortButton);
    this.cancelButton = button("join-cancel", "Cancel", () => this.dialog.close());
    this.joinButton = button("join-run primary", "Join", () => this.join());
    buttons.append(this.checkButton, wait, this.joinButton, this.cancelButton);
    return [this.error, buttons];
  }

  // Empties every field, as each open starts.
  reset() {
    this.generation++;
    clearTimeout(this.readTimer);
    if (this.paths !== null) this.paths.value = "";
    this.chosen = [];
    this.showChosen();
    this.recursive.checked = false;
    this.read = false;
    this.reading = false;
    this.readKey = null;
    this.waiting = null;
    this.cancelling = false;
    this.showSource("", false);
    this.showCastsButton(null);
    this.kind = "key";
    for (const radio of this.kindInputs) radio.checked = radio.value === "key";
    this.rowsPicked.columns = "key";
    this.resetPicks();
    this.showError("");
    this.update();
  }

  // The paths given: those picked (the window), or those of the field.
  sourcePaths() {
    return this.paths === null ? this.chosen : parsePaths(this.paths.value);
  }

  // The paths and `recursive` given, as a read sends them.
  sourceKey() {
    return JSON.stringify([this.sourcePaths(), this.recursive.checked]);
  }

  // The paths or `recursive` edited: once they differ from those read or
  // being read, the table read is not theirs. It goes with its keys and
  // columns to add, `Join` waits, and the paths given are read after
  // `delay` ms (another edit meanwhile waits again); the answer of a read in
  // flight is dropped. Neither the focus nor the field is touched.
  sourceEdited(delay) {
    clearTimeout(this.readTimer);
    if (this.sourceKey() !== this.readKey) {
      if (this.read || this.reading || this.readKey !== null) this.dropSource();
      if (this.sourcePaths().length) this.readTimer = setTimeout(() => this.readSource(), delay);
    }
    this.update();
  }

  // Drops the table read or being read, and what follows from it.
  dropSource() {
    this.generation++;
    this.read = false;
    this.reading = false;
    this.readKey = null;
    this.resetPicks();
    this.showSource("", false);
    this.showCastsButton(null);
  }

  // Empties the keys, the dry run and the columns to add, as a table read
  // anew starts.
  resetPicks() {
    for (const row of this.rows) for (const field of [row.left, row.right]) field.close();
    this.rows = [];
    this.keyList.replaceChildren();
    this.addRow();
    this.added.reset();
    this.clearCheck();
  }

  // The pairs of keys in the fields (null for a column not picked).
  keys() {
    return this.rows.map((row) => ({ left: row.left.value, right: row.right.value }));
  }

  // A field of the keys changed, or a pair came or went: the dry run is not
  // theirs any more.
  keysEdited() {
    this.clearCheck();
    this.update();
  }

  // Drops the dry run, what it found and the menu of its save.
  clearCheck() {
    this.checked = null;
    this.checkResult.replaceChildren();
    closeDataMenu();
  }

  // Adds a pair of keys, empty, at the end.
  addRow() {
    const row = {};
    row.left = new ColumnField("/api/columns", "元の表の列", {
      onPick: (name) => {
        this.keysEdited();
        this.fillSame(row, name);
      },
      onEdit: () => this.keysEdited(),
    });
    row.right = new ColumnField("/api/join/columns", "結合する表の列", {
      onPick: () => this.keysEdited(),
      onEdit: () => this.keysEdited(),
    });
    row.remove = button("join-remove-key", "×", () => {
      row.left.close();
      row.right.close();
      this.rows = this.rows.filter((other) => other !== row);
      row.element.remove();
      this.keysEdited();
    });
    row.remove.title = "このキーを外す";
    row.remove.setAttribute("aria-label", "このキーを外す");
    row.element = element("div", "join-key");
    row.element.append(row.left.input, element("span", "join-key-equals", "="), row.right.input, row.remove);
    this.rows.push(row);
    this.keyList.append(row.element);
    return row;
  }

  // Puts the column of the same name in the joined table's field of `row`,
  // once `name` is picked on the left, when that field is empty and the
  // joined table has such a column.
  async fillSame(row, name) {
    const right = row.right;
    const empty = () => right.value === null && right.input.value === "";
    if (!empty()) return;
    const mine = this.generation;
    let columns = [];
    try {
      const response = await fetch(`/api/join/columns?${new URLSearchParams({ q: name, exact: name })}`);
      if (response.ok) columns = (await response.json()).columns;
    } catch (error) {
      console.error(error);
    }
    if (mine !== this.generation || !this.rows.includes(row) || row.left.value !== name || !empty()) return;
    if (columns.some((column) => column.name === name)) {
      right.set(name);
      this.keysEdited();
    }
  }

  showSource(text, failed) {
    this.sourceResult.textContent = text;
    this.sourceResult.classList.toggle("join-failed", failed);
  }

  // Shows the warning of the columns cast of `found` (the answer of a read),
  // when it has some; hides it for null.
  showCastsButton(found) {
    this.castsFound = found?.casts.length ? found : null;
    this.castsButton.hidden = this.castsFound === null;
    if (this.castsFound === null && this.castsDialog.open) this.castsDialog.close();
  }

  // Tells in the field under the sections an error (red), or a notice.
  showError(text, notice = false) {
    this.error.textContent = text;
    this.error.classList.toggle("join-notice", notice);
  }

  // Shows what the dry run found: the table of the rows of both tables, and
  // a table of the sets of keys of each table matching none, when there are.
  showCheck() {
    const { keys, answer } = this.checked;
    const shown = [table("join-check-table", CHECK_HEADS, checkRows(answer))];
    for (const side of ["left", "right"]) {
      const found = answer[`${side}_unmatched`];
      if (found.sets < 1) continue;
      shown.push(element("p", "join-unmatched-heading", unmatchedHeading(side, found.sets)));
      const box = element("div", `join-unmatched join-unmatched-${side}`);
      box.append(table("", [...keys.map((key) => key[side]), "行数"], unmatchedRows(found)));
      shown.push(box);
    }
    this.checkResult.replaceChildren(...shown);
  }

  // Enables what may be used now: nothing while it waits; the keys and the
  // columns to add once a table is read; `Dry run` once every key is
  // picked; the save button and `Join` (`joinReady`) after a dry run, but
  // neither `Dry run` nor `Join` while a save started here runs.
  update() {
    const locked = this.busy;
    const keysOff = locked || !this.read;
    this.updateSource(locked);
    for (const radio of this.kindInputs) radio.disabled = locked;
    const byRows = this.kind === "rows";
    this.keysSection.hidden = byRows;
    this.checkSection.hidden = byRows || this.checked === null;
    for (const row of this.rows) {
      row.left.disabled = keysOff;
      row.right.disabled = keysOff;
      row.remove.disabled = keysOff || this.rows.length === 1;
    }
    this.addButton.disabled = keysOff;
    this.added.show(keysOff);
    const keys = this.keys();
    this.checkButton.hidden = byRows;
    this.checkButton.disabled = keysOff || this.saving || !keysPicked(keys);
    this.saveButton.disabled = locked || this.checked === null;
    this.cancelButton.disabled = locked;
    this.updateWait(locked);
    const ready = joinReady(this.read, this.kind, keys, this.added.columns(), this.checked !== null);
    this.joinButton.disabled = locked || this.saving || !ready;
  }

  // The fields of the table to join: they wait while the dialog does, and
  // the OS dialog while a table is read.
  updateSource(locked) {
    if (this.paths !== null) this.paths.disabled = locked;
    this.recursive.disabled = locked;
    for (const chooser of this.chooseButtons) chooser.disabled = locked || this.reading;
  }

  // What the dialog waits for: a spinner named by the wait, and `Abort`;
  // once cancelled, `中止しています…` and `Abort` disabled.
  updateWait(locked) {
    this.spinner.hidden = !locked;
    this.spinner.setAttribute("aria-label", this.waiting === "check" ? "Dry run 中" : "結合中");
    this.busyText.hidden = !(locked && this.cancelling);
    this.abortButton.hidden = !locked;
    this.abortButton.disabled = this.cancelling;
  }

  // Asks for the table with the OS dialog: the paths chosen replace those
  // listed and are read; a closed dialog changes nothing.
  async chooseSource(kind) {
    const mine = this.generation;
    let paths;
    try {
      paths = await this.choose(kind);
    } catch (error) {
      if (mine === this.generation) this.showSource(error?.message ?? String(error), true);
      return;
    }
    if (mine !== this.generation || !paths?.length) return;
    this.chosen = paths;
    this.showChosen();
    this.readSource();
  }

  // Reads the table of the paths given, in place of one read or being read
  // before, whose answer is dropped; the keys and the columns to add start
  // again empty. The focus stays where it is.
  async readSource() {
    clearTimeout(this.readTimer);
    const paths = this.sourcePaths();
    if (!paths.length || this.busy) return;
    const mine = ++this.generation;
    this.readKey = this.sourceKey();
    this.reading = true;
    this.read = false;
    this.resetPicks();
    this.showSource("読んでいます…", false);
    this.showCastsButton(null);
    this.showError("");
    this.update();
    const answer = await post("/api/join/source", { paths, recursive: this.recursive.checked });
    if (mine !== this.generation) return;
    this.reading = false;
    if (answer.ok) {
      const found = JSON.parse(answer.text);
      this.read = true;
      this.showSource(sourceText(found), false);
      this.showCastsButton(found);
    } else {
      this.showSource(errorText(answer.text, answer.status), true);
    }
    this.update();
  }

  // Posts `body` to `url` with everything waiting for `waiting` (`"check"`
  // or `"join"`), the spinner and `Abort` shown; resolves to the answer once
  // it came (`post`), the conversions it ran over (`answered`).
  async wait(waiting, url, body) {
    this.waiting = waiting;
    this.cancelling = false;
    this.showError("");
    this.update();
    const answer = await post(url, body);
    this.waiting = null;
    this.cancelling = false;
    this.answered();
    return answer;
  }

  // A dry run or a join that did not join: cancelled, told so plainly, or
  // refused, told why in red; the fields come back.
  ended(answer, button) {
    if (wasCancelled(answer)) this.showError("中止しました。", true);
    else this.showError(errorText(answer.text, answer.status));
    this.update();
    this.refocus(button);
  }

  // Puts the focus on `button` when it left the dialog, as a button
  // disabled while it waited loses it.
  refocus(button) {
    if (!this.dialog.contains(document.activeElement)) button.focus();
  }

  // Tries the join by the keys without joining: what it found shows, and
  // `Join` and the save of the rows may follow.
  async check() {
    if (this.checkButton.disabled) return;
    const keys = this.keys();
    this.clearCheck();
    const answer = await this.wait("check", "/api/join/check", { keys });
    if (!answer.ok) {
      this.ended(answer, this.checkButton);
      return;
    }
    this.checked = { keys, answer: JSON.parse(answer.text) };
    this.showCheck();
    this.update();
    this.refocus(this.checkButton);
  }

  // Cancels the dry run or the join waited for; its answer then tells how
  // it ended. A cancel the server did not take may be sent again.
  async abort() {
    if (!this.busy || this.cancelling) return;
    this.cancelling = true;
    this.update();
    let ok = false;
    try {
      ok = (await fetch("/api/join/cancel", { method: "POST" })).ok;
    } catch (error) {
      console.error(error);
    }
    if (!ok && this.busy) {
      this.cancelling = false;
      this.update();
    }
  }

  // Opens the menu of the save of the rows of both tables under its button
  // (`datamenu.js`): the columns (`rowsPicked`) and the format.
  openRowsMenu() {
    if (this.saveButton.disabled) return;
    openJoinRowsMenu(this.saveButton, this.saves, this.rowsPicked, (format) => this.saveRows(format));
  }

  // Saves the rows of both tables of the dry run as `format`
  // (`saves.js`), the columns picked; `Dry run` and `Join` wait until it is
  // written.
  async saveRows(format) {
    if (this.busy || this.checked === null || this.saves.running) return;
    this.saving = true;
    this.update();
    try {
      await this.saves.start(format, { url: "/api/plot-data/join-rows", fields: { columns: this.rowsPicked.columns } });
    } finally {
      this.saving = false;
      this.update();
    }
  }

  // Joins the table read: everything waits meanwhile; a refused or
  // cancelled join tells it and the fields come back, a join closes the
  // dialog.
  async join() {
    if (this.joinButton.disabled) return;
    const kind = this.kind;
    const keys = kind === "key" ? this.keys() : [];
    const added = this.added.body();
    const answer = await this.wait("join", "/api/join", { kind, keys, ...added });
    if (answer.ok) {
      this.dialog.close();
      this.joined(JSON.parse(answer.text), kind, added.same_names);
      return;
    }
    this.ended(answer, this.joinButton);
  }
}

// A table of class `className` with `names` as its heading and `rows` as its
// cells. Returns it.
function table(className, names, rows) {
  const made = element("table", className);
  const head = element("thead");
  const headRow = element("tr");
  for (const name of names) headRow.append(element("th", "", name));
  head.append(headRow);
  const body = element("tbody");
  for (const cells of rows) {
    const row = element("tr");
    for (const cell of cells) row.append(element("td", "", cell));
    body.append(row);
  }
  made.append(head, body);
  return made;
}
