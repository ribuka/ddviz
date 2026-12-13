// Bar charts drawn on the image layers' canvas from a result's meta
// (`ddviz.compute.barstats`): each panel's `bars` are
// `[level, series, n, value, low, high]` along a categorical x axis, a
// statistic of the y values of the rows of a level and series and the ends
// of its error bar (null without one: `bar_error` "none", or a single row;
// `drawErrorBars`). Side by side (`bar_position`
// "dodge"), each bar lies where the box of its level and series would
// (boxes.js) and runs from 0 to its value, down for a negative one. Stacked
// ("stack") or stacked to 100 % ("fill"), the bars of a level stand in one
// bar of the level's band (`barSegments`). The y axis of a bar chart is
// never a log axis (`hasBarPair`, graph.js). A box on a panel of bars alone
// (`barsAlone`) selects the rows of the bars its x range overlaps
// (`barsInBox`); a click on a bar, those of the bar's box (`barBox`). With
// the value labels on, each bar's statistic is written by its tip, or in
// the middle of its segment of a stacked bar (`barLabels`).
import { axisKey } from "./axiskey.js";
import { BAND, BOX, span } from "./boxes.js";
import { GRADIENT_BAR } from "./hist.js";
import { panelKey } from "./selectionbox.js";
import { formatValue } from "./valuetext.js";

// Opacity of a bar, times its series' opacity in the legend.
export const BAR_OPACITY = 0.6;
// Width in CSS pixels of the lines of an error bar, those of a box plot.
const ERROR_LINE_WIDTH = 1.5;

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
  if (stacked(meta)) {
    const order = [...Array(nSeries).keys()];
    return barSegments(panel, meta.bar_position, order).map((segment) => ({
      ...segment,
      ...barSpan(meta, segment.bar),
    }));
  }
  return (panel?.bars ?? []).map((bar) => ({
    bar,
    ...barSpan(meta, bar),
    from: 0,
    to: bar[3],
    total: null,
    share: null,
  }));
}

// Whether the bars of `meta` stand stacked in one bar of each level.
function stacked(meta) {
  return meta.bar_position === "stack" || meta.bar_position === "fill";
}

// Returns where a bar of `meta` lies along the x axis, `{middle, half}`:
// side by side, its series' slot of its level's band (`span`); stacked, the
// level's whole bar, the band's 0.8 times `BOX`
// (`ddviz.compute.selection._bars` places them alike).
function barSpan(meta, bar) {
  return stacked(meta) ? { middle: bar[0], half: BAND * BOX } : span(bar, meta.grid.n_series);
}

// Whether a panel draws bar charts without the points and box plots: a box
// on it selects the bars' rows (`barsInBox`).
export function barsAlone(panel) {
  return Boolean(panel && !panel.points && !panel.boxes?.length && panel.bars?.length);
}

// Returns the bars of panel `p` of `meta` (of its `bars`) that the range
// `xRange` of the x axis overlaps (`barSpan`), whatever their heights, of
// every series; the rows of those bars are the ones a box of that range
// selects (`ddviz.compute.selection._bars`).
export function barsInBox(meta, p, xRange) {
  const [lo, hi] = [Math.min(...xRange), Math.max(...xRange)];
  return (meta.panels[p]?.bars ?? []).filter((bar) => {
    const { middle, half } = barSpan(meta, bar);
    return lo <= middle + half && middle - half <= hi;
  });
}

// Returns the bars of `meta` a selection's `box` ({at, x_range}) selects
// (`barsInBox`) as `{panel, bars}`, the panel's index and a Set of its
// bars, or null when the box's panel is not one of bars alone (or not
// drawn): there the bars do not fade.
export function selectedBars(meta, box) {
  if (!box) return null;
  const p = meta.panels.findIndex((panel) => panelKey(panel) === box.at);
  if (!barsAlone(meta.panels[p])) return null;
  return { panel: p, bars: new Set(barsInBox(meta, p, box.x_range)) };
}

// Returns the box a click on `bar` of panel `p` of `meta` selects with,
// `{x_range, y_range}` ascending: along x the bar's span (`barSpan`); along
// y from 0 to its value side by side, and stacked the whole stack of its
// level, from the lowest end of its negative values to the highest of its
// positive ones (`placedBars`).
export function barBox(meta, p, bar) {
  const { middle, half } = barSpan(meta, bar);
  let ends = [0, bar[3]];
  if (stacked(meta)) {
    const level = placedBars(meta, p).filter((placed) => placed.bar[0] === bar[0]);
    ends = [0, ...level.map((placed) => placed.to)];
  }
  return { x_range: [middle - half, middle + half], y_range: [Math.min(...ends), Math.max(...ends)] };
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
// takes `GRADIENT_BAR`), `alpha(s)` the opacity of series `s` and
// `dim(p, bar)` a factor of it for each bar of panel `p` (a selection fades
// the bars it does not select). Earlier series in `order` are drawn first;
// stacked bars do not overlap.
export function drawBars(ctx, full, meta, colors, alpha, order, dim = () => 1) {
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
      ctx.globalAlpha = alpha(series) * BAR_OPACITY * dim(p, bar);
      ctx.fillStyle = colors[series] ?? GRADIENT_BAR;
      ctx.fillRect(Math.min(...xs), Math.min(...ys), Math.abs(xs[1] - xs[0]), Math.abs(ys[1] - ys[0]));
    }
    ctx.restore();
  });
}

