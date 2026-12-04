// The histograms behind the points, drawn on the image layers' canvas from a
// result's meta (`ddviz.compute.hist`): each panel's `hist` is
// `{axis, edges | levels, counts}`, the rows of each bin of each color level
// along its x (`axis` "x") or its y column. A numeric column's bins span
// `edges`, positions on its axis; a categorical one's are its levels' bands.
// Each level's bars lie over the earlier levels' unstacked, half transparent,
// from the panel's bottom edge up (from its left edge right for "y"), whatever
// the direction of the axes.
import { axisKey } from "./axiskey.js";
import { BAND } from "./boxes.js";

// Opacity of the bars of an active level.
export const HIST_OPACITY = 0.3;
// The longest bar of all the panels, as a part of a panel's height (width
// for "y").
export const HIST_LENGTH = 1 / 3;
// Color of the bars of a gradient's own level, which has no color.
const GRADIENT_BAR = "#444";

// Returns the bars' values of a panel's histogram for the height `stat`:
// `[level, values]` of each level, the rows of each bin ("count") or their
// percentage of the level's rows in the panel ("ratio").
export function histValues(hist, stat) {
  if (stat === "count") return hist.counts;
  return hist.counts.map(([level, counts]) => {
    const total = counts.reduce((sum, n) => sum + n, 0);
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

// Draws the histograms of every panel of `meta`, each clipped to its panel;
// `colors` holds the color levels' colors (null for a gradient's own level),
// `alpha(level)` the legend's opacity of a level, and `order` the levels from
// the first drawn (bottom) to the last; `stat` the height ("ratio" or
// "count"). The context's transform must map CSS pixels.
export function drawHists(ctx, full, meta, colors, alpha, order, stat) {
  const top = largestValue(meta, stat);
  if (!(top > 0)) return;
  const rank = new Map(order.map((level, i) => [level, i]));
  for (const panel of meta.panels) {
    const hist = panel.hist;
    const xa = full[axisKey(panel.xaxis)];
    const ya = full[axisKey(panel.yaxis)];
    if (!hist || !xa || !ya) continue;
    const room = (hist.axis === "x" ? ya._length : xa._length) * HIST_LENGTH;
    ctx.save();
    ctx.beginPath();
    ctx.rect(xa._offset, ya._offset, xa._length, ya._length);
    ctx.clip();
    const levels = [...histValues(hist, stat)].sort((a, b) => (rank.get(a[0]) ?? 0) - (rank.get(b[0]) ?? 0));
    for (const [level, values] of levels) {
      const opacity = HIST_OPACITY * alpha(level);
      if (!(opacity > 0)) continue;
      ctx.globalAlpha = opacity;
      ctx.fillStyle = colors[level] ?? GRADIENT_BAR;
      drawBars(ctx, hist, xa, ya, values, (value) => (value / top) * room);
    }
    ctx.restore();
  }
}
