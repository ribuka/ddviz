/*
 * The Viewer's title bar (docs/viewer-spec.md, "画面"): the `…` menu (the
 * app's menu) and the window's title, in the row of the OS caption buttons.
 * The page has the row's markup (`#titlebar`: the `…` button and the title);
 * ddcommon's caption.js and titlebar.css lay it out. In a browser (--port)
 * the row is there too, without the caption buttons, and the menu leaves out
 * its items that call the window (pywebview's JS API, which only the window
 * has).
 *
 * It imports nothing: the start screen, which no server serves, inlines it
 * (ddviewer.desktop.window). The table's page imports it, and its right-click
 * menu of a column (column_menu.js) uses its `PopupMenu`.
 */

const ASSOCIATED = ".parquet files now open in ddviewer.";
const OTHER_CHOICE =
  "Windows still opens them with the app chosen before. To change it, right-click a .parquet file, " +
  'choose "Open with", pick ddviewer and check "Always".';
const REMOVED = "The .parquet association of ddviewer was removed.";
const FAILED = "Could not change the .parquet association: ";
// The item of the association: to associate, or to remove the association.
export const ASSOCIATE = "Open .parquet files with ddviewer by default";
export const DISSOCIATE = "Stop opening .parquet files with ddviewer";

// Returns a new element of `tag` with `attributes` and `text`.
function element(tag, attributes, text = "") {
  const made = document.createElement(tag);
  for (const [name, value] of Object.entries(attributes)) {
    made.setAttribute(name, value);
  }
  made.textContent = text;
  return made;
}

/*
 * A menu that pops up at a place of the page (`show`), drawn as the title
 * bar's menus are (`.titlebar-popup`). An item is picked by a click, or
 * Enter or Space on it; Esc and a press outside close it. It opens with the
 * focus on its first item that is on.
 */
export class PopupMenu {
  // `label` names the menu; `owner` is the element that opens it (a press
  // on it does not close it: it toggles the menu itself), or null.
  constructor(label, owner = null) {
    this.label = label;
    this.owner = owner;
    this.list = null;
    this.closed = null;
    document.addEventListener("keydown", (event) => {
      if (event.key === "Escape" && this.list !== null) {
        this.close(true);
      }
    });
    document.addEventListener(
      "pointerdown",
      (event) => {
        const inside = [this.list, this.owner].some((part) => part?.contains(event.target));
        if (this.list !== null && !inside) {
          this.close(false);
        }
      },
      true,
    );
  }

  // Whether the menu is shown.
  get open() {
    return this.list !== null;
  }

  // Shows `entries` with its top left corner at (`left`, `top`), kept in
  // the window. An entry is "separator" or `{name, text, off, title,
  // run}`: `run()` is called when it is picked; `off` turns it off, with
  // `title` (or none) as its tooltip. `closed(focusBack)` is called when it
  // closes, `focusBack` true on Esc. Returns the items' buttons by name.
  show(entries, left, top, closed = () => {}) {
    this.close(false);
    this.closed = closed;
    this.list = element("div", { class: "titlebar-popup", role: "menu", "aria-label": this.label });
    const buttons = {};
    for (const entry of entries) {
      if (entry === "separator") {
        this.list.append(element("div", { class: "titlebar-separator", role: "separator" }));
        continue;
      }
      const button = element("button", { type: "button", class: "titlebar-item", role: "menuitem", "data-item": entry.name }, entry.text);
      setState(button, entry);
      button.addEventListener("click", () => {
        this.close(false);
        entry.run();
      });
      buttons[entry.name] = button;
      this.list.append(button);
    }
    document.body.append(this.list);
    const box = this.list.getBoundingClientRect();
    this.list.style.left = `${Math.max(0, Math.min(left, innerWidth - box.width))}px`;
    this.list.style.top = `${Math.max(0, Math.min(top, innerHeight - box.height))}px`;
    this.list.querySelector("button:not(:disabled)")?.focus();
    return buttons;
  }

