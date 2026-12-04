// The histograms behind the points, drawn on the image layers' canvas from a
// result's meta (`ddviz.compute.hist`): each panel's `hist` is
// `{axis, edges | levels, counts}`, the rows of each bin of each color level
// along its x (`axis` "x") or its y column. A numeric column's bins span
// `edges`, positions on its axis; a categorical one's are its levels' bands.
// Each level's bars lie over the earlier levels' unstacked, half transparent,
// from the panel's bottom edge up (from its left edge right for "y"), whatever
// the direction of the axes. With the bars in front (`options.histogram.front`
// "hist", histmenu.js) they lie over the points at `HIST_SELECTED_OPACITY`
// (layers.js), and the hover finds the bar under the cursor (`barAt`). A
// figure of X alone (`meta.hist_only`,
// `ddviz.server.plan.hist_only`) draws only the histograms, along the y axis
// of their counts (`countRange`): each bar reaches its value on that axis.
// Its box selection draws the bars of the selected rows over its bars, in the
// same bins and on the same axis (`HIST_SELECTED_OPACITY`, layers.js).
import { axisKey } from "./axiskey.js";
import { BAND } from "./boxes.js";

// Opacity of the bars of an active level.
export const HIST_OPACITY = 0.3;
// Opacity of the bars of an active level's selected rows in a figure of X
// alone: twice the bars', which the selection fades by `SELECTION_DIM`
// (layers.js), so that the two differ. The bars in front of the points take
// it too, so that the bars of the levels under them still show through.
export const HIST_SELECTED_OPACITY = 0.6;
// The longest bar of all the panels, as a part of a panel's height (width
// for "y").
export const HIST_LENGTH = 1 / 3;
// Color of the bars of a gradient's own level, which has no color.
export const GRADIENT_BAR = "#444";
// The counts' axis of a figure of X alone runs from 0 to its largest bar
// times this (`ddviz.server.figure.HIST_HEADROOM`).
export const HIST_HEADROOM = 1.05;

// Returns the range of the counts' axis of a figure of X alone for the
// height `stat`: from 0 to `HIST_HEADROOM` times the largest bar of every
// panel (`meta.hist_max`), or to 1 without bars, as the server's
// (`ddviz.server.figure.count_range`).
export function countRange(meta, stat) {
  const top = meta.hist_max[stat];
  return [0, top > 0 ? top * HIST_HEADROOM : 1];
}

// Returns the name of the counts' axis for the height `stat`.
export function countAxisName(stat) {
  return stat === "count" ? "Count" : "Ratio (%)";
}

// Returns the color levels of `meta` from the first drawn (bottom) to the
// last, as the legend orders the lines (`Legend.lineOrder`): the symbol
// levels do not split the histograms.
export function histOrder(meta, legend) {
  const shapes = meta.color.shapes;
  return legend
    .lineOrder(meta.grid.n_series)
    .filter((s) => s % shapes === 0)
    .reverse()
    .map((s) => s / shapes);
}

// Returns the bars' values of a panel's histogram for the height `stat`:
// `[level, values]` of each level, the rows of each bin ("count") or their
// percentage of the level's rows in the panel ("ratio"). The histogram of a
// selection's rows (`ddviz.server.figure.selection_hists`) holds in `totals`
// (`[[level, rows]]`) the rows of the result's histogram of each level, which
// its percentages are of.
export function histValues(hist, stat) {
  if (stat === "count") return hist.counts;
  const totals = new Map(hist.totals ?? []);
  return hist.counts.map(([level, counts]) => {
    const total = totals.get(level) ?? counts.reduce((sum, n) => sum + n, 0);
    return [level, counts.map((n) => (total > 0 ? (n / total) * 100 : 0))];
  });
}

// Returns the largest value of the bars of every panel of `meta` for `stat`,
// which the longest bar stands for (0 without bars).
export function largestValue(meta, stat) {
  let top = 0;
  for (const panel of meta.panels) {
    if (!panel.hist) continue;
    for (const [, values] of histValues(panel.hist, stat)) top = Math.max(top, ...values);
  }
  return top;
}