// Draws the error bars of the bars of every panel of `meta` side by side,
// each clipped to its panel: at the middle of its bar a vertical line from
// its low end to its high end, with a horizontal line half the bar's width
// at each end, 1.5 px, of the series' color (`GRADIENT_BAR` for a
// gradient's own series) at the series' opacity `alpha(s)`, times
// `dim(p, bar)` (`drawBars`). A bar without ends (`bar_error` "none", or a
// single row) has none. Earlier series in `order` are drawn first.
export function drawErrorBars(ctx, full, meta, colors, alpha, order, dim = () => 1) {
  if (stacked(meta)) return;
  const rank = new Map(order.map((s, i) => [s, i]));
  meta.panels.forEach((panel, p) => {
    const bars = (panel.bars ?? []).filter((bar) => bar[4] !== null && bar[4] !== undefined);
    if (!bars.length) return;
    const xa = full[axisKey(panel.xaxis)];
    const ya = full[axisKey(panel.yaxis)];
    if (!xa || !ya) return;
    const px = (v) => xa._offset + xa.l2p(v);
    const py = (v) => ya._offset + ya.l2p(v);
    ctx.save();
    ctx.beginPath();
    ctx.rect(xa._offset, ya._offset, xa._length, ya._length);
    ctx.clip();
    ctx.lineWidth = ERROR_LINE_WIDTH;
    for (const bar of bars.sort((a, b) => rank.get(a[1]) - rank.get(b[1]))) {
      const [, series, , , low, high] = bar;
      const { middle, half } = barSpan(meta, bar);
      const center = px(middle);
      // A quarter of the bar's width each side: half its width in all.
      const cap = Math.abs(px(middle + half) - px(middle - half)) / 4;
      ctx.globalAlpha = alpha(series) * dim(p, bar);
      ctx.strokeStyle = colors[series] ?? GRADIENT_BAR;
      ctx.beginPath();
      ctx.moveTo(center, py(low));
      ctx.lineTo(center, py(high));
      for (const end of [low, high]) {
        ctx.moveTo(center - cap, py(end));
        ctx.lineTo(center + cap, py(end));
      }
      ctx.stroke();
    }
    ctx.restore();
  });
}

// CSS pixels between the tip of a bar (or the end of its error bar) and its
// value label.
const LABEL_GAP = 3;
// The colors of the text of a label inside a bar, the one of the higher
// contrast with the series' color (`inkOn`).
const LIGHT_INK = "#ffffff";
const DARK_INK = "#000000";

// Returns the value labels of the bars of panel `p` of `meta`, as
// `{bar, text, x, y, color}`: the text centered at (x, y) in CSS pixels of
// the figure (`full`: `gd._fullLayout`), in the font of the y axis's tick
// labels (its `tickfont`), whose width `measure(text)` gives and whose
// height is its size. The text is the bar's statistic (`labelText`). Side
// by side, a label lies past the bar's tip, or past the end of its error
// bar, in the tick labels' color (the figure's font color); where that leaves the panel, inside the
// tip in black or white (`inkOn`), or nowhere when the bar is shorter than
// the text. Stacked, a label lies in the middle of its segment, inside.
// The labels wider than the series' slot of the band side by side, or than
// the bar stacked, or inside a segment lower than the text, are left out,
// and so are those of the series whose opacity `alpha(s)` is 0. A bar
// counts as far as the panel shows it.
export function barLabels(meta, full, p, colors, alpha, measure) {
  const panel = meta.panels[p];
  const xa = full[axisKey(panel.xaxis)];
  const ya = full[axisKey(panel.yaxis)];
  if (!xa || !ya) return [];
  const frame = {
    px: (v) => xa._offset + xa.l2p(v),
    py: (v) => ya._offset + ya.l2p(v),
    top: ya._offset,
    bottom: ya._offset + ya._length,
    height: ya.tickfont.size,
    // plotly's default color of the tick labels: a grid that scrolls clears
    // the axes' own (`ddviz.server.figure.HIDDEN_LABELS`, sticky.js), which a
    // copied image takes back (plotimage.js).
    outside: full.font.color,
  };
  const place = stacked(meta) ? segmentLabel : sideLabel;
  return placedBars(meta, p).flatMap((placed) => {
    if (alpha(placed.bar[1]) === 0) return [];
    const text = labelText(meta, p, placed);
    const label = place(meta, frame, placed, measure(text), colors[placed.bar[1]] ?? GRADIENT_BAR);
    return label ? [{ bar: placed.bar, text, ...label }] : [];
  });
}

