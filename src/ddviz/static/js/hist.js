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
// of their counts (countaxis.js): each bar spans its values on that axis,
// the levels' bars of a bin layered, stacked, dodged or filled to 100 %
// (`options.histogram.multiple`, `histBars`); a panel of its ECDF draws
// lines instead (`drawsEcdf`, ecdf.js). Its box selection draws the bars of
// the selected rows over its bars, in the same bins and on the same axis
// (`HIST_SELECTED_OPACITY`, layers.js).
import { axisKey } from "./axiskey.js";
import { BAND } from "./boxes.js";

// Opacity of the bars of an active level.
export const HIST_OPACITY = 0.3;
// Opacity of the bars of an active level's selected rows in a figure of X
// alone: twice the bars', which the selection fades by `SELECTION_DIM`
// (layers.js), so that the two differ. The bars in front of the points take
// it too, so that the bars of the levels under them still show through.
export const HIST_SELECTED_OPACITY = 0.6;
// Opacity of the bars of an active level stacked, dodged or filled in a
// figure of X alone, which do not overlap: below 1, so that the selected
// rows' bars stand out of the whole bars a selection fades.
export const STACKED_OPACITY = 0.8;
// The longest bar of all the panels, as a part of a panel's height (width
// for "y").
export const HIST_LENGTH = 1 / 3;
// Color of the bars of a gradient's own level, which has no color.
export const GRADIENT_BAR = "#444";

// Whether panel histogram `hist` of `meta` draws its ECDF (ecdf.js) instead
// of bars: in a figure of X alone counted for it (`meta.hist_kind` "ecdf",
// `ddviz.server.plan.scatter_spec`), of a numeric x column (with `edges`).
export function drawsEcdf(meta, hist) {
  return meta.hist_kind === "ecdf" && Boolean(hist.edges);
}

