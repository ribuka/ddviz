// The parts shared by the right-click menus, which open at the mouse
// (plotmenu.js, axismenu.js, scalemenu.js, shapemenu.js, smoothmenu.js,
// zonemenu.js, wrapmenu.js, columnmenu.js), and the popups that open under a
// button (columns.js, filters.js, datamenu.js, saves.js): opening and closing
// a popup, placing it in the window, and the items, headings, separators and
// typed integer fields of a menu.
import { plainEnter } from "./keys.js";

// The margin kept between a popup and the window's edges, in px.
export const EDGE = 4;

// Places `element` (already in the document) with its top left at (x, y),
// moved so that it stays EDGE px inside the window.
export function placeAt(element, x, y) {
  const { innerWidth, innerHeight } = window;
  const rect = element.getBoundingClientRect();
  element.style.left = `${Math.max(EDGE, Math.min(x, innerWidth - rect.width - EDGE))}px`;
  element.style.top = `${Math.max(EDGE, Math.min(y, innerHeight - rect.height - EDGE))}px`;
}

// Places `element` (already in the document) under `anchor`, `gap` px
// below it, its left edge at the anchor's left (align "left") or its right
// edge at the anchor's right (align "right"); above the anchor when the
// window has no room below. It stays EDGE px inside the window.
export function placeUnder(element, anchor, { align = "left", gap = 2 } = {}) {
  const { innerWidth, innerHeight } = window;
  const r = anchor.getBoundingClientRect();
  const { width, height } = element.getBoundingClientRect();
  const left = align === "right" ? r.right - width : r.left;
  const below = r.bottom + gap;
  const top = below + height <= innerHeight - EDGE ? below : r.top - gap - height;
  element.style.left = `${Math.max(EDGE, Math.min(left, innerWidth - width - EDGE))}px`;
  element.style.top = `${Math.max(EDGE, Math.min(top, innerHeight - height - EDGE))}px`;
}

// Every popup made (`Popup.anyOpen`).
const popups = new Set();

// A popup of one module, open or closed. It closes on a press outside the
// element, outside the anchor it was opened under and outside every element
// `inside()` returns, and on Escape.
export class Popup {
  #element = null;
  #anchor = null;
  #onClose;

  constructor({ onClose = () => {}, inside = () => [] } = {}) {
    this.#onClose = onClose;
    popups.add(this);
    window.addEventListener("pointerdown", (event) => {
      if (!this.#element || this.#element.contains(event.target)) return;
      if (this.#anchor?.contains(event.target)) return;
      if (inside().some((other) => other?.contains(event.target))) return;
      this.close();
    });
    window.addEventListener("keydown", (event) => {
      if (event.key === "Escape") this.close();
    });
  }

  // The open element, or null.
  get element() {
    return this.#element;
  }

  // The anchor of the popup opened with `openUnder`, or null.
  get anchor() {
    return this.#anchor;
  }

  // Closes the popup open, appends `element` to the page and places it at
  // the mouse of `event`.
  open(element, event) {
    this.close();
    document.body.append(element);
    placeAt(element, event.clientX, event.clientY);
    this.#element = element;
  }

  // Closes the popup open, appends `element` to the page and places it
  // under `anchor` (`placeUnder`). An anchor in a `<dialog>` gets it in that
  // dialog, so that it shows over the modal dialog (its top layer). A press
  // on `anchor` does not close it: the anchor's own click decides (see
  // `anchor`).
  openUnder(element, anchor, options = {}) {
    this.close();
    (anchor.closest("dialog") ?? document.body).append(element);
    placeUnder(element, anchor, options);
    this.#element = element;
    this.#anchor = anchor;
  }

  // Whether a popup of any module is open (its element still in the page).
  static anyOpen() {
    return [...popups].some((popup) => popup.#element?.isConnected);
  }

  // Removes the element if open, then calls `onClose` (also when closed).
  close() {
    this.#element?.remove();
    this.#element = null;
    this.#anchor = null;
    this.#onClose();
  }
}

// Returns a button.scale-menu-item with `text`; class `checked` when
// `checked`, `disabled` when `disabled`, and the tooltip `title` (null for
// none); a click calls `onPick()`. It does
// not close the menu: `onPick` does when it should.
export function menuItem(text, onPick, { checked = false, disabled = false, title = null } = {}) {
  const row = document.createElement("button");
  row.type = "button";
  row.className = "scale-menu-item";
  row.classList.toggle("checked", checked);
  row.disabled = disabled;
  if (title) row.title = title;
  row.textContent = text;
  row.addEventListener("click", () => onPick());
  return row;
}

// Returns a div.scale-menu-heading with `text`.
export function menuHeading(text) {
  const head = document.createElement("div");
  head.className = "scale-menu-heading";
  head.textContent = text;
  return head;
}

// Returns a div.scale-menu-separator.
export function menuSeparator() {
  const gap = document.createElement("div");
  gap.className = "scale-menu-separator";
  return gap;
}

// Returns a form.scale-menu-count of a number typed in a menu (an integer
// unless `parse` takes others; `inputMode` is the field's keyboard): a draft
// until Enter or its apply button, which closing the menu any other way drops.
// `id` and `label` name its field, `value` is the number applied (null for
// none); `parse(text)` returns the number of a text or null for a wrong one,
// for which `error` shows beside the field and nothing is applied. A `note`
// (or null) turns the form off and shows instead. `onApply` gets a valid
// number.
export function integerForm({ id, label: text, value, parse, error: message, note, onApply, inputMode = "numeric" }) {
  const form = document.createElement("form");
  form.className = "scale-menu-count";
  form.noValidate = true;
  const input = document.createElement("input");
  input.type = "text";
  input.inputMode = inputMode;
  input.id = id;
  input.className = "scale-menu-count-input";
  input.autocomplete = "off";
  input.value = value === null ? "" : String(value);
  const label = document.createElement("label");
  label.htmlFor = input.id;
  label.textContent = text;
  const apply = document.createElement("button");
  apply.type = "submit";
  apply.className = "scale-menu-count-apply";
  apply.textContent = "Apply";
  const error = document.createElement("div");
  error.className = "scale-menu-count-error";
  error.setAttribute("role", "alert");
  error.hidden = true;
  const field = document.createElement("div");
  field.className = "scale-menu-count-field";
  field.append(label, input, apply);
  form.append(field, error);

  if (note) {
    input.disabled = true;
    apply.disabled = true;
    error.textContent = note;
    error.className = "scale-menu-count-note";
    error.removeAttribute("role");
    error.hidden = false;
  }
  input.addEventListener("input", () => {
    if (!note) error.hidden = true;
  });
  const submit = () => {
    if (note) return;
    const parsed = parse(input.value);
    if (parsed === null) {
      error.textContent = message;
      error.hidden = false;
      // The error makes the menu taller: keep it in the window.
      const menu = form.closest(".scale-menu");
      if (menu) {
        const { left, top } = menu.getBoundingClientRect();
        placeAt(menu, left, top);
      }
      input.focus();
      return;
    }
    onApply(parsed);
  };
  form.addEventListener("submit", (event) => {
    event.preventDefault();
    submit();
  });
  input.addEventListener("keydown", (event) => {
    if (!plainEnter(event)) return;
    event.preventDefault();
    submit();
  });
  return form;
}
