// The state of the page that a graph tab keeps while another tab is shown
// (docs/spec/ui-state.md, "グラフのタブ"): its shape, its drawing settings
// committed, and its filters replaced by another tab's. Pure: the page
// (app.js) shows the state of one tab at a time (its `page`), writes into it
// what it keeps when another tab is shown, and replaces it with that tab's.
// Its edit not committed, view and result kept mean something only while
// the tab is not shown.
import { SettingsHistory } from "./history.js";
import { ZoneHistory } from "./zonehistory.js";

// The table's drawer of a new tab: hidden, at its height.
const NO_TABLE = { hidden: true, kind: "selection", state: "open", started: false, height: "", scroll: null, all: null };

// Returns the state of the page of a new tab whose first step of undo and
// redo is `settings`, with a copy of the view, the lock, the legend's
// inactive levels and the table's drawer of the state `from`, or none (the
// whole figure, unlocked, every level active, no table). Its edit not
// committed is none, its zones' history empty, and it keeps no result.
//
// The state of a tab is `{history, shownOverride, pending, pendingIndex,
// view, axisRanges, legend, table, zoneHistory, kept}`: its `SettingsHistory` and
// the settings shown of a step applied without the flag columns removed
// (`{step, settings}`, or null; app.js's `page.shownOverride`), its edit not
// committed (drawing settings, or null) with the step of undo or redo it
// goes to (or null), its view and selection (app.js's `keptView`), the lock
// and the axes set by hand (`AxisRanges.snapshot`), the legend's inactive
// levels (`Legend.state`), the table's drawer (`SelectionTable.place`), its
// `ZoneHistory`, and the result it keeps to draw again (`keptOf` of
// plotstate.js, or null). `pending`, `pendingIndex`, `view` and `kept` mean
// something only while the tab is not shown: the page sets them when it
// leaves the tab and drops them once it has shown it again (app.js's
// `keepPage`, `enterPage`).
export function tabPage(settings, from = null) {
  const history = new SettingsHistory();
  history.push(settings);
  return newPage(history, from);
}

// Returns the state of the page of a new tab without a step whose edit not
// committed is `settings` (a file of the drawing settings opened in a new
// tab): shown, they are applied as an edit by hand, and their result is its
// first step. Its view and the rest are none, as `tabPage`'s without `from`.
export function editedPage(settings) {
  return { ...newPage(new SettingsHistory(), null), pending: structuredClone(settings) };
}

// Returns the state of the page of the first tab, or of a browser's page:
// no step yet, and the rest as `editedPage`'s without its edit.
export function blankPage() {
  return newPage(new SettingsHistory(), null);
}

// Returns the state of the page of a new tab of `history`, as `tabPage`.
function newPage(history, from) {
  return {
    history,
    shownOverride: null,
    pending: null,
    pendingIndex: null,
    view: structuredClone(from?.view ?? null),
    axisRanges: from ? structuredClone(from.axisRanges) : { frozen: false, manual: new Set() },
    legend: from?.legend ? structuredClone(from.legend) : null,
    // The table of every row registered is the tab copied's on the server.
    table: { ...(from?.table ?? NO_TABLE), all: null },
    zoneHistory: new ZoneHistory(),
    kept: null,
  };
}

// Returns a copy of the drawing settings committed of a tab's state: those
// of its step shown, as shown (`shownOverride`), or null before the first.
export function committedOf(page) {
  const step = page.history.steps[page.history.index];
  if (!step) return null;
  return structuredClone(page.shownOverride?.step === step ? page.shownOverride.settings : step.settings);
}

// Replaces the filters of a tab's state with `entries` (`filterSettings`):
// its settings committed with them become a step after the one shown, and
// its edit not committed takes them too. Returns whether a step was added.
export function replaceFilters(page, entries) {
  const settings = committedOf(page);
  if (page.pending) page.pending = { ...page.pending, filters: structuredClone(entries) };
  if (!settings) return false;
  return page.history.push({ ...settings, filters: structuredClone(entries) });
}
