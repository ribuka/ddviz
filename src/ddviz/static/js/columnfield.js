// A field of a column's name that searches the columns as it is typed and
// takes only a name picked from the candidates (the join dialog's keys,
// joindialog.js; the columns of a flag of duplicates,
// duplicateflagdialog.js).
import { plainEnter } from "./keys.js";
import { placeUnder } from "./popup.js";

const SEARCH_DELAY_MS = 150;

// Returns a new element `tag` of class `className`, holding `text` when given.
function element(tag, className, text) {
  const made = document.createElement(tag);
  if (className) made.className = className;
  if (text !== undefined) made.textContent = text;
  return made;
}

// A field of a column's name with the search of the columns (`url`, `GET`
// with `q`, as the column list searches): only a name picked from the
// candidates is taken (`value`); text typed stays unconfirmed (null) until
// one is picked. `onPick(name)` is called when one is, `onEdit()` when the
// text is typed; `shown(column)` says whether a column found is a candidate.
export class ColumnField {
  constructor(url, placeholder, { onPick = () => {}, onEdit = () => {}, shown = () => true } = {}) {
    this.url = url;
    this.value = null;
    this.onPick = onPick;
    this.onEdit = onEdit;
    this.shown = shown;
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
    else this.show(columns.filter((column) => this.shown(column)));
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
      item.title = `${column.name} (${column.dtype})`;
      // The press keeps the focus in the field, which a blur would close.
      item.addEventListener("mousedown", (event) => event.preventDefault());
      item.addEventListener("click", () => this.pick(column.name));
      return item;
    });
    if (!items.length) items.push(element("div", "join-candidate-none", "No matching columns"));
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