// Returns the CSS pixels each bin of `hist` spans along `axis` (plotly's
// axis of its column), as [start, end] in no order.
function binSpans(hist, axis) {
  const at = (position) => axis._offset + axis.l2p(position);
  if (hist.edges) return hist.edges.slice(1).map((edge, i) => [at(hist.edges[i]), at(edge)]);
  return Array.from({ length: hist.levels }, (_, i) => [at(i - BAND), at(i + BAND)]);
}

// Draws the bars of one level's values in the panel of axes `xa` and `ya`;
// `length(value)` is a bar's length in CSS pixels.
function drawBars(ctx, hist, xa, ya, values, length) {
  const spans = binSpans(hist, hist.axis === "x" ? xa : ya);
  values.forEach((value, i) => {
    if (!(value > 0)) return;
    const [a, b] = spans[i];
    const along = Math.min(a, b);
    const width = Math.abs(b - a);
    const size = length(value);
    if (hist.axis === "x") ctx.fillRect(along, ya._offset + ya._length - size, width, size);
    else ctx.fillRect(xa._offset, along, size, width);
  });
}

// Returns how long a bar of `value` is in CSS pixels in a panel of axes `xa`
// and `ya` (not of a figure of X alone): `value` over `top`, the largest
// value of every panel (`largestValue`), times `HIST_LENGTH` of the panel's
// height (width for "y").
function barLength(hist, xa, ya, value, top) {
  return (value / top) * (hist.axis === "x" ? ya._length : xa._length) * HIST_LENGTH;
}

// Draws the histograms of every panel of `meta`, each clipped to its panel;
// `colors` holds the color levels' colors (null for a gradient's own level),
// `alpha(level)` the legend's opacity of a level, and `order` the levels from
// the first drawn (bottom) to the last; `stat` the height ("ratio" or
// "count"); `opacity` the bars' opacity of an active level. The context's
// transform must map CSS pixels.
export function drawHists(ctx, full, meta, colors, alpha, order, stat, opacity = HIST_OPACITY) {
  const top = largestValue(meta, stat);
  if (!(top > 0)) return;
  const rank = new Map(order.map((level, i) => [level, i]));
  for (const panel of meta.panels) {
    const hist = panel.hist;
    const xa = full[axisKey(panel.xaxis)];
    const ya = full[axisKey(panel.yaxis)];
    if (!hist || !xa || !ya) continue;
    // A figure of X alone: a bar reaches its value on the counts' axis.
    const length = meta.hist_only
      ? (value) => ya._length - ya.l2p(value)
      : (value) => barLength(hist, xa, ya, value, top);
    ctx.save();
    ctx.beginPath();
    ctx.rect(xa._offset, ya._offset, xa._length, ya._length);
    ctx.clip();
    const levels = [...histValues(hist, stat)].sort((a, b) => (rank.get(a[0]) ?? 0) - (rank.get(b[0]) ?? 0));
    for (const [level, values] of levels) {
      const shown = opacity * alpha(level);
      if (!(shown > 0)) continue;
      ctx.globalAlpha = shown;
      ctx.fillStyle = colors[level] ?? GRADIENT_BAR;
      drawBars(ctx, hist, xa, ya, values, length);
    }
    ctx.restore();
  }
}

// Returns the bin of `hist` (a panel's) at the position `x` on the axis it
// counts, or -1 outside every bin: a numeric column's bins hold their left
// edge, the last its right edge too; a categorical one's are its levels'
// bands.
function binAt(hist, x) {
  if (!hist.edges) {
    const level = Math.round(x);
    return level >= 0 && level < hist.levels && Math.abs(x - level) <= BAND ? level : -1;
  }
  const { edges } = hist;
  const n = edges.length - 1;
  const [lo, hi] = edges[0] <= edges[n] ? [edges[0], edges[n]] : [edges[n], edges[0]];
  if (!(x >= lo && x <= hi)) return -1;
  for (let i = 0; i < n; i++) if (x < edges[i + 1]) return i;
  return n - 1;
}

