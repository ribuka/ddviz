// The row of the tabs in the window's title bar (docs/spec/ui-state.md,
// "グラフのタブ"): a tab for each of `GraphTabs` (tabs.js), `+` after them
// and room to grab the window right of it. The Table tab, first, shows a
// table's icon alone, and has no ×, menu, rename nor drag. A graph tab
// shows its name and × while shown or hovered (never on the last one); a
// double click or `Rename` of its right-click menu edits its name in place,
// and a drag moves it along the row. A click shows a tab; Ctrl+Tab and
// Ctrl+Shift+Tab show the next and the previous one. The page (app.js)
// shows, adds, copies and closes the tabs' graphs.
import { MAX_NAME, dropIndex } from "./tabs.js";
import { Popup, menuItem, menuSeparator } from "./popup.js";
import { keyTaken } from "./undo.js";

// How far a press on a tab moves before it drags the tab, in CSS px.
export const DRAG_START = 5;

const TABLE =
  '<svg viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><rect x="1.5" y="2.5" width="13" height="11" rx="1" fill="none" stroke="currentColor" stroke-width="1.3"/><path d="M1.5 6h13M1.5 9.5h13M6 6v7.5" fill="none" stroke="currentColor" stroke-width="1.3"/></svg>';
const CLOSE =
  '<svg viewBox="0 0 16 16" width="10" height="10" aria-hidden="true"><path d="M4 4l8 8M12 4l-8 8" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"/></svg>';
const ADD =
  '<svg viewBox="0 0 16 16" width="12" height="12" aria-hidden="true"><path d="M8 3v10M3 8h10" stroke="currentColor" stroke-width="1.5" stroke-linecap="round"/></svg>';

// The right-click menu of a tab.
const tabMenu = new Popup();

export class TabStrip {
  // `root` is the title bar's place of the row (`.titlebar-tabs`), `tabs`
  // the `GraphTabs`. `page` carries out what changes the graph shown:
  // `show(id)`, `add()`, `duplicate(id)` and `close(id)`; `blocked()` says
  // whether the tabs take nothing now (a conversion's overlay, a tab being
  // shown). The first tab starts at the left edge of `start` (the graph's
  // column), and follows it as the left pane's width changes (`align`).
  constructor(root, tabs, page, start) {
    this.root = root;
    this.tabs = tabs;
    this.page = page;
    // Room left of the first tab, which drags the window; it gives way
    // before the tabs shrink (titlebar.css).
    this.lead = document.createElement("div");
    this.lead.className = "titlebar-tab-lead";
    this.list = document.createElement("div");
    this.list.className = "titlebar-tablist";
    this.list.setAttribute("role", "tablist");
    this.list.setAttribute("aria-label", "Graph tabs");
    this.addButton = document.createElement("button");
    this.addButton.type = "button";
    this.addButton.className = "titlebar-tab-add";
    this.addButton.innerHTML = ADD;
    this.addButton.addEventListener("click", () => {
      if (!this.page.blocked() && this.tabs.canAdd) this.page.add();
    });
    // Room to grab the window by, right of `+`.
    const space = document.createElement("div");
    space.className = "titlebar-tab-space";
    this.root.replaceChildren(this.lead, this.list, this.addButton, space);
    // The column's width changes whenever its left edge moves: the left
    // pane dragged, folded or opened.
    new ResizeObserver(() => this.align(start)).observe(start);
    // The tab whose name is being edited (`rename`), or null.
    this.renaming = null;
    // The press on a tab that may drag it (`attachDrag`), or null.
    this.press = null;
    document.addEventListener("keydown", (event) => this.onKey(event));
    this.render();
  }

