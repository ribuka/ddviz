// Whether the graph the user built can be drawn, and with which elements:
// the same judgement as the server's (`ddviz.server.plan`). `numeric` maps a
// column name to whether it is numeric (a temporal column is); a column not
// in it counts as numeric, as on the server.

import { isDateKind } from "./temporal.js";

// The roles a scatter plot draws (`ddviz.server.plan.drawn_columns`) and
// its elements.
export function drawnRoles(encoding) {
  const { x, y, color, row, col, wrap, elements, symbol } = encoding;
  return JSON.stringify([x, y, color, row, col, wrap, elements, symbol]);
}

// Whether the graph draws every row in one band along x: no x column and
// numeric y columns only (`ddviz.server.plan.one_band`).
export function oneBand(encoding, numeric) {
  const isNumeric = (name) => numeric.get(name) !== false;
  return !encoding.x.length && encoding.y.length > 0 && encoding.y.every(isNumeric);
}

// Whether the graph draws the histograms of its x columns alone: X holds
// columns and Y none (`ddviz.server.plan.hist_only`).
export function histOnly(encoding) {
  return encoding.x.length > 0 && !encoding.y.length;
}

// Whether the graph has a figure (`ddviz.server.plan.drawable`): x and y
// columns, numeric y columns alone or x columns alone.
export function drawable(encoding, numeric) {
  return (encoding.x.length > 0 && encoding.y.length > 0) || oneBand(encoding, numeric) || histOnly(encoding);
}

// Whether a pair of the graph's axis columns can have box plots: a
// categorical x and a numeric y, or the one band
// (`ddviz.server.plan.has_box_pair`).
export function hasBoxPair(encoding, numeric) {
  const isNumeric = (name) => numeric.get(name) !== false;
  return (
    oneBand(encoding, numeric) || (encoding.x.some((x) => !isNumeric(x)) && encoding.y.some(isNumeric))
  );
}

// Whether a pair of the graph's axis columns can have smoothing lines: a
// numeric x and a numeric y (a temporal column is numeric;
// `ddviz.server.plan.has_smooth_pair`).
export function hasSmoothPair(encoding, numeric) {
  const isNumeric = (name) => numeric.get(name) !== false;
  return encoding.x.some(isNumeric) && encoding.y.some(isNumeric);
}

// Whether a pair of the graph's axis columns can join its points with
// lines: any x column and a numeric y (`ddviz.server.plan.has_line_pair`).
export function hasLinePair(encoding, numeric) {
  const isNumeric = (name) => numeric.get(name) !== false;
  return encoding.x.length > 0 && encoding.y.some(isNumeric);
}

// Whether the graph has a numeric x column (a temporal column is), whose
// figure of X alone can draw the ECDF (`ddviz.server.plan.scatter_spec`).
export function hasNumericX(encoding, numeric) {
  return encoding.x.some((name) => numeric.get(name) !== false);
}

// Whether the graph's panels can have histograms: an x column, of any kind
// (`ddviz.server.plan.has_hist_pair`), behind the points of a y column or
// alone (`histOnly`). The one band and a graph of Y alone have none.
export function hasHistPair(encoding) {
  return encoding.x.length > 0;
}

// Whether a pair of the graph's axis columns can have bar charts
// (`ddviz.server.plan.has_bar_pair`): a categorical x, or the one band, and
// a numeric y that is no date, datetime nor time (a duration is) on a
// linear axis. `temporal` maps a column to its temporal kind (null or
// missing for another column) and `scales` tells the log axes
// (`AxisScales.isLog`, axisscale.js).
export function hasBarPair(encoding, numeric, temporal, scales) {
  const isNumeric = (name) => numeric.get(name) !== false;
  const x = oneBand(encoding, numeric) || encoding.x.some((name) => !isNumeric(name));
  return x && encoding.y.some((y) => barY(y, numeric, temporal, scales));
}

// Whether the graph draws bar charts alone, which the bars stacked to 100 %
// need (`ddviz.server.plan.bars_only`): the elements `elements` are the bar
// charts alone, and every pair of the graph's axis columns has them (each x
// categorical, or the one band, and each y as `hasBarPair` takes it). A
// figure of X alone draws its histograms. The other parameters are those of
// `hasBarPair`.
export function barsOnly(encoding, elements, numeric, temporal, scales) {
  if (elements.length !== 1 || elements[0] !== "bar" || histOnly(encoding)) return false;
  const isNumeric = (name) => numeric.get(name) !== false;
  const x = oneBand(encoding, numeric) || (encoding.x.length > 0 && encoding.x.every((name) => !isNumeric(name)));
  return x && encoding.y.length > 0 && encoding.y.every((y) => barY(y, numeric, temporal, scales));
}

// Whether the y column `y` can have bar charts (`hasBarPair`): numeric, no
// date, datetime nor time, on a linear axis.
function barY(y, numeric, temporal, scales) {
  return numeric.get(y) !== false && !isDateKind(temporal.get(y) ?? null) && !scales.isLog("y", y);
}