// Returns the text of the value label of the bar `placed` of panel `p` of
// `meta` (`placedBars`): its share of a bar stacked to 100 %, "78.6%"; its
// number of rows with separators, "1,234"; else its statistic as the hover
// writes it (`formatValue`; a duration in seconds).
function labelText(meta, p, { bar, share }) {
  if (share !== null) return `${share.toFixed(1)}%`;
  if (meta.bar_stat === "count") return Math.round(bar[3]).toLocaleString("en-US");
  return formatValue(bar[3], meta.temporal[meta.y_columns[meta.panels[p].y]] ?? null);
}

// Returns `{lo, hi}`, the part of the panel `frame` shows of the pixels
// between `a` and `b` along y (`lo` above `hi`, both equal when none).
function shown(frame, a, b) {
  const clamp = (v) => Math.min(Math.max(v, frame.top), frame.bottom);
  return { lo: clamp(Math.min(a, b)), hi: clamp(Math.max(a, b)) };
}

// Returns where the label `width` wide of a bar side by side lies,
// `{x, y, color}` (`barLabels`), or null where it is left out. `dir` is the
// way the bar grows on screen (-1 up, 1 down), up from 0 for a value of 0.
function sideLabel(meta, frame, { bar, middle, to }, width, color) {
  const { px, py } = frame;
  if (width > Math.abs(px((2 * BAND) / meta.grid.n_series) - px(0))) return null;
  const dir = (bar[3] >= 0 ? 1 : -1) * Math.sign(py(1) - py(0));
  const errorEnd = bar[3] >= 0 ? bar[5] : bar[4];
  const end = py(errorEnd ?? to);
  const far = end + dir * (LABEL_GAP + frame.height);
  if (far >= frame.top && far <= frame.bottom && end >= frame.top && end <= frame.bottom) {
    return { x: px(middle), y: end + dir * (LABEL_GAP + frame.height / 2), color: frame.outside };
  }
  const { lo, hi } = shown(frame, py(0), py(to));
  const length = hi - lo;
  if (length < frame.height) return null;
  const tip = dir < 0 ? lo : hi;
  const y = tip - dir * Math.min(frame.height / 2 + LABEL_GAP, length / 2);
  return { x: px(middle), y, color: inkOn(color) };
}

// Returns where the label `width` wide of a segment of a stacked bar lies,
// `{x, y, color}` (`barLabels`): in the middle of the part of it the panel
// shows, or null where the segment is lower than the text or the bar
// narrower.
function segmentLabel(_meta, frame, { middle, half, from, to }, width, color) {
  const { px, py } = frame;
  if (width > Math.abs(px(middle + half) - px(middle - half))) return null;
  const { lo, hi } = shown(frame, py(from), py(to));
  if (hi - lo < frame.height) return null;
  return { x: px(middle), y: (lo + hi) / 2, color: inkOn(color) };
}

// A canvas that turns a CSS color into `#rrggbb` (`inkOn`).
let probe = null;

// Returns the color of text on `color` of the higher contrast, white or
// black, by the relative luminance of `color` (WCAG 2).
export function inkOn(color) {
  probe ??= new OffscreenCanvas(1, 1).getContext("2d");
  probe.fillStyle = "#000000";
  probe.fillStyle = color;
  const hex = probe.fillStyle;
  const linear = [1, 3, 5].map((i) => {
    const c = Number.parseInt(hex.slice(i, i + 2), 16) / 255;
    return c <= 0.04045 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4;
  });
  const luminance = 0.2126 * linear[0] + 0.7152 * linear[1] + 0.0722 * linear[2];
  return (luminance + 0.05) / 0.05 >= 1.05 / (luminance + 0.05) ? DARK_INK : LIGHT_INK;
}

// Draws the value labels of the bars of every panel of `meta` (`barLabels`),
// each clipped to its panel, at the series' opacity `alpha(s)` times
// `dim(p, bar)` (`drawBars`).
export function drawBarLabels(ctx, full, meta, colors, alpha, dim = () => 1) {
  meta.panels.forEach((panel, p) => {
    if (!panel.bars?.length) return;
    const xa = full[axisKey(panel.xaxis)];
    const ya = full[axisKey(panel.yaxis)];
    if (!xa || !ya) return;
    ctx.save();
    ctx.beginPath();
    ctx.rect(xa._offset, ya._offset, xa._length, ya._length);
    ctx.clip();
    ctx.font = `${ya.tickfont.size}px ${ya.tickfont.family}`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    const measure = (text) => ctx.measureText(text).width;
    for (const { bar, text, x, y, color } of barLabels(meta, full, p, colors, alpha, measure)) {
      ctx.globalAlpha = alpha(bar[1]) * dim(p, bar);
      ctx.fillStyle = color;
      ctx.fillText(text, x, y);
    }
    ctx.restore();
  });
}
