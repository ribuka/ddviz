// The state of the page that a graph tab keeps while another tab is shown
// (docs/spec/ui-state.md, "グラフのタブ"): its shape, its drawing settings
// committed, and its filters replaced by another tab's. Pure: the page
// (app.js) takes the state out of the page and puts it back.
import { SettingsHistory } from "./history.js";
import { ZoneHistory } from "./zonehistory.js";

// The table's drawer of a new tab: hidden, at its height.
const NO_TABLE = { hidden: true, kind: "selection", state: "open", started: false, height: "", scroll: null };

// Returns the state of the page of a new tab whose first step of undo and
// redo is `settings`, with a copy of the view, the lock, the legend's
// inactive levels and the table's drawer of the state `from`, or none (the
// whole figure, unlocked, every level active, no table). Its edit not
// committed is none, and its zones' history empty.
//
// The state of a tab is `{history, shownOverride, pending, pendingIndex,
// view, axisRanges, legend, table, zoneHistory}`: its `SettingsHistory` and
// the settings shown of a step applied without the flag columns removed
// (app.js's `shownOverride`), its edit not committed (drawing settings, or
// null) with the step of undo or redo it goes to (or null), its view and
// selection (app.js's `keptView`), the lock and the axes set by hand
// (`AxisRanges.snapshot`), the legend's inactive levels (`Legend.state`),
// the table's drawer (`SelectionTable.place`) and its `ZoneHistory`.
export function tabPage(settings, from = null) {
  const history = new SettingsHistory();
  history.push(settings);
  return {
    history,
    shownOverride: null,
    pending: null,
    pendingIndex: null,
    view: structuredClone(from?.view ?? null),
    axisRanges: from ? structuredClone(from.axisRanges) : { frozen: false, manual: new Set() },
    legend: from?.legend ? structuredClone(from.legend) : null,
    table: { ...(from?.table ?? NO_TABLE) },
    zoneHistory: new ZoneHistory(),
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