// Returns how the bars of the levels of a bin of `meta` are put together for
// the settings `histogram`: its `multiple` ("layer", "stack", "dodge" or
// "fill") in a figure of X alone, layered behind the points.
export function multipleOf(meta, histogram) {
  return meta.hist_only ? histogram.multiple : "layer";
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

// Returns the sum of `values`.
export function sum(values) {
  return values.reduce((total, n) => total + n, 0);
}

// Returns the rows of every level of a panel's histogram: of the result's
// histogram for a selection's (the sum of its `totals`, `histValues`).
export function panelTotal(hist) {
  if (hist.totals) return sum(hist.totals.map(([, rows]) => rows));
  return sum(hist.counts.map(([, counts]) => sum(counts)));
}

// Returns `counts` as percentages of `total` (0 each when it is 0).
function percents(counts, total) {
  return counts.map((n) => (total > 0 ? (n / total) * 100 : 0));
}

// Returns the bars' values of a panel's histogram for the height `stat`:
// `[level, values]` of each level, the rows of each bin ("count"), their
// percentage of the level's rows in the panel ("ratio") or of the rows of
// every level of the panel ("ratio_panel"). The histogram of a selection's
// rows (`ddviz.server.figure.selection_hists`) holds in `totals`
// (`[[level, rows]]`) the rows of the result's histogram of each level, which
// its percentages are of.
export function histValues(hist, stat) {
  if (stat === "count") return hist.counts;
  const totals = new Map(hist.totals ?? []);
  const panel = panelTotal(hist);
  return hist.counts.map(([level, counts]) => {
    const total = stat === "ratio_panel" ? panel : (totals.get(level) ?? sum(counts));
    return [level, percents(counts, total)];
  });
}

// Returns the rows of every level of each bin of `hist`.
function binTotals(hist) {
  const totals = [];
  for (const [, counts] of hist.counts) counts.forEach((n, i) => (totals[i] = (totals[i] ?? 0) + n));
  return totals;
}

// Returns the bars' values of a panel's histogram filled to 100 %: each
// level's share of the rows of every level of each bin (0 in a bin without
// rows). A selection's histogram holds its result's histogram in `whole`
// (layers.js): its shares are of the result's rows of the bin, so that the
// selected rows fill their part of the whole bars.
function fillValues(hist) {
  const totals = binTotals(hist.whole ?? hist);
  const share = (n, i) => (totals[i] > 0 ? (n / totals[i]) * 100 : 0);
  return hist.counts.map(([level, counts]) => [level, counts.map(share)]);
}

// Returns the bars of a panel's histogram as drawn for the height `stat` and
// the way `multiple` puts the levels' bars of a bin together, each level's
// in the order `order` (from the first drawn, bottom, to the last):
// `{level, spans, part}`, where `spans` holds per bin the values the bar
// spans on the counts' axis, `[from, to]`, or null for none, and `part` the
// part of the bin's width it takes, `[start, end]` from the bin's left edge
// on screen, from 0 to 1. "layer" draws each from 0 over the bin's width;
// "stack" on the earlier levels' bars; "dodge" in the bin's width split
// between every level of `order`, left to right, a level without rows
// keeping its part; "fill" stacks the shares of the bin's rows
// (`fillValues`), whatever `stat`. An inactive level keeps its place.
export function histBars(hist, stat, multiple, order) {
  const rank = new Map(order.map((level, i) => [level, i]));
  const values = multiple === "fill" ? fillValues(hist) : histValues(hist, stat);
  const stacked = multiple === "stack" || multiple === "fill";
  const base = [];
  const byRank = (a, b) => (rank.get(a[0]) ?? 0) - (rank.get(b[0]) ?? 0);
  return [...values].sort(byRank).map(([level, bins]) => {
    const spans = bins.map((value, i) => {
      if (!(value > 0)) return null;
      const from = stacked ? (base[i] ?? 0) : 0;
      if (stacked) base[i] = from + value;
      return [from, from + value];
    });
    const k = rank.get(level) ?? 0;
    const part = multiple === "dodge" ? [k / order.length, (k + 1) / order.length] : [0, 1];
    return { level, spans, part };
  });
}

// Returns the top of the highest bar of every panel of a figure of X alone
// drawing bars for the settings `histogram` (0 without bars): the stacked
// height for "stack".
export function largestBar(meta, histogram) {
  let top = 0;
  const multiple = multipleOf(meta, histogram);
  for (const panel of meta.panels) {
    if (!panel.hist || drawsEcdf(meta, panel.hist)) continue;
    const levels = panel.hist.counts.map(([level]) => level);
    for (const { spans } of histBars(panel.hist, histogram.stat, multiple, levels)) {
      for (const span of spans) if (span) top = Math.max(top, span[1]);
    }
  }
  return top;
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

// Draws the bars of one level (`histBars`: its `spans` over the `part` of
// their bins) in the panel of axes `xa` and `ya`; `reach(value)` is how far
// a value lies from the edge the bars rise from, in CSS pixels.
function drawBars(ctx, hist, xa, ya, { spans, part }, reach) {
  const bins = binSpans(hist, hist.axis === "x" ? xa : ya);
  spans.forEach((span, i) => {
    if (!span) return;
    const [a, b] = bins[i];
    const width = Math.abs(b - a);
    const along = Math.min(a, b) + width * part[0];
    const thick = width * (part[1] - part[0]);
    const [from, to] = span.map(reach);
    if (hist.axis === "x") ctx.fillRect(along, ya._offset + ya._length - to, thick, to - from);
    else ctx.fillRect(xa._offset + from, along, to - from, thick);
  });
}

// Returns how long a bar of `value` is in CSS pixels in a panel of axes `xa`
// and `ya` (not of a figure of X alone): `value` over `top`, the largest
// value of every panel (`largestValue`), times `HIST_LENGTH` of the panel's
// height (width for "y").
function barLength(hist, xa, ya, value, top) {
  return (value / top) * (hist.axis === "x" ? ya._length : xa._length) * HIST_LENGTH;
}

// Draws the bars of every panel of `meta` (none of a panel of its ECDF,
// `drawsEcdf`), each clipped to its panel; `colors` holds the color levels'
// colors (null for a gradient's own level), `alpha(level)` the legend's
// opacity of a level, and `order` the levels from the first drawn (bottom)
// to the last; `histogram` the settings ({stat, multiple}: the height,
// "ratio", "ratio_panel" or "count", and how a figure of X alone puts the
// levels' bars together, `histBars`); `opacity` the layered bars' opacity of
// an active level, `STACKED_OPACITY` the others'. The context's transform
// must map CSS pixels.
export function drawHists(ctx, full, meta, colors, alpha, order, histogram, opacity = HIST_OPACITY) {
  const { stat } = histogram;
  const top = largestValue(meta, stat);
  if (!(top > 0)) return;
  const multiple = multipleOf(meta, histogram);
  const barOpacity = multiple === "layer" ? opacity : STACKED_OPACITY;
  for (const panel of meta.panels) {
    const hist = panel.hist;
    const xa = full[axisKey(panel.xaxis)];
    const ya = full[axisKey(panel.yaxis)];
    if (!hist || !xa || !ya || drawsEcdf(meta, hist)) continue;
    // A figure of X alone: a bar spans its values on the counts' axis.
    const reach = meta.hist_only
      ? (value) => ya._length - ya.l2p(value)
      : (value) => barLength(hist, xa, ya, value, top);
    ctx.save();
    ctx.beginPath();
    ctx.rect(xa._offset, ya._offset, xa._length, ya._length);
    ctx.clip();
    for (const bars of histBars(hist, stat, multiple, order)) {
      const shown = barOpacity * alpha(bars.level);
      if (!(shown > 0)) continue;
      ctx.globalAlpha = shown;
      ctx.fillStyle = colors[bars.level] ?? GRADIENT_BAR;
      drawBars(ctx, hist, xa, ya, bars, reach);
    }
    ctx.restore();
  }
}

// Returns the bin of `hist` (a panel's) at the position `x` on the axis it
// counts, or -1 outside every bin: a numeric column's bins hold their left
// edge, the last its right edge too; a categorical one's are its levels'
// bands.
export function binAt(hist, x) {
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

// Returns where the position `x` on axis `xa` (plotly's) lies along bin
// `bin` of `hist`, as drawn: from 0 at its left edge on screen to 1 at its
// right one.
function alongBin(hist, xa, x, bin) {
  const [a, b] = binSpans(hist, xa)[bin];
  return (xa._offset + xa.l2p(x) - Math.min(a, b)) / Math.abs(b - a);
}

// Whether a bar (`histBars`: its `span` of bin values and `part` of the
// bin's width) holds the value `y` at `along` of the bin's width.
function holds(span, part, y, along) {
  return Boolean(span) && y >= span[0] && y <= span[1] && along >= part[0] && along <= part[1];
}

// Returns the bar of a figure of X alone under the position (`x`, `y`) of
// panel `p` (`x` on its x axis `xa`, `y` on the counts' axis), or null: of
// the bars of the bin at `x` drawn for the settings `histogram`
// (`histBars`), the frontmost one (the last drawn of `order`, bottom first)
// that holds it. A level of opacity 0 (`opacity(level)`) has none, nor a
// panel of its ECDF (ecdf.js). Returns the bar as `barOf`.
export function histAt(meta, p, x, y, histogram, order, opacity, xa) {
  const hist = meta.panels[p]?.hist;
  if (!meta.hist_only || !hist || drawsEcdf(meta, hist)) return null;
  const bin = binAt(hist, x);
  if (bin < 0 || !(y >= 0)) return null;
  const along = alongBin(hist, xa, x, bin);
  const bars = histBars(hist, histogram.stat, histogram.multiple, order);
  for (const { level, spans, part } of bars.reverse()) {
    if (holds(spans[bin], part, y, along) && opacity(level) > 0) return barOf(hist, level, bin, histogram.multiple);
  }
  return null;
}

// Returns the bar of panel `p` of a scatter plot's `meta` (not of a figure of
// X alone) under the CSS pixel (`px`, `py`) of the figure (`full`:
// `gd._fullLayout`), or null: of the bars of the bin under it, as
// `drawHists` draws them for the height `stat`, the frontmost one that holds
// it (the last drawn of `order`, bottom first). A level of opacity 0
// (`opacity(level)`) has none, nor a pixel outside the panel, which clips the
// bars. Returns the bar as `barOf`.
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
    return barOf(hist, level, bin, "layer");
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

// Returns bin `bin` of level `level` of `hist`, its bars put together as
// `multiple` (`histBars`): `{level, bin, count, ratio, ratioPanel}`, the
// bin's rows and their percentage of the level's rows and of every level's
// rows in the panel, plus `share` filled to 100 % ("fill"), their
// percentage of the rows of every level of the bin.
function barOf(hist, level, bin, multiple) {
  const rows = new Map(hist.counts).get(level);
  const count = rows[bin];
  const bar = { level, bin, count, ratio: (count / sum(rows)) * 100, ratioPanel: (count / panelTotal(hist)) * 100 };
  if (multiple === "fill") bar.share = (count / binTotals(hist)[bin]) * 100;
  return bar;
}
