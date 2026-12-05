// The statistics of the panels' rows that the reference lines of the axis
// dialog need (`axisdialog.js`: the mean plus or minus n standard deviations,
// a quantile), and whether a result has them. The server finds them while it
// aggregates a graph (`ref_stats` of `POST /api/plot`,
// `ddviz.compute.refstats`); the page aggregates the graph again only when
// its lines need more than the result was aggregated with: the first lines
// of the standard deviations of a column, a new percentile; or when another
// largest n of the standard deviations moves the automatic range shown,
// which holds those lines (Issue #492, `shownRangesMove`). Removing a line,
// another n within the range, color or dash draw the lines again from the
// result's statistics.

import { axisKind } from "./axisdialog.js";
import { settingsKey } from "./history.js";

// Returns the columns of the numeric axes of the result `meta` (`axisKind`
// "number": linear, neither temporal nor categorical), each once.
export function numericColumns(meta) {
  const columns = [];
  for (const axis of ["x", "y"]) {
    meta[`${axis}_columns`].forEach((column, index) => {
      if (axisKind(meta, axis, index) === "number" && !columns.includes(column)) columns.push(column);
    });
  }
  return columns;
}

// Returns the statistics the reference lines of `columns` need, by column
// (`settingsOf(column)`: the dialog's settings, or undefined): `{moments,
// quantiles, sigma}`, whether a line or band of the standard deviations is
// there, the percentiles of the lines of a quantile and of the two ends of
// the bands of quantiles, ascending without repeats, and the largest n of
// the lines and bands of the standard deviations (0 without any), which the
// automatic range shown holds. A column without such lines is left out;
// `{}` for none.
export function neededStats(settingsOf, columns) {
  // No prototype: a column "__proto__" is a key.
  const needed = Object.create(null);
  for (const column of columns) {
    const lines = settingsOf(column)?.lines ?? [];
    const sigmas = lines.filter((line) => line.type === "sigma" || line.type === "sigma_band");
    const moments = sigmas.length > 0;
    const sigma = Math.max(0, ...sigmas.map((line) => line.value));
    const percentiles = lines.flatMap((line) => {
      if (line.type === "quantile") return [line.value];
      return line.type === "quantile_band" ? line.value : [];
    });
    const quantiles = [...new Set(percentiles)];
    quantiles.sort((a, b) => a - b);
    if (moments || quantiles.length) needed[column] = { moments, quantiles, sigma };
  }
  return needed;
}

// Whether the statistics a result was aggregated with (`asked`, its meta's
// `ref_stats_asked`) hold those `needed` (`neededStats`): each column, its
// moments when needed and every percentile.
export function coversStats(asked, needed) {
  return Object.entries(needed).every(([column, { moments, quantiles }]) => {
    if (!asked || !Object.hasOwn(asked, column)) return false;
    const has = asked[column];
    return (!moments || has.moments) && quantiles.every((p) => has.quantiles.includes(p));
  });
}

// Returns the largest n of the standard deviations of `column` that the
// result `meta` was aggregated with (`ref_stats_asked`), 0 without.
function askedSigma(meta, column) {
  return meta.ref_stats_asked?.[column]?.sigma ?? 0;
}

// Whether the mean minus or plus `k` standard deviations of a panel of the
// axis column `index` of `axis` of the result `meta` (its `ref_stats`) lies
// outside the automatic range of the data (`x_auto`, `y_auto`).
function linesLeave(meta, axis, index, k) {
  const [low, high] = meta[`${axis}_auto`][index];
  return meta.panels.some((panel) => {
    const stats = panel[axis] === index ? panel.ref_stats?.[axis] : null;
    if (!stats || stats.mean === null || stats.std === null) return false;
    return stats.mean - k * stats.std < low || stats.mean + k * stats.std > high;
  });
}

// Whether the largest n of the standard deviations of `needed`
// (`neededStats`) moves the automatic range shown of the result `meta`
// (`x_shown_auto`, `y_shown_auto`): on a numeric axis whose column's n
// differs from the result's, the range shown holds lines leaving the range
// of the data, or the lines of the new n leave it. Another n within the
// range moves nothing (Issue #313).
export function shownRangesMove(meta, needed) {
  return ["x", "y"].some((axis) =>
    meta[`${axis}_columns`].some((column, index) => {
      if (axisKind(meta, axis, index) !== "number") return false;
      const k = needed[column]?.sigma ?? 0;
      if (k === askedSigma(meta, column)) return false;
      const [shown, auto] = [meta[`${axis}_shown_auto`][index], meta[`${axis}_auto`][index]];
      return shown[0] !== auto[0] || shown[1] !== auto[1] || linesLeave(meta, axis, index, k);
    }),
  );
}

// Whether the reference lines of the numeric axis columns of the result
// `meta` (`settingsOf(column)`: the dialog's settings) need the graph
// aggregated again: for statistics it lacks (`coversStats`), or for an
// automatic range shown they move (`shownRangesMove`).
export function needsPlot(meta, settingsOf) {
  const needed = neededStats(settingsOf, numericColumns(meta));
  return !coversStats(meta.ref_stats_asked, needed) || shownRangesMove(meta, needed);
}

// Whether the largest n of the standard deviations of a numeric axis column
// of the result `meta` (`settingsOf(column)`: the dialog's settings) differs
// from the one it was aggregated with. A view or the overview of a new
// filter would widen the ranges with the old n, which the result's spec
// holds: the page aggregates the graph again instead (`app.js`
// `applyFilters`).
export function sigmaChanged(meta, settingsOf) {
  const needed = neededStats(settingsOf, numericColumns(meta));
  return numericColumns(meta).some((column) => (needed[column]?.sigma ?? 0) !== askedSigma(meta, column));
}

// Whether the step of undo and redo `target` (the drawing settings of
// `history.js`) is drawn on the result `meta` without a plot: it differs
// from the step shown, `shown`, in the settings of the axis dialog alone
// (`axes.dialog`: ticks, labels, reference lines), and its lines need no
// plot (`needsPlot`). Another n within the range, a line removed, a color
// or a dash then draw at once, as from the dialog.
export function drawsWithoutPlot(meta, shown, target) {
  const others = (settings) => settingsKey({ ...settings, axes: { ...settings.axes, dialog: [] } });
  if (others(shown) !== others(target)) return false;
  const dialog = new Map(target.axes.dialog);
  return !needsPlot(meta, (column) => dialog.get(column));
}
