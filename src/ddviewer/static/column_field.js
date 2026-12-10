/*
 * A field that picks one column of the table (docs/viewer-spec.md, "重複の
 * フラグ"): the columns whose names hold the text typed (case ignored) are
 * offered in a list below it, the first MAX_SUGGESTIONS only, so that a
 * table of 100,000 columns does not stall each key. The transforms' dialogs
 * use it (the flag of duplicates, the join). The list is a popover, out of
 * the dialog in the top layer, so the dialog neither cuts it nor scrolls; the
 * CSS anchors it to the text box (transform.css).
 */

// The most columns the list offers.
export const MAX_SUGGESTIONS = 100;

let mounted = 0;

// Returns the names of `columns` (in their order) that hold `text`, case
// ignored, the first `limit` only; all of them, up to `limit`, for no text.
export function matchingColumns(columns, text, limit = MAX_SUGGESTIONS) {
  const wanted = text.toLowerCase();
  const found = [];
  for (const column of columns) {
    if (found.length >= limit) {
      break;
    }
    if (column.toLowerCase().includes(wanted)) {
      found.push(column);
    }
  }
  return found;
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

// The field: `element` holds a text box and its list. `changed()` is called
// when its text changes, typed or picked. Its `value` is the column whose
// name is its text, or null. While the list is open, the arrows move in it,
// Enter picks and Escape closes it; neither reaches the dialog.
export class ColumnField {
  constructor({ changed = () => {}, label = "Column" } = {}) {
    this.changed = changed;
    this.columns = [];
    this.known = new Set();
    this.active = -1;
    mounted += 1;
    const id = `viewer-column-list-${mounted}`;
    // Each field's own anchor, so that each list follows its own text box.
    const anchor = `--viewer-column-${mounted}`;
    this.element = element("div", { class: "viewer-column-field" });
    this.input = element("input", {
      type: "text",
      role: "combobox",
      spellcheck: "false",
      autocomplete: "off",
      "aria-label": label,
      "aria-autocomplete": "list",
      "aria-expanded": "false",
      "aria-controls": id,
      "data-field": "column",
    });
    this.input.style.setProperty("anchor-name", anchor);
    this.list = element("ul", { class: "viewer-column-list", role: "listbox", id, popover: "manual" });
    this.list.style.setProperty("position-anchor", anchor);
    this.element.append(this.input, this.list);
    this.wire();
  }

  // Listens to the text box and the list; returns nothing.
  wire() {
    const { input, list } = this;
    input.addEventListener("input", () => {
      this.open();
      this.changed();
    });
    input.addEventListener("focus", () => this.open());
    input.addEventListener("click", () => this.open());
    input.addEventListener("blur", () => this.close());
    input.addEventListener("keydown", (event) => this.key(event));
    // Keeps the focus in the text box, so that its blur does not close the
    // list before the click picks.
    list.addEventListener("mousedown", (event) => event.preventDefault());
    list.addEventListener("click", (event) => {
      const option = event.target.closest("[role='option']");
      if (option) this.pick(option.dataset.column);
    });
  }

  // Sets the columns it may pick, in the table's order, and offers them at
  // once when the text box has the focus (the columns may come after the
  // first keys); returns nothing.
  setColumns(columns) {
    this.columns = columns;
    this.known = new Set(columns);
    if (document.activeElement === this.input) this.open();
  }

  // Returns the column chosen (the text is one of the columns), or null.
  get value() {
    return this.known.has(this.input.value) ? this.input.value : null;
  }

  // Returns whether its list is shown.
  isOpen() {
    return this.list.matches(":popover-open");
  }

  // Shows the columns that hold the text; returns nothing.
  open() {
    const found = matchingColumns(this.columns, this.input.value);
    this.list.replaceChildren(
      ...found.map((column, i) =>
        element("li", { role: "option", id: `${this.list.id}-${i}`, "data-column": column, "aria-selected": "false" }, column),
      ),
    );
    this.show(found.length > 0);
    this.mark(-1);
  }

  // Hides the list; returns nothing.
  close() {
    this.show(false);
    this.mark(-1);
  }

  // Shows the list when `on` and the field is in the page, else hides it;
  // returns nothing.
  show(on) {
    const shown = on && this.list.isConnected;
    if (shown && !this.isOpen()) {
      this.list.showPopover();
    } else if (!shown && this.isOpen()) {
      this.list.hidePopover();
    }
    this.input.setAttribute("aria-expanded", String(shown));
  }

  // Marks the option at `index` (-1 for none) as the one Enter picks, and
  // shows it; returns nothing.
  mark(index) {
    const options = this.list.children;
    this.list.querySelector("[aria-selected='true']")?.setAttribute("aria-selected", "false");
    this.active = index;
    if (index < 0) {
      this.input.removeAttribute("aria-activedescendant");
      return;
    }
    options[index].setAttribute("aria-selected", "true");
    options[index].scrollIntoView({ block: "nearest" });
    this.input.setAttribute("aria-activedescendant", options[index].id);
  }

  // Puts `column` in the text box and closes the list; returns nothing.
  pick(column) {
    this.input.value = column;
    this.close();
    this.changed();
  }

  // Answers a key in the text box: the arrows open the list or move in
  // it, Enter picks (the marked option, else the only one) and Escape
  // closes it. Returns nothing.
  key(event) {
    if (event.isComposing) {
      return;
    }
    const count = this.list.children.length;
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!this.isOpen()) {
        this.open();
        return;
      }
      const step = event.key === "ArrowDown" ? 1 : -1;
      this.mark((this.active + step + count) % count);
      return;
    }
    if (!this.isOpen() || (event.key !== "Enter" && event.key !== "Escape")) {
      return;
    }
    event.preventDefault();
    event.stopPropagation();
    if (event.key === "Escape") {
      this.close();
      return;
    }
    const index = this.active >= 0 ? this.active : count === 1 ? 0 : -1;
    if (index >= 0) {
      this.pick(this.list.children[index].dataset.column);
    } else {
      this.close();
    }
  }

  // Focuses the text box; returns nothing.
  focus() {
    this.input.focus();
  }
}
