// The list of what an expression of a flag may be written with (docs/spec.md,
// "式のフラグ"): the allow list by kind, each item with what it does, and
// what may not be written with why and what to write instead (`GET
// /api/flags/allowed`, read once per page). The dialog of a flag by
// expression (flagexpressiondialog.js) puts its ? button by its title and its
// panel above its buttons.
import { errorText } from "./notice.js";

let panels = 0;

// What type the column made takes (Issue #534), above the list.
const RESULT_TYPE_NOTE =
  "結果が数か日時なら数値・日時の列、それ以外は文字（カテゴリ）の列になります。カテゴリにするときは最後に .cast(pl.String) を書きます。";

// Returns an element `tag` of class `className` holding `text`.
function make(tag, className, text = "") {
  return Object.assign(document.createElement(tag), { className, textContent: text });
}

// Returns the rows of the list `found` (`{groups, refused}`): the note of the
// type of the result, a heading and a row per item for each kind, then those
// of what may not be written.
function listRows({ groups, refused }) {
  const rows = [make("p", "flag-help-note", RESULT_TYPE_NOTE)];
  for (const { title, items } of groups) {
    rows.push(make("h3", "flag-help-title", title));
    for (const { name, text } of items) {
      const row = make("div", "flag-help-item");
      row.append(make("code", "", name), make("span", "", text));
      rows.push(row);
    }
  }
  rows.push(make("h3", "flag-help-title", "使えないもの"));
  for (const { names, reason, instead } of refused) {
    const row = make("div", "flag-help-item flag-help-refused");
    row.append(make("code", "", names), make("span", "", `${reason}。代わり：${instead}`));
    rows.push(row);
  }
  return rows;
}

// The ? button and the panel it opens and closes.
export class FlagHelp {
  constructor() {
    this.button = make("button", "flag-help-button", "?");
    this.button.type = "button";
    this.button.title = "使える書き方の一覧";
    this.button.setAttribute("aria-label", "使える書き方");
    this.panel = make("div", "flag-help");
    this.panel.id = `flag-help-${++panels}`;
    this.button.setAttribute("aria-controls", this.panel.id);
    // The list once read, and the reading under way.
    this.found = null;
    this.reading = null;
    this.button.addEventListener("click", () => this.show(this.panel.hidden));
    this.show(false);
  }

  // Shows the panel when `open`, else hides it.
  show(open) {
    this.panel.hidden = !open;
    this.button.setAttribute("aria-expanded", String(open));
  }

  // Closes the panel, as at each opening of the dialog, and reads the list
  // unless it was read.
  reset() {
    this.show(false);
    if (!this.found && !this.reading) this.reading = this.read().finally(() => (this.reading = null));
  }

  // Reads the list and fills the panel; tells a failure in the panel (read
  // again at the next `reset`).
  async read() {
    try {
      const response = await fetch("/api/flags/allowed");
      if (!response.ok) throw new Error(errorText(await response.text(), response.status));
      this.found = await response.json();
      this.panel.replaceChildren(...listRows(this.found));
    } catch (error) {
      this.panel.replaceChildren(make("div", "flag-help-error", `一覧を読めませんでした：${error.message}`));
    }
  }
}