// Returns the bar of a figure of X alone under the position (`x`, `y`) of
// panel `p` (`y` on the counts' axis of the height `stat`), or null: of the
// bars of the bin at `x` that hold `y` (from 0 to their value), the frontmost
// one (the last drawn of `order`, bottom first). A level of opacity 0
// (`opacity(level)`) has none. Returns `{level, bin, count, ratio}`, the
// bin's rows and their percentage of the level's rows in the panel.
export function histAt(meta, p, x, y, stat, order, opacity) {
  const hist = meta.panels[p]?.hist;
  if (!meta.hist_only || !hist) return null;
  const bin = binAt(hist, x);
  if (bin < 0 || !(y >= 0)) return null;
  const values = new Map(histValues(hist, stat));
  for (const level of [...order].reverse()) {
    const value = values.get(level)?.[bin];
    if (!(value > 0) || y > value || !(opacity(level) > 0)) continue;
    return barOf(hist, level, bin);
  }
  return null;
}

// Returns the bar of panel `p` of a scatter plot's `meta` (not of a figure of
// X alone) under the CSS pixel (`px`, `py`) of the figure (`full`:
// `gd._fullLayout`), or null: of the bars of the bin under it, as
// `drawHists` draws them for the height `stat`, the frontmost one that holds
// it (the last drawn of `order`, bottom first). A level of opacity 0
// (`opacity(level)`) has none, nor a pixel outside the panel, which clips the
// bars. Returns `{level, bin, count, ratio}`, as `histAt`.
export function barAt(meta, full, p, px, py, stat, order, opacity) {
  const panel = meta.panels[p];
  const hist = panel?.hist;
  if (meta.hist_only || !hist) return null;
  const xa = full[axisKey(panel.xaxis)];
  const ya = full[axisKey(panel.yaxis)];
  const top = largestValue(meta, stat);
  const at = xa && ya && top > 0 ? binUnder(hist, xa, ya, px, py) : null;
  if (!at) return null;
  const { bin, depth } = at;
  const values = new Map(histValues(hist, stat));
  for (const level of [...order].reverse()) {
    const value = values.get(level)?.[bin];
    if (!(value > 0) || depth > barLength(hist, xa, ya, value, top) || !(opacity(level) > 0)) continue;
    return barOf(hist, level, bin);
  }
  return null;
}

// Returns the bin of `hist` under the CSS pixel (`px`, `py`) of its panel of
// axes `xa` and `ya`, and how far the pixel lies from the edge its bars rise
// from (the bottom edge, the left one for "y"), as `{bin, depth}`; null
// outside the panel or every bin. The bin is that of the pixel's position on
// the axis counted (`binAt`), so that a pixel on the edge of two bins is of
// the right one, as its value is, whatever the axis' direction.
function binUnder(hist, xa, ya, px, py) {
  const bottom = ya._offset + ya._length;
  if (!(px >= xa._offset && px <= xa._offset + xa._length && py >= ya._offset && py <= bottom)) return null;
  const axis = hist.axis === "x" ? xa : ya;
  const bin = binAt(hist, axis.p2l((hist.axis === "x" ? px : py) - axis._offset));
  if (bin < 0) return null;
  return { bin, depth: hist.axis === "x" ? bottom - py : px - xa._offset };
}

// Returns bin `bin` of level `level` of `hist`: `{level, bin, count, ratio}`,
// the bin's rows and their percentage of the level's rows in the panel.
function barOf(hist, level, bin) {
  const rows = new Map(hist.counts).get(level);
  const total = rows.reduce((sum, n) => sum + n, 0);
  return { level, bin, count: rows[bin], ratio: (rows[bin] / total) * 100 };
}