  // Draws the tabs again as `tabs` has them, and `+` as it can add; not
  // while a name is edited or a tab pressed, whose elements stay. A tab
  // focused keeps the focus in its new element.
  render() {
    if (this.renaming !== null || this.press !== null) return;
    const focused = this.list.contains(document.activeElement)
      ? document.activeElement.closest(".titlebar-tab")?.dataset.id
      : undefined;
    this.list.replaceChildren(...this.tabs.list.map((tab) => (tab.kind === "table" ? this.tableElement(tab) : this.tabElement(tab))));
    if (focused !== undefined) this.list.querySelector(`.titlebar-tab[data-id="${focused}"]`)?.focus();
    const full = this.tabs.max !== null && !this.tabs.canAdd;
    const label = full ? `Up to ${this.tabs.max} tabs (plot.max_tabs)` : "New tab";
    this.addButton.title = label;
    this.addButton.setAttribute("aria-label", label);
    this.addButton.disabled = !this.tabs.canAdd || this.page.blocked();
  }

  // Widens the room left of the first tab to reach the left edge of
  // `start`; none when the edge is left of where the row begins (the left
  // pane folded).
  align(start) {
    const gap = start.getBoundingClientRect().left - this.lead.getBoundingClientRect().left;
    this.lead.style.flexBasis = `${Math.max(0, gap)}px`;
  }

  // Returns the element of a tab that `tab` names, shown by a click,
  // Enter or Space.
  baseElement(tab) {
    const element = document.createElement("div");
    element.className = "titlebar-tab";
    element.dataset.id = String(tab.id);
    element.setAttribute("role", "tab");
    const shown = tab.id === this.tabs.shown;
    element.setAttribute("aria-selected", String(shown));
    element.tabIndex = shown ? 0 : -1;
    element.title = tab.name;
    element.setAttribute("aria-label", tab.name);
    element.addEventListener("click", (event) => {
      if (event.target.closest(".titlebar-tab-close, input")) return;
      this.show(tab.id);
    });
    element.addEventListener("keydown", (event) => {
      if ((event.key === "Enter" || event.key === " ") && event.target === element) {
        event.preventDefault();
        this.show(tab.id);
      }
    });
    return element;
  }

  // Returns the element of the Table tab: its icon alone, and a right click
  // opens no menu.
  tableElement(tab) {
    const element = this.baseElement(tab);
    element.classList.add("titlebar-tab-table");
    element.innerHTML = TABLE;
    element.addEventListener("contextmenu", (event) => event.preventDefault());
    return element;
  }

  // Returns the element of the graph `tab`, with × when it can close.
  tabElement(tab) {
    const element = this.baseElement(tab);
    const name = document.createElement("span");
    name.className = "titlebar-tab-name";
    name.textContent = tab.name;
    element.append(name);
    if (this.tabs.closable(tab.id)) {
      const close = document.createElement("button");
      close.type = "button";
      close.className = "titlebar-tab-close";
      close.title = "Close tab";
      close.setAttribute("aria-label", "Close tab");
      close.tabIndex = -1;
      close.innerHTML = CLOSE;
      close.addEventListener("click", (event) => {
        event.stopPropagation();
        this.close(tab.id);
      });
      element.append(close);
    }
    element.addEventListener("dblclick", (event) => {
      if (!event.target.closest(".titlebar-tab-close")) this.rename(tab.id);
    });
    element.addEventListener("contextmenu", (event) => {
      event.preventDefault();
      this.openMenu(tab.id, event);
    });
    this.attachDrag(element, tab.id);
    return element;
  }

  // Shows the tab `id`, unless it is shown or the tabs take nothing now.
  show(id) {
    if (id !== this.tabs.shown && !this.page.blocked()) this.page.show(id);
  }

  // Closes the tab `id`, unless it cannot close or the tabs take nothing now.
  close(id) {
    if (this.tabs.closable(id) && !this.page.blocked()) this.page.close(id);
  }

  // Opens the right-click menu of the tab `id` at the mouse of `event`.
  openMenu(id, event) {
    const menu = document.createElement("div");
    menu.className = "scale-menu tab-menu";
    menu.setAttribute("role", "menu");
    const pick = (action) => () => {
      tabMenu.close();
      action();
    };
    const blocked = this.page.blocked();
    menu.append(
      menuItem("Rename", pick(() => this.rename(id))),
      menuItem(
        "Duplicate",
        pick(() => this.page.duplicate(id)),
        { disabled: blocked || !this.tabs.canAdd },
      ),
      menuSeparator(),
      menuItem("Close", pick(() => this.close(id)), { disabled: blocked || !this.tabs.closable(id) }),
    );
    for (const item of menu.querySelectorAll(".scale-menu-item")) item.setAttribute("role", "menuitem");
    tabMenu.open(menu, event);
  }

