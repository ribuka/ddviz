// The hover of the straight smoothing lines (`ddviz.compute.regress`): the
// line of a panel nearest the cursor, and the numbers of what was fitted for
// it (the panel's `smooth_fits`, `[series, fit]`), as the hover label's lines.
import { isLogAxis, toPosition } from "./axisscale.js";
import { METHODS } from "./smoothmenu.js";

// Milliseconds of a day: the slope of a date axis's x is shown per day.
const MS_PER_DAY = 86_400_000;
// The least p-value shown as a number.
const P_FLOOR = 1e-16;

// Returns the distance from (px, py) to the segment from (ax, ay) to (bx, by).
function segmentDistance(px, py, ax, ay, bx, by) {
  const dx = bx - ax;
  const dy = by - ay;
  const length = dx * dx + dy * dy;
  const t = length > 0 ? Math.max(0, Math.min(1, ((px - ax) * dx + (py - ay) * dy) / length)) : 0;
  return Math.hypot(px - (ax + t * dx), py - (ay + t * dy));
}

// Returns the distance in pixels from (px, py) to a line through the points
// (xs, ys) of the axes `xa` and `ya` (plot pixels: `_offset` and `l2p`),
// broken where a point has no position; Infinity without a segment.
function lineDistance(xa, ya, xs, ys, px, py) {
  const xLog = isLogAxis(xa);
  const yLog = isLogAxis(ya);
  let best = Infinity;
  let last = null;
  xs.forEach((x, i) => {
    const lx = toPosition(xLog, x);
    const ly = toPosition(yLog, ys[i]);
    if (!Number.isFinite(lx) || !Number.isFinite(ly)) {
      last = null;
      return;
    }
    const point = [xa._offset + xa.l2p(lx), ya._offset + ya.l2p(ly)];
    if (last) best = Math.min(best, segmentDistance(px, py, ...last, ...point));
    last = point;
  });
  return best;
}

// Returns `[series, fit]` of the straight line of `panel` (one of
// `meta.panels`) nearest the cursor at (px, py), in the plot's pixels,
// within `distance` pixels, or null. The lines of the series in `hidden`
// (drawn invisible) are not found.
export function fitAt(panel, xa, ya, px, py, distance, hidden = new Set()) {
  if (!panel.smooth_fits?.length) return null;
  const fits = new Map(panel.smooth_fits);
  let found = null;
  let best = distance;
  for (const [series, xs, ys] of panel.smooths) {
    if (hidden.has(series) || !fits.has(series)) continue;
    const away = lineDistance(xa, ya, xs, ys, px, py);
    if (away <= best) {
      best = away;
      found = [series, fits.get(series)];
    }
  }
  return found;
}

// Returns a number of the hover to 6 significant digits, an integer as it is.
function number(value) {
  return Number.isInteger(value) ? String(value) : value.toPrecision(6);
}

// Returns the slope's line: per day for an x of a date axis (`kind`
// "datetime", "date" or "time", whose values are milliseconds), per second
// for a duration.
function slopeLine(slope, kind) {
  if (kind === "duration") return `Slope: ${number(slope)} / s`;
  if (kind) return `Slope: ${number(slope * MS_PER_DAY)} / day`;
  return `Slope: ${number(slope)}`;
}

// Returns the lines of the hover of a straight line's `fit` (`fitAt`): the
// series' `name` (none when empty), the method, the slope, the intercept
// (none for a temporal x, of `kind`), the coefficient, R², p and the rows.
export function fitText(fit, name, kind) {
  const lines = name === "" ? [] : [name];
  const method = METHODS.find(([key]) => key === fit.method)[1];
  lines.push(fit.method === "ols_fixed" ? `Line (least squares, intercept = ${fit.intercept})` : method);
  lines.push(slopeLine(fit.slope, kind));
  if (!kind) lines.push(`Intercept: ${number(fit.intercept)}`);
  if (fit.coef !== null) lines.push(`${fit.coef_name === "spearman" ? "ρ" : "r"}: ${number(fit.coef)}`);
  if (fit.r2 !== null) lines.push(`R²: ${number(fit.r2)}`);
  if (fit.p !== null) lines.push(fit.p < P_FLOOR ? `p: < ${P_FLOOR}` : `p: ${fit.p.toPrecision(3)}`);
  lines.push(`n: ${fit.n.toLocaleString()}`);
  return lines;
}