  // Closes the menu and calls `closed(focusBack)`; returns nothing.
  close(focusBack) {
    if (this.list === null) {
      return;
    }
    this.list.remove();
    this.list = null;
    const closed = this.closed;
    this.closed = null;
    closed?.(focusBack);
  }
}

// Turns `button` on or off as `entry` says (`{off, title}`) and sets its
// text when it has one; returns nothing.
export function setState(button, entry) {
  if (entry.text !== undefined) {
    button.textContent = entry.text;
  }
  button.disabled = Boolean(entry.off);
  if (entry.off && entry.title) {
    button.title = entry.title;
  } else {
    button.removeAttribute("title");
  }
}

// Returns the items of the `…` menu to show: without the window's own
// items (`windowOnly`) outside the window (`desktop` false), and without
// a separator at either end or next to another.
export function shownItems(items, desktop) {
  const shown = [];
  for (const item of items) {
    if (item === "separator" ? shown.length > 0 && shown.at(-1) !== "separator" : desktop || !item.windowOnly) {
      shown.push(item);
    }
  }
  if (shown.at(-1) === "separator") {
    shown.pop();
  }
  return shown;
}

// Returns the title to show for `title` (`ddviewer - <path>`) where
// `fits(text)` says whether a text fits the row: the title itself when it
// fits, else with folders in the middle of the path left out as `…`, the
// drive (or the share, or the root) and the file's or folder's name kept.
// When even `<drive>…\<name>` does not fit, it is returned, and the row cuts
// its end.
export function shortenTitle(title, fits) {
  if (fits(title)) {
    return title;
  }
  const at = title.indexOf(" - ");
  if (at < 0) {
    return title;
  }
  const prefix = title.slice(0, at + 3);
  const path = title.slice(at + 3);
  const drive = path.match(/^(\\\\[^\\/]+[\\/][^\\/]+[\\/]|[A-Za-z]:[\\/]|[\\/])/)?.[0] ?? "";
  const separator = path.includes("\\") ? "\\" : "/";
  const parts = path.slice(drive.length).split(/[\\/]/).filter((part) => part !== "");
  let shortened = title;
  for (let k = 1; k < parts.length; k += 1) {
    shortened = `${prefix}${drive}…${separator}${parts.slice(k).join(separator)}`;
    if (fits(shortened)) {
      return shortened;
    }
  }
  return shortened;
}

// Shows `title` in the row's `span`, shortened to fit (`shortenTitle`) as
// the row's width changes; the whole title is the span's tooltip. Returns
// nothing.
function fitTitle(span, title) {
  span.title = title;
  const fits = (text) => {
    span.textContent = text;
    return span.scrollWidth <= span.clientWidth;
  };
  const fit = () => {
    span.textContent = shortenTitle(title, fits);
  };
  new ResizeObserver(fit).observe(span);
  fit();
}