  // Edits the name of the tab `id` in a box in its place: Enter or leaving
  // the box takes the name (a blank one leaves it), Escape leaves it.
  rename(id) {
    const element = this.list.querySelector(`.titlebar-tab[data-id="${id}"]`);
    const tab = this.tabs.get(id);
    if (!element || !tab) return;
    const box = document.createElement("input");
    box.type = "text";
    box.className = "titlebar-tab-input";
    box.value = tab.name;
    box.maxLength = MAX_NAME;
    box.setAttribute("aria-label", "Tab name");
    let done = false;
    const finish = (take) => {
      if (done) return;
      done = true;
      this.renaming = null;
      if (take) this.tabs.rename(id, box.value);
      this.render();
      this.list.querySelector(`.titlebar-tab[data-id="${id}"]`)?.focus();
    };
    box.addEventListener("keydown", (event) => {
      if (event.key === "Enter") finish(true);
      else if (event.key === "Escape") finish(false);
      else return;
      event.preventDefault();
      event.stopPropagation();
    });
    box.addEventListener("blur", () => finish(true));
    this.renaming = id;
    element.querySelector(".titlebar-tab-name").replaceWith(box);
    box.focus();
    box.select();
  }

  // Moves the tab `id` along the row by a drag that starts DRAG_START px
  // from the press: the tab follows the pointer, and goes where it is let
  // go (`dropIndex`); let go off the row, it goes back. The tab's `no-drag`
  // keeps the window still.
  attachDrag(element, id) {
    element.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || event.target.closest(".titlebar-tab-close, input")) return;
      this.press = { id, x: event.clientX, dragging: false };
      element.setPointerCapture(event.pointerId);
    });
    element.addEventListener("pointermove", (event) => {
      const press = this.press;
      if (press?.id !== id) return;
      const dx = event.clientX - press.x;
      if (!press.dragging) {
        if (Math.abs(dx) < DRAG_START || this.page.blocked()) return;
        press.dragging = true;
        element.classList.add("dragging");
      }
      element.style.transform = `translateX(${dx}px)`;
    });
    const end = (event, drop) => {
      const press = this.press;
      if (press?.id !== id) return;
      this.press = null;
      if (!press.dragging) return;
      element.classList.remove("dragging");
      // The click that ends the drag does not show the tab.
      element.addEventListener("click", (e) => e.stopImmediatePropagation(), { capture: true, once: true });
      if (drop && this.onRow(event)) {
        const tabs = [...this.list.querySelectorAll(".titlebar-tab")];
        const from = tabs.indexOf(element);
        element.style.transform = "";
        const centers = tabs.map((t) => {
          const box = t.getBoundingClientRect();
          return box.left + box.width / 2;
        });
        this.tabs.move(from, dropIndex(centers, from, event.clientX));
      }
      this.render();
    };
    element.addEventListener("pointerup", (event) => end(event, true));
    element.addEventListener("pointercancel", (event) => end(event, false));
  }

  // Whether the pointer of `event` is over the row of the tabs.
  onRow(event) {
    const box = this.list.getBoundingClientRect();
    return event.clientX >= box.left && event.clientX <= box.right && event.clientY >= box.top && event.clientY <= box.bottom;
  }

  // Ctrl+Tab shows the tab right of the one shown, Ctrl+Shift+Tab the one
  // left of it, round from one end to the other; not while `keyTaken`.
  onKey(event) {
    if (event.key !== "Tab" || !event.ctrlKey || event.altKey || event.metaKey || keyTaken(event)) return;
    event.preventDefault();
    this.show(this.tabs.beside(event.shiftKey ? -1 : 1).id);
  }
}
