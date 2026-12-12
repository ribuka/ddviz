// The activity bar at the left edge (`#activity`): its buttons open and fold
// the left pane (`LeftPane`) and set the filter pane's state (`FilterPane`)
// together, as three states of the left pane (docs/spec.md, "左の欄"):
// "columns" (open, the filter pane under the column list, or folded to its
// head), "filters" (open, the filter pane maximized) and "closed". The
// button of the state shows a line of the accent; the filter button shows
// the number of cards, orange while a condition is set, and takes a column
// dropped on it as the filter pane does. While the pane is closed with a
// condition set, the conditions show in words under the buttons. The gear
// opens Preferences in the window (`window.ddvizOpenPreferences` of
// titlebar.js); a browser has no gear. The table button opens and folds or
// hides the drawer of the table (`SelectionTable.toggle`, Issue #545): the
// selected rows when there is a selection, else every row that passes the
// local filter; it shows the line of the accent while the drawer is open
// and leaves the left pane as it is.
import { counted } from "./plural.js";

// The state each button moves the left pane to, from each state.
const NEXT = {
  filters: { columns: "filters", filters: "closed", closed: "filters" },
  columns: { columns: "closed", filters: "columns", closed: "columns" },
};

// Returns the left pane's state: "closed" while it is folded (`collapsed`),
// else "filters" while the filter pane is "maximized", else "columns" (the
// filter pane "open" or "collapsed").
export function leftState(collapsed, filterState) {
  if (collapsed) return "closed";
  return filterState === "maximized" ? "filters" : "columns";
}

// Returns the state the button `button` ("columns" or "filters") moves the
// left pane in `state` to.
export function nextLeftState(state, button) {
  return NEXT[button][state];
}

// Returns how the filter button's badge shows `cards` cards, `active` of
// which set a condition: `{text, filtered}`, or null for no badge.
export function filterBadge(cards, active) {
  if (cards === 0) return null;
  return { text: String(cards), filtered: active > 0 };
}

// Returns the conditions in words for the closed pane ("2 filters: g1:
// 3/10, x: −2 – 5"), from `count` conditions and their `text`
// (`FilterPane.summaryText`), or null without a condition.
export function filterSummary(count, text) {
  return count ? `${counted(count, "filter")}: ${text}` : null;
}

// Returns the label of the table button: what it opens, the selected rows
// when there is a selection (`selected`), else every row.
export function tableButtonLabel(selected) {
  return selected ? "Open the table of the selected rows" : "Open the table (all filtered rows)";
}

export class ActivityBar {
  // `root` is the bar; `leftPane` the left pane it opens and folds.
  constructor(root, leftPane) {
    this.root = root;
    this.leftPane = leftPane;
    this.filterPane = null;
    this.columns = root.querySelector(".activity-columns");
    this.filters = root.querySelector(".activity-filters");
    this.badge = root.querySelector(".activity-badge");
    this.table = root.querySelector(".activity-table");
    // Opens and folds or hides the table; set by the app
    // (`SelectionTable.toggle`).
    this.onTable = () => {};
    this.summary = root.querySelector(".activity-summary");
    this.conditions = 0;
    this.columns.addEventListener("click", () => this.press("columns"));
    this.filters.addEventListener("click", () => this.press("filters"));
    this.summary.addEventListener("click", () => this.press("filters"));
    this.table.addEventListener("click", () => this.onTable());
    this.setTable(false, false);
    this.attachPreferences(root.querySelector(".activity-preferences"));
  }

  // Connects the filter pane, made after the bar (its summary comes to
  // `setFilter` from its constructor on): the bar follows its state, whatever
  // changes it (▲▼, a double click on its head, a card added to its head),
  // and its button takes a column dropped on it.
  attach(filterPane) {
    this.filterPane = filterPane;
    filterPane.root.addEventListener("statechange", () => this.sync());
    filterPane.acceptDrop(this.filters);
    this.sync();
  }

  // The left pane's state now.
  state() {
    return leftState(this.leftPane.collapsed(), this.filterPane.state);
  }

  // Moves the left pane as the button `button` does. Back to "columns", the
  // filter pane opens; closed, it keeps its state.
  press(button) {
    const next = nextLeftState(this.state(), button);
    this.leftPane.setCollapsed(next === "closed");
    if (next === "columns") this.filterPane.setState("open");
    if (next === "filters") this.filterPane.setState("maximized");
    this.sync();
  }

  // Shows the filter's cards and conditions: `count` conditions, `text` in
  // words (`FilterPane.updateSummary`), `cards` cards.
  setFilter(count, text, cards) {
    const badge = filterBadge(cards, count);
    this.badge.hidden = badge === null;
    this.badge.textContent = badge?.text ?? "";
    this.badge.classList.toggle("filtered", Boolean(badge?.filtered));
    const words = filterSummary(count, text);
    this.summary.textContent = words ?? "";
    this.summary.title = words ?? "";
    this.conditions = count;
    if (this.filterPane) this.sync();
  }

  // Marks the button of the state, and shows the conditions while closed.
  sync() {
    const state = this.state();
    this.columns.setAttribute("aria-pressed", String(state === "columns"));
    this.filters.setAttribute("aria-pressed", String(state === "filters"));
    this.summary.hidden = state !== "closed" || this.conditions === 0;
  }

  // Shows the table button pressed while the drawer of the table is open
  // (`opened`), and labels it by whether there is a selection (`selected`).
  setTable(opened, selected) {
    this.table.setAttribute("aria-pressed", String(opened));
    const label = tableButtonLabel(selected);
    this.table.title = label;
    this.table.setAttribute("aria-label", label);
  }

  // The gear: Preferences in the window, given the focus back once closed;
  // none in a browser, which cannot save them.
  attachPreferences(gear) {
    gear.hidden = !document.documentElement.classList.contains("desktop");
    gear.addEventListener("click", async () => {
      await window.ddvizOpenPreferences();
      gear.focus();
    });
  }
}
