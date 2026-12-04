// The empirical cumulative distributions (ECDF) of a figure of X alone of a
// numeric x column (`meta.hist_kind` "ecdf", `drawsEcdf` in hist.js), drawn
// on the image layers' canvas from the counts of its panels' histograms,
// counted in `ECDF_BINS` (`ddviz.shared.scatter`): per level, a step line
// that rises at the right edge of each bin to the rows counted up to it, in
// the height of the histograms (`histValues`). The hover finds the line
// nearest the cursor (`ecdfAt`).
import { axisKey } from "./axiskey.js";
import { GRADIENT_BAR, binAt, drawsEcdf, histValues, sum } from "./hist.js";

// Width of a line in CSS pixels.
export const ECDF_WIDTH = 2;

// Returns the running sums of `counts`.
function cumulative(counts) {
  let run = 0;
  return counts.map((n) => (run += n));
}

// Returns the lines' values of a panel's histogram for the height `stat`:
// `[level, values]` of each level, the rows counted up to each bin ("count")
// or their percentage of the level's rows in the panel ("ratio", ending at
// 100) or of every level's rows in the panel ("ratio_panel", ending at the
// level's share). A selection's histogram (`ddviz.server.figure.selection_hists`)
// divides by its result's rows (`totals`), as `histValues`.
export function ecdfValues(hist, stat) {
  const totals = hist.totals ?? hist.counts.map(([level, counts]) => [level, sum(counts)]);
  const counts = hist.counts.map(([level, rows]) => [level, cumulative(rows)]);
  return histValues({ counts, totals }, stat);
}

// Returns the largest value of the lines of every panel of `meta` drawing
// its ECDF for the height `stat` (0 without them): a line's last.
export function largestCumulative(meta, stat) {
  let top = 0;
  for (const panel of meta.panels) {
    if (!panel.hist || !drawsEcdf(meta, panel.hist)) continue;
    for (const [, values] of ecdfValues(panel.hist, stat)) top = Math.max(top, values.at(-1) ?? 0);
  }
  return top;
}

// Returns the CSS pixels of the step line of one level's `values` in the
// panel of axes `xa` and `ya`: from 0 at the left edge of the first bin, it
// rises at the right edge of each bin to the bin's value.
function steps(hist, xa, ya, values) {
  const x = hist.edges.map((edge) => xa._offset + xa.l2p(edge));
  const y = (value) => ya._offset + ya.l2p(value);
  const points = [[x[0], y(0)]];
  values.forEach((value, i) => points.push([x[i + 1], points.at(-1)[1]], [x[i + 1], y(value)]));
  return points;
}

// Draws the ECDF of every panel of `meta` that draws it (`drawsEcdf`), each
// clipped to its panel: a line of `ECDF_WIDTH` per level, in the order
// `order` (from the first drawn to the last), in its color of `colors` (null
// for a gradient's own level) at the opacity `alpha(level)`, for the height
// `stat`. The context's transform must map CSS pixels.
export function drawEcdfs(ctx, full, meta, colors, alpha, order, stat) {
  const rank = new Map(order.map((level, i) => [level, i]));
  for (const panel of meta.panels) {
    const hist = panel.hist;
    const xa = full[axisKey(panel.xaxis)];
    const ya = full[axisKey(panel.yaxis)];
    if (!hist || !xa || !ya || !drawsEcdf(meta, hist)) continue;
    ctx.save();
    ctx.beginPath();
    ctx.rect(xa._offset, ya._offset, xa._length, ya._length);
    ctx.clip();
    ctx.lineWidth = ECDF_WIDTH;
    const levels = [...ecdfValues(hist, stat)].sort((a, b) => (rank.get(a[0]) ?? 0) - (rank.get(b[0]) ?? 0));
    for (const [level, values] of levels) {
      const shown = alpha(level);
      if (!(shown > 0)) continue;
      ctx.globalAlpha = shown;
      ctx.strokeStyle = colors[level] ?? GRADIENT_BAR;
      ctx.beginPath();
      for (const [x, y] of steps(hist, xa, ya, values)) ctx.lineTo(x, y);
      ctx.stroke();
    }
    ctx.restore();
  }
}

// Returns the distance in CSS pixels from (`px`, `py`) to the segment from
// `a` to `b`.
function segmentDistance([ax, ay], [bx, by], px, py) {
  const dx = bx - ax;
  const dy = by - ay;
  const length = dx * dx + dy * dy;
  const t = length > 0 ? Math.min(1, Math.max(0, ((px - ax) * dx + (py - ay) * dy) / length)) : 0;
  return Math.hypot(px - ax - t * dx, py - ay - t * dy);
}

// Returns the distance in CSS pixels from (`px`, `py`) to the line through
// `points`.
function lineDistance(points, px, py) {
  let nearest = Infinity;
  for (let i = 1; i < points.length; i++) {
    nearest = Math.min(nearest, segmentDistance(points[i - 1], points[i], px, py));
  }
  return nearest;
}

// Returns the bin of `hist` at the position `x`, or the end bin nearest it
// outside them.
function binNear(hist, x) {
  const { edges } = hist;
  const lo = Math.min(edges[0], edges.at(-1));
  const hi = Math.max(edges[0], edges.at(-1));
  return binAt(hist, Math.min(hi, Math.max(lo, x)));
}

// Returns the ECDF line of panel `p` of `meta` nearest the CSS pixel (`px`,
// `py`) of the figure (`full`: `gd._fullLayout`), within `distance` CSS
// pixels, or null: drawn for the height `stat`, of the levels of `order`
// (the frontmost, the last drawn, on a tie) but those of opacity 0
// (`opacity(level)`). Returns `{level, bin, count, ratio, ratioPanel}`: the
// bin at the cursor's x (the end bin nearest it outside them), the rows
// counted up to its right edge, and their percentage of the level's rows and
// of every level's rows in the panel.
export function ecdfAt(meta, full, p, px, py, stat, order, opacity, distance) {
  const panel = meta.panels[p];
  const hist = panel?.hist;
  const xa = panel && full[axisKey(panel.xaxis)];
  const ya = panel && full[axisKey(panel.yaxis)];
  if (!hist || !xa || !ya || !drawsEcdf(meta, hist)) return null;
  const values = new Map(ecdfValues(hist, stat));
  let nearest = null;
  for (const level of [...order].reverse()) {
    if (!values.has(level) || !(opacity(level) > 0)) continue;
    const away = lineDistance(steps(hist, xa, ya, values.get(level)), px, py);
    if (away <= distance && (nearest === null || away < nearest.away)) nearest = { level, away };
  }
  if (nearest === null) return null;
  const { level } = nearest;
  const bin = binNear(hist, xa.p2l(px - xa._offset));
  const at = (height) => new Map(ecdfValues(hist, height)).get(level)[bin];
  return { level, bin, count: at("count"), ratio: at("ratio"), ratioPanel: at("ratio_panel") };
}