// Builds the `…` menu of the row `bar` (`#titlebar`, with its
// `.titlebar-menu` button and its `.titlebar-title`), whose title is the
// page's. `items` lists, in their order, "separator" and `{name, text,
// open, windowOnly, runs, update}`: `open()` is called when the item is
// picked; `windowOnly` items show only in the window (`desktop`); `runs`
// items are off while a transform or a save runs; `update()`, when given,
// is awaited each time the menu opens and returns `{text, off, title}`
// (`associationItem`), the item off until it answers. Returns
// `{setRunning(on), setOff(name, reason)}`: while `on`, the `runs` items
// are off; while `reason` is a text, the item `name` is off with it as its
// title (null turns it on).
export function mountAppMenu(bar, items, desktop = document.documentElement.classList.contains("desktop")) {
  const button = bar.querySelector(".titlebar-menu");
  fitTitle(bar.querySelector(".titlebar-title"), document.title);
  const shown = shownItems(items, desktop);
  const menu = new PopupMenu("Menu", button);
  let running = false;
  // The reason each item is off for, by its name.
  const reasons = new Map();
  // The buttons of the items while the menu is open, by name.
  let buttons = {};

  // Returns an item as the menu shows it now.
  function entry(item) {
    if (item === "separator") {
      return item;
    }
    const reason = reasons.get(item.name) ?? null;
    const off = (running && item.runs) || reason !== null || Boolean(item.update);
    return { name: item.name, text: item.text, off, title: reason, run: item.open };
  }

  async function open() {
    const box = button.getBoundingClientRect();
    button.setAttribute("aria-expanded", "true");
    buttons = menu.show(shown.map(entry), box.left, box.bottom, (focusBack) => {
      button.setAttribute("aria-expanded", "false");
      if (focusBack) button.focus();
    });
    const opened = buttons;
    for (const item of shown.filter((item) => item !== "separator" && item.update)) {
      const state = await item.update();
      if (menu.open && buttons === opened) {
        setState(opened[item.name], state);
      }
    }
  }

  // Turns the open menu's items on or off as `running` and the reasons
  // say now (those with `update` keep their own state); returns nothing.
  function refresh() {
    if (!menu.open) return;
    for (const item of shown) {
      if (item !== "separator" && !item.update) {
        setState(buttons[item.name], entry(item));
      }
    }
  }
  button.addEventListener("click", () => {
    if (menu.open) {
      menu.close(false);
    } else {
      open();
    }
  });
  return {
    setRunning(on) {
      running = Boolean(on);
      refresh();
    },
    setOff(name, reason) {
      reasons.set(name, reason);
      refresh();
    },
  };
}

// Returns the text of the association's item and whether it is on, for
// the window's `state` (`association_state()`; null when it could not be
// read): `{text, off, title}`.
export function associationEntry(state) {
  const text = state?.associated ? DISSOCIATE : ASSOCIATE;
  if (state === null) {
    return { text, off: true, title: null };
  }
  return { text, off: Boolean(state.unavailable), title: state.unavailable ?? null };
}

// Returns the dialog's text for the answer of `associate()` (`associating`
// true) or `dissociate()`: `{error}` holds the OS's error, and
// `{other_choice}` the app Windows still opens .parquet with.
export function resultMessage(associating, answer) {
  if (answer.error) {
    return FAILED + answer.error;
  }
  if (!associating) {
    return REMOVED;
  }
  return answer.other_choice ? `${ASSOCIATED}\n${OTHER_CHOICE}` : ASSOCIATED;
}

// Shows `message` in the result dialog (OK, or Esc, closes it), made once
// in the body; returns nothing.
function tell(message) {
  let dialog = document.querySelector("dialog.viewer-menu-dialog");
  if (dialog === null) {
    dialog = element("dialog", { class: "viewer-menu-dialog" });
    const form = element("form", { method: "dialog" });
    form.append(element("button", { type: "submit" }, "OK"));
    dialog.append(element("p", { class: "viewer-menu-message" }), form);
    document.body.append(dialog);
  }
  dialog.querySelector(".viewer-menu-message").textContent = message;
  dialog.showModal();
}

// Returns the `…` menu's item of the .parquet association: each time the
// menu opens it asks the window whether .parquet is associated
// (`association_state()`) and offers to associate or to remove it; when
// picked, it calls `associate()` or `dissociate()` and tells the result in
// a dialog. `api` returns the window's API (undefined outside the window).
export function associationItem(api = () => window.pywebview?.api) {
  let associated = false;
  return {
    name: "association",
    text: ASSOCIATE,
    windowOnly: true,
    async update() {
      let state;
      try {
        state = (await api()?.association_state()) ?? null;
      } catch {
        state = null;
      }
      associated = Boolean(state?.associated);
      return associationEntry(state);
    },
    async open() {
      const associating = !associated;
      let message;
      try {
        const answer = await (associating ? api().associate() : api().dissociate());
        message = resultMessage(associating, answer);
      } catch (error) {
        message = FAILED + String(error?.message ?? error);
      }
      tell(message);
    },
  };
}
