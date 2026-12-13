// Bar charts drawn on the image layers' canvas from a result's meta
// (`ddviz.compute.barstats`): each panel's `bars` are
// `[level, series, n, value]` along a categorical x axis, a statistic of the
// y values of the rows of a level and series. Side by side (`bar_position`
// "dodge"), each bar lies where the box of its level and series would
// (boxes.js) and runs from 0 to its value, down for a negative one. Stacked
// ("stack") or stacked to 100 % ("fill"), the bars of a level stand in one
// bar of the level's band (`barSegments`). The y axis of a bar chart is
// never a log axis (`hasBarPair`, graph.js).
import { axisKey } from "./axiskey.js";
import { BAND, BOX, span } from "./boxes.js";
import { GRADIENT_BAR } from "./hist.js";

// Opacity of a bar, times its series' opacity in the legend.
export const BAR_OPACITY = 0.6;

// Returns the segments of the bars of `panel` (its `bars`) stacked
// ("stack") or stacked to 100 % ("fill", `position`), as
// `{bar, from, to, total, share}`: in each level, the bars of the series in
// `order` (the bottom first) stack up from 0 for a positive value and down
// from 0 for a negative one, `from` and `to` their ends on the y axis
// (`from` nearer 0). "stack" stacks the values; "fill" the shares of the
// sum of the absolute values of the level, in percent (`share`, null for
// "stack"), and draws no bar in a level whose sum is 0. `total` is the sum
// of the values of the level. A value of 0 has no segment. Every series
// stacks, inactive ones too, so that the legend moves no bar.
export function barSegments(panel, position, order) {
  const rank = new Map(order.map((s, i) => [s, i]));
  const levels = new Map();
  for (const bar of panel.bars ?? []) {
    if (!levels.has(bar[0])) levels.set(bar[0], []);
    levels.get(bar[0]).push(bar);
  }
  const byRank = (a, b) => (rank.get(a[1]) ?? Infinity) - (rank.get(b[1]) ?? Infinity);
  return [...levels.values()].flatMap((bars) => levelSegments(bars.sort(byRank), position === "fill"));
}

// Returns the segments of the bars of one level (`barSegments`), in the
// order of `bars`; with `fill`, as shares of the sum of their absolute
// values, none when that sum is 0.
function levelSegments(bars, fill) {
  const total = bars.reduce((sum, bar) => sum + bar[3], 0);
  const scale = fill ? bars.reduce((sum, bar) => sum + Math.abs(bar[3]), 0) : 1;
  if (!(scale > 0)) return [];
  const segments = [];
  const ends = { up: 0, down: 0 };
  for (const bar of bars) {
    const value = bar[3];
    if (value === 0) continue;
    const length = fill ? (Math.abs(value) / scale) * 100 : Math.abs(value);
    const side = value > 0 ? "up" : "down";
    const from = ends[side];
    ends[side] = side === "up" ? from + length : from - length;
    segments.push({ bar, from, to: ends[side], total, share: fill ? length : null });
  }
  return segments;
}

// Returns where the bars of panel `p` of `meta` stand, as
// `{bar, middle, half, from, to, total, share}`: `middle` and `half` along
// the x axis, `from` and `to` the ends on the y axis. Side by side, a bar
// takes its series' slot of its level's band (`span`) from 0 to its value,
// with no total nor share; stacked, the level's whole bar (the band's 0.8
// times `BOX`) and its segment (`barSegments`), the series stacked in their
// order (the series' numbers, those of the legend's levels).
export function placedBars(meta, p) {
  const panel = meta.panels[p];
  const nSeries = meta.grid.n_series;
  if (meta.bar_position === "stack" || meta.bar_position === "fill") {
    const order = [...Array(nSeries).keys()];
    return barSegments(panel, meta.bar_position, order).map((segment) => ({
      ...segment,
      middle: segment.bar[0],
      half: BAND * BOX,
    }));
  }
  return (panel?.bars ?? []).map((bar) => ({
    bar,
    ...span(bar, nSeries),
    from: 0,
    to: bar[3],
    total: null,
    share: null,
  }));
}

// Returns the bar of panel `p` of `meta` at data position (x, y) as
// `placedBars` places it, or null. The bars of the series in `hidden`
// (drawn invisible) are not found.
export function barStatAt(meta, p, x, y, hidden = new Set()) {
  for (const placed of placedBars(meta, p)) {
    if (hidden.has(placed.bar[1])) continue;
    const { middle, half, from, to } = placed;
    if (Math.abs(x - middle) <= half && y >= Math.min(from, to) && y <= Math.max(from, to)) return placed;
  }
  return null;
}

// Draws the bar charts of every panel of `meta`, each clipped to its panel;
// `colors` holds the series' colors (a gradient's own series has none and
// takes `GRADIENT_BAR`) and `alpha(s)` the opacity of series `s`. Earlier
// series in `order` are drawn first; stacked bars do not overlap.
export function drawBars(ctx, full, meta, colors, alpha, order) {
  const rank = new Map(order.map((s, i) => [s, i]));
  meta.panels.forEach((panel, p) => {
    if (!panel.bars?.length) return;
    const xa = full[axisKey(panel.xaxis)];
    const ya = full[axisKey(panel.yaxis)];
    if (!xa || !ya) return;
    const px = (v) => xa._offset + xa.l2p(v);
    const py = (v) => ya._offset + ya.l2p(v);
    ctx.save();
    ctx.beginPath();
    ctx.rect(xa._offset, ya._offset, xa._length, ya._length);
    ctx.clip();
    const placed = placedBars(meta, p).sort((a, b) => rank.get(a.bar[1]) - rank.get(b.bar[1]));
    for (const { bar, middle, half, from, to } of placed) {
      const series = bar[1];
      // The bar's edges on screen, left to right and top to bottom on a
      // reversed axis too (`axisdirection.js`).
      const xs = [px(middle - half), px(middle + half)];
      const ys = [py(from), py(to)];
      ctx.globalAlpha = alpha(series) * BAR_OPACITY;
      ctx.fillStyle = colors[series] ?? GRADIENT_BAR;
      ctx.fillRect(Math.min(...xs), Math.min(...ys), Math.abs(xs[1] - xs[0]), Math.abs(ys[1] - ys[0]));
    }
    ctx.restore();
  });
}
