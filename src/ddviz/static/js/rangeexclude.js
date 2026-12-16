// The rows flagged out of the automatic ranges (docs/spec/axes.md, "自動範囲から
// 除外する行"): the flag of the selected rows that marks them
// (`ddviz.shared.scatter.RANGE_EXCLUDED`), what Exclude and Include send to
// `POST /api/flags/selection`, why they cannot be pressed, the toast of each,
// and the key of the rows the automatic ranges of a result were found among.
// The page (app.js) sends them from the ⋮ menu of the table's bar
// (selectionmenu.js).
import { filtersKey } from "./filters.js";
import { errorText } from "./notice.js";
import { selectionFlagBlocked } from "./selectionflagdialog.js";
import { tabHeaders } from "./tabrequest.js";

// The flag, the value of the rows left out and that of the others
// (`ddviz.shared.scatter.RANGE_EXCLUDED`, `RANGE_EXCLUDED_LABEL`,
// `RANGE_INCLUDED_LABEL`).
export const RANGE_EXCLUDED = "range_excluded";
export const RANGE_EXCLUDED_LABEL = "excluded";
export const RANGE_INCLUDED_LABEL = "included";
// The items of the ⋮ menu.
export const EXCLUDE_ITEM = "Exclude selection from auto range";
export const INCLUDE_ITEM = "Include selection in auto range";
const NOTHING_EXCLUDED = "No rows are excluded from the automatic ranges";

// Returns the body of `POST /api/flags/selection` that paints the selected
// rows out of the automatic ranges (`include` false), making the flag when
// there is none, or back into them (`include` true).
export function exclusionBody(include) {
  return include
    ? { label: RANGE_INCLUDED_LABEL, base: null, name: RANGE_EXCLUDED }
    : { label: RANGE_EXCLUDED_LABEL, base: RANGE_INCLUDED_LABEL, name: RANGE_EXCLUDED };
}

// Returns whether `flags` (`/api/columns`' `flags`, by name) hold the flag
// as a flag of the selected rows.
export function hasExclusion(flags) {
  return Object.hasOwn(flags, RANGE_EXCLUDED) && flags[RANGE_EXCLUDED].kind === "selection";
}

// Returns why Exclude (`include` false) or Include cannot be pressed now,
// the reasons joined by `, `, or "" when it can: those of a flag of the
// selected rows (`selectionFlagBlocked` of `state`), and for Include no
// flag of the rows left out among `flags()` (`/api/columns`' last `flags`).
export function exclusionBlocked(include, state, flags) {
  const reasons = [selectionFlagBlocked(state)];
  if (include && !hasExclusion(flags())) reasons.push(NOTHING_EXCLUDED);
  return reasons.filter((reason) => reason !== "").join(", ");
}

// Returns the toast told once Exclude (`include` false) or Include is done.
export function exclusionToast(include) {
  return include ? "Returned the selected rows to the automatic ranges" : "Excluded the selected rows from the automatic ranges";
}

// Sends Exclude (`include` false) or Include (`exclusionBody`). Returns null
// once painted, or the text of the refusal (the server's `detail`). Throws
// what `fetch` throws.
export async function sendExclusion(include) {
  const response = await fetch("/api/flags/selection", {
    method: "POST",
    headers: tabHeaders({ "Content-Type": "application/json" }),
    body: JSON.stringify(exclusionBody(include)),
  });
  return response.ok ? null : errorText(await response.text(), response.status);
}

// Returns the key of the rows automatic ranges are found among: the local
// filter (`filtersKey`) and whether the rows flagged out of them are left
// out. The page's is of its filter and the exclusion in effect; a result's
// (`resultRowsKey`) of those it was aggregated with.
export function rowsKey(filters, excluded) {
  return JSON.stringify([filtersKey(filters), Boolean(excluded)]);
}

// Returns the key of the rows a result's automatic ranges were found among,
// from its meta (`filters`, `range_exclude`).
export function resultRowsKey(meta) {
  return rowsKey(meta.filters, meta.range_exclude);
}
