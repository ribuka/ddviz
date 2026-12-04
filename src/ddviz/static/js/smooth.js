// Smoothing lines drawn on the image layers' canvas from a result's meta
// (`ddviz.compute.smooth`, `ddviz.compute.regress`): each panel's `smooths`
// are `[series, xs, ys]`, a line through the points (xs, ys) in data
// coordinates: on a log axis, at their exponents (`axisscale.js`), broken
// where a point has none. A straight line of least squares may have a band
// around it, from what was fitted (the panel's `smooth_fits`, `[series,
// fit]`).
import { axisKey } from "./axiskey.js";
import { isLogAxis, toPosition } from "./axisscale.js";
import { linearRange } from "./temporal.js";

// Width of a line's colored stroke, in CSS pixels.
export const LINE_WIDTH = 2;
// Width of the white stroke under it, in CSS pixels: a 1px white edge on
// each side, so that the line stands out over points of its own color.
export const HALO_WIDTH = 4;
export const HALO_COLOR = "#fff";
// Color of the lines of a gradient, whose single series has no color.
const GRADIENT_LINE = "#444";
// Opacity of a band, under the lines.
export const BAND_OPACITY = 0.15;

// Returns the half widths of the band `band` ("prediction" or
// "confidence", 95%) of a straight line's `fit` at each x of `xs`, or null
// for none: "none", a method without bands (orthogonal regression), or a
// fit without residual degrees of freedom.
export function bandHalfWidths(fit, band, xs) {
  if (band === "none" || fit.t975 === null || fit.s === null) return null;
  const scale = fit.t975 * fit.s;
  if (fit.method === "ols") {
    const own = band === "prediction" ? 1 : 0;
    return xs.map((x) => scale * Math.sqrt(own + 1 / fit.n + (x - fit.x_mean) ** 2 / fit.sxx));
  }
  if (fit.method === "ols_fixed") {
    if (band === "prediction") return xs.map((x) => scale * Math.sqrt(1 + (x * x) / fit.sxx0));
    return xs.map((x) => (scale * Math.abs(x)) / Math.sqrt(fit.sxx0));
  }
  return null;
}

// Draws the smoothing lines of every panel of `meta`; `colors` holds the
// series' colors and `alpha(s)` the opacity of series `s`. Earlier series
// in `order` are drawn first, each as its white halo and then its color,
// so that a later line covers an earlier one with both. Under every line,
// the bands `band` ("none", "prediction" or "confidence") of the straight
// lines of the series not in `inactive`. The context's transform must map
// CSS pixels.
export function drawSmooths(ctx, full, meta, colors, alpha, order, band = "none", inactive = new Set()) {
  const rank = new Map(order.map((s, i) => [s, i]));
  for (const panel of meta.panels) {
    if (!panel.smooths?.length) continue;
    const xa = full[axisKey(panel.xaxis)];
    const ya = full[axisKey(panel.yaxis)];
    if (!xa || !ya) continue;
    const lines = [...panel.smooths].sort((a, b) => rank.get(a[0]) - rank.get(b[0]));
    ctx.save();
    ctx.beginPath();
    ctx.rect(xa._offset, ya._offset, xa._length, ya._length);
    ctx.clip();
    if (band !== "none" && panel.smooth_fits?.length) {
      drawBands(ctx, xa, ya, panel, lines, colors, band, inactive);
    }
    drawLines(ctx, xa, ya, lines, colors, alpha);
    ctx.restore();
  }
}

// Draws the bands of a panel's straight lines in the order of `lines`, at
// `BAND_OPACITY` in their series' colors; none for the series in `inactive`.
function drawBands(ctx, xa, ya, panel, lines, colors, band, inactive) {
  const fits = new Map(panel.smooth_fits);
  const xLog = isLogAxis(xa);
  const yLog = isLogAxis(ya);
  // An end with no place on a log y axis (not positive) lies a panel's
  // height below the axis's range.
  const below = () => {
    const [r0, r1] = linearRange(ya);
    return Math.min(r0, r1) - Math.abs(r1 - r0);
  };
  const py = (y) => {
    const position = toPosition(yLog, y);
    return ya._offset + ya.l2p(Number.isFinite(position) ? position : below());
  };
  ctx.globalAlpha = BAND_OPACITY;
  for (const [series, xs, ys] of lines) {
    const fit = fits.get(series);
    if (!fit || inactive.has(series)) continue;
    const half = bandHalfWidths(fit, band, xs);
    if (!half) continue;
    const px = xs.map((x) => xa._offset + xa.l2p(toPosition(xLog, x)));
    ctx.beginPath();
    xs.forEach((_, i) => ctx.lineTo(px[i], py(ys[i] + half[i])));
    for (let i = xs.length - 1; i >= 0; i--) ctx.lineTo(px[i], py(ys[i] - half[i]));
    ctx.closePath();
    ctx.fillStyle = colors[series] ?? GRADIENT_LINE;
    ctx.fill();
  }
}

// Draws a panel's lines in their order, each as its white halo and then its
// color, at the opacity `alpha` of its series.
function drawLines(ctx, xa, ya, lines, colors, alpha) {
  const xLog = isLogAxis(xa);
  const yLog = isLogAxis(ya);
  ctx.lineJoin = "round";
  ctx.lineCap = "butt";
  for (const [series, xs, ys] of lines) {
    const opacity = alpha(series);
    if (!(opacity > 0)) continue;
    ctx.globalAlpha = opacity;
    ctx.beginPath();
    // A point without a position (an estimate not positive on a log
    // axis, or not finite) breaks the line: its ends stay apart.
    let joined = false;
    xs.forEach((x, i) => {
      const lx = toPosition(xLog, x);
      const ly = toPosition(yLog, ys[i]);
      if (!Number.isFinite(lx) || !Number.isFinite(ly)) {
        joined = false;
        return;
      }
      const px = xa._offset + xa.l2p(lx);
      const py = ya._offset + ya.l2p(ly);
      if (joined) ctx.lineTo(px, py);
      else ctx.moveTo(px, py);
      joined = true;
    });
    ctx.lineWidth = HALO_WIDTH;
    ctx.strokeStyle = HALO_COLOR;
    ctx.stroke();
    // A gradient's missing level has a color; its own series have none.
    ctx.lineWidth = LINE_WIDTH;
    ctx.strokeStyle = colors[series] ?? GRADIENT_LINE;
    ctx.stroke();
  }
}
