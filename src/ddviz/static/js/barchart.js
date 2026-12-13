// Bar charts drawn on the image layers' canvas from a result's meta
// (`ddviz.compute.barstats`): each panel's `bars` are
// `[level, series, n, value]` along a categorical x axis, a statistic of the
// y values of the rows of a level and series. Each bar lies where the box of
// its level and series would (boxes.js) and runs from 0 to its value, down
// for a negative one. The y axis of a bar chart is never a log axis
// (`hasBarPair`, graph.js).
import { axisKey } from "./axiskey.js";
import { span } from "./boxes.js";
import { GRADIENT_BAR } from "./hist.js";

// Opacity of a bar, times its series' opacity in the legend.
export const BAR_OPACITY = 0.6;

// Returns the bar of panel `p` of `meta` at data position (x, y), or null.
// The bars of the series in `hidden` (drawn invisible) are not found.
export function barStatAt(meta, p, x, y, hidden = new Set()) {
  const nSeries = meta.grid.n_series;
  for (const bar of meta.panels[p]?.bars ?? []) {
    if (hidden.has(bar[1])) continue;
    const { middle, half } = span(bar, nSeries);
    const value = bar[3];
    if (Math.abs(x - middle) <= half && y >= Math.min(0, value) && y <= Math.max(0, value)) return bar;
  }
  return null;
}

// Draws the bar charts of every panel of `meta`, each clipped to its panel;
// `colors` holds the series' colors (a gradient's own series has none and
// takes `GRADIENT_BAR`) and `alpha(s)` the opacity of series `s`. Earlier
// series in `order` are drawn first.
export function drawBars(ctx, full, meta, colors, alpha, order) {
  const nSeries = meta.grid.n_series;
  const rank = new Map(order.map((s, i) => [s, i]));
  for (const panel of meta.panels) {
    if (!panel.bars?.length) continue;
    const xa = full[axisKey(panel.xaxis)];
    const ya = full[axisKey(panel.yaxis)];
    if (!xa || !ya) continue;
    const px = (v) => xa._offset + xa.l2p(v);
    const py = (v) => ya._offset + ya.l2p(v);
    ctx.save();
    ctx.beginPath();
    ctx.rect(xa._offset, ya._offset, xa._length, ya._length);
    ctx.clip();
    const bars = [...panel.bars].sort((a, b) => rank.get(a[1]) - rank.get(b[1]));
    for (const bar of bars) {
      const series = bar[1];
      const { middle, half } = span(bar, nSeries);
      // The bar's edges on screen, left to right and top to bottom on a
      // reversed axis too (`axisdirection.js`).
      const xs = [px(middle - half), px(middle + half)];
      const ys = [py(0), py(bar[3])];
      ctx.globalAlpha = alpha(series) * BAR_OPACITY;
      ctx.fillStyle = colors[series] ?? GRADIENT_BAR;
      ctx.fillRect(Math.min(...xs), Math.min(...ys), Math.abs(xs[1] - xs[0]), Math.abs(ys[1] - ys[0]));
    }
    ctx.restore();
  }
}
