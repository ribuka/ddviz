// Series image layers drawn on one canvas from plotly's axes, instead of an
// image trace per panel and series: plotly then only draws the axes, and a
// legend click redraws the canvas instead of the figure. Each layer is drawn
// from a composite of its series (composite.js), kept until they change.
import { axisKey } from "./axiskey.js";
import { drawBarLabels, drawBars, drawErrorBars, selectedBars } from "./barchart.js";
import { POINTS_UNDER_BOXES, drawBoxes } from "./boxes.js";
import { colorsNow, decode, levelColors, seriesColors } from "./colorscale.js";
import { Composites, compositeKey } from "./composite.js";
import { drawEcdfs } from "./ecdf.js";
import { HIST_OPACITY, HIST_SELECTED_OPACITY, drawHists, histOrder } from "./hist.js";
import { drawSmooths } from "./smooth.js";
import { tabHeaders } from "./tabrequest.js";

// Opacity of every row while rows are selected; the selected rows are drawn
// again at full opacity. Above the legend's default inactive opacity (0.1),
// so that a faded series still differs from an inactive one; an inactive
// opacity set at 0.25 or above blurs the two, as the user chose.
const SELECTION_DIM = 0.25;

// Fetches the PNGs of a result or layer (`source`: one file of task
// `source.task`, sliced by `source.images`) and decodes them in the colors of
// result `meta` (colorscale.js), again when the colors change meanwhile;
// returns per series an ImageBitmap whose tiles are the panels, or null.
// The lines of a result's color levels (`source.line_images`) come as
// `lines` of the array, each at its color level's first series, so that
// they take the series' colors; the masks of the outliers of its box plots
// over points (`source.outlier_images`) as `outliers`, per series, as they
// are.
export async function loadImages(source, meta = source) {
  const response = await fetch(`/api/images/${source.task}`, { headers: tabHeaders() });
  if (!response.ok) throw new Error(`images of task ${source.task}: ${response.status}`);
  const buffer = await response.arrayBuffer();
  const blob = (span) =>
    span ? new Blob([new Uint8Array(buffer, span[0], span[1])], { type: "image/png" }) : null;
  const blobs = source.images.map(blob);
  const shapes = meta.color?.shapes ?? 1;
  const lineBlobs = source.line_images?.some((span) => span)
    ? Array.from({ length: meta.grid.n_series }, (_, s) =>
        s % shapes === 0 ? blob(source.line_images[s / shapes]) : null,
      )
    : null;
  const outlierBlobs = source.outlier_images?.some((span) => span) ? source.outlier_images.map(blob) : null;
  for (;;) {
    const version = colorsNow();
    const bitmaps = await decode(blobs, meta);
    if (lineBlobs) bitmaps.lines = await decode(lineBlobs, meta);
    if (outlierBlobs) {
      bitmaps.outliers = await Promise.all(outlierBlobs.map((mask) => mask && createImageBitmap(mask)));
    }
    if (version === colorsNow()) return bitmaps;
    closeImages(bitmaps);
  }
}

// Frees the decoded images of a result.
export function closeImages(bitmaps) {
  bitmaps?.forEach((bitmap) => bitmap?.close());
  bitmaps?.lines?.forEach((bitmap) => bitmap?.close());
  bitmaps?.outliers?.forEach((bitmap) => bitmap?.close());
}

// The canvas sits between plotly's two SVG layers: above the panels' grid and
// below the zoom box and the selection. It takes no pointer events. The
// series' state comes from the legend (legend.js); `histogram()` returns how
// the histograms are drawn ({stat, multiple, front, ...}: the height of their
// bars, "ratio", "ratio_panel" or "count", and how a figure of X alone puts
// them together, hist.js, and what lies in front, "points" or "hist",
// histmenu.js),
// `smoothBand()` the band of the straight smoothing lines ("none",
// "prediction" or "confidence", smooth.js) and `barLabels()` whether the
// bar charts have value labels (barchart.js).
export class ImageLayers {
  constructor(gd, legend, histogram, smoothBand, barLabels) {
    this.gd = gd;
    this.legend = legend;
    this.histogram = histogram;
    this.smoothBand = smoothBand;
    this.barLabels = barLabels;
    this.canvas = document.createElement("canvas");
    this.canvas.className = "image-layers";
    this.meta = null;
    this.bitmaps = null;
    // The selection: `{box}` (the box drawn on a panel of `meta`) until its
    // layer comes, then `{box, meta, bitmaps}` (with the layer and the
    // result it was aggregated for), or null.
    this.selection = null;
    // The composites of the layers drawn last, which a pan step draws again.
    this.composites = new Composites();
    // A new device pixel ratio (a window moved to another screen, or another
    // zoom) changes no axis, so plotly sends no event.
    const watchRatio = () => {
      matchMedia(`(resolution: ${window.devicePixelRatio}dppx)`).addEventListener(
        "change",
        () => {
          this.draw();
          watchRatio();
        },
        { once: true },
      );
    };
    watchRatio();
  }

  // Redraws on every change of the axes (also during a pan drag). Call after
  // each `Plotly.newPlot`, which drops plotly's handlers.
  attach() {
    const draw = () => this.draw();
    for (const event of ["plotly_afterplot", "plotly_relayout", "plotly_relayouting"]) {
      this.gd.on(event, draw);
    }
    this.draw();
  }

  // Draws the images of a result; `meta` places them (its ranges and panels).
  set(meta, bitmaps) {
    this.meta = meta;
    this.bitmaps = bitmaps;
    this.draw();
  }

  // Shows a selection (see the constructor), or none.
  setSelection(selection) {
    this.selection = selection;
    this.draw();
  }

  draw() {
    const full = this.gd._fullLayout;
    const svg = this.gd.querySelector(".main-svg");
    if (!full || !svg) return;
    if (this.canvas.previousElementSibling !== svg) svg.after(this.canvas);
    const dpr = window.devicePixelRatio || 1;
    const width = Math.round(full.width * dpr);
    const height = Math.round(full.height * dpr);
    if (this.canvas.width !== width || this.canvas.height !== height) {
      this.canvas.width = width;
      this.canvas.height = height;
      this.canvas.style.width = `${full.width}px`;
      this.canvas.style.height = `${full.height}px`;
    }
    const ctx = this.canvas.getContext("2d");
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    ctx.clearRect(0, 0, full.width, full.height);
    paintLayers(ctx, full, new DOMMatrix([dpr, 0, 0, dpr, 0, 0]), this);
    this.composites.prune();
  }
}

// Paints the layers of `state` ({meta, bitmaps, selection, legend,
// composites, histogram, smoothBand, barLabels}, as ImageLayers holds them) on `ctx`, whose pixels are the
// figure's CSS pixels (`full`: `gd._fullLayout`) through `base` (a
// DOMMatrix): the device pixel ratio on screen, the output's scale and
// offset in a copied image (`plotimage.js`). Each layer of series is drawn
// from its composite (composite.js), one tile per panel. The histograms'
// bars lie under every other layer, or with the bars in front
// (`barsInFront`) over the points, under the boxes, the selected rows and
// the smoothing lines, which lie over the points. The bar charts
// (barchart.js) lie over the histograms behind the points and under the
// lines joining the points; like the boxes they stay at full opacity over a
// selection, but for a box on a panel of bars alone, which fades every bar
// it does not select by `SELECTION_DIM` (`paintBars`). Their error bars lie
// with the boxes over the points, a summary the points would hide, and fade
// with their bars. Their value labels lie over every other layer, the
// smoothing lines too, and fade with their bars. The canvas is left with
// `base` and full opacity.
export function paintLayers(ctx, full, base, state) {
  const { meta, bitmaps, selection, legend } = state;
  const reset = () => {
    ctx.setTransform(base);
    ctx.globalAlpha = 1;
  };
  reset();
  if (!meta || !bitmaps) return;
  ctx.imageSmoothingEnabled = false;
  const alpha = (s) => legend.opacity(s);
  const front = barsInFront(state);
  if (!front) paintHists(ctx, full, state);
  reset();
  const order = legend.order(meta.grid.n_series).reverse();
  paintBars(ctx, full, state, alpha, order);
  reset();
  paintLines(ctx, full, base, state);
  paintPoints(ctx, full, base, state);
  reset();
  if (front) paintHists(ctx, full, state);
  reset();
  drawBoxes(ctx, full, meta, seriesColors(meta), alpha, order);
  reset();
  drawErrorBars(ctx, full, meta, seriesColors(meta), alpha, order, barDim(state));
  paintSelection(ctx, full, base, state);
  // The smoothing lines lie over every marker, the selected rows' too, and
  // like the boxes stay at full opacity over a selection; so do their
  // bands, which the inactive series do not draw. Drawing the layers leaves
  // transforms and opacities behind; start from CSS pixels.
  reset();
  drawSmooths(ctx, full, meta, seriesColors(meta), alpha, order, state.smoothBand(), legend.inactive);
  reset();
  if (state.barLabels()) drawBarLabels(ctx, full, meta, seriesColors(meta), alpha, barDim(state));
  reset();
}

// Paints the bar charts, faded as `barDim` says.
function paintBars(ctx, full, state, alpha, order) {
  drawBars(ctx, full, state.meta, seriesColors(state.meta), alpha, order, barDim(state));
}

// Returns how much each bar of the bar charts and its error bar fade,
// `(p, bar)` of a panel's bar to a factor of its opacity. A box on a panel
// of bars alone selects bars (`selectedBars`): the others fade by
// `SELECTION_DIM`, as the points and the bars of a figure of X alone do;
// over any other box, no bar fades.
function barDim({ meta, selection }) {
  const chosen = selectedBars(meta, selection?.box);
  if (!chosen) return () => 1;
  return (p, bar) => (p === chosen.panel && chosen.bars.has(bar) ? 1 : SELECTION_DIM);
}

// Whether the bars lie in front of the points (`histogram().front` "hist"):
// a figure of X alone draws no point, whatever is set.
function barsInFront({ meta, histogram }) {
  return !meta.hist_only && histogram().front === "hist";
}

// Paints the histograms. Behind the points, like the lines joining them, or
// in front of them, they stay at full opacity over a selection, which draws
// the selected rows' points over them; in front they take
// `HIST_SELECTED_OPACITY`. A figure of X alone fades them, as the points,
// under the selected rows' bars (`paintSelection`), and so its ECDF's
// lines (ecdf.js). Only the color legend fades and orders them: the symbol
// levels do not split them.
function paintHists(ctx, full, state) {
  const { meta, selection, legend, histogram } = state;
  if (!meta.panels.some((panel) => panel.hist)) return;
  const order = histOrder(meta, legend);
  const dim = meta.hist_only && selection ? SELECTION_DIM : 1;
  const opacity = barsInFront(state) ? HIST_SELECTED_OPACITY : HIST_OPACITY;
  const alpha = (c) => legend.colorOpacity(c) * dim;
  drawCounts(ctx, full, meta, alpha, order, histogram(), opacity);
}

// Draws the bars of the histograms of `meta` (hist.js) and the lines of its
// ECDF (ecdf.js), in its levels' colors, for the settings `histogram`;
// `opacity` is the layered bars' (`drawHists`).
function drawCounts(ctx, full, meta, alpha, order, histogram, opacity) {
  const colors = levelColors(meta);
  drawHists(ctx, full, meta, colors, alpha, order, histogram, opacity);
  drawEcdfs(ctx, full, meta, colors, alpha, order, histogram.stat);
}

// Paints the lines joining the points, under them. Like the smoothing lines
// they stay at full opacity over a selection. Only the color legend fades
// them, and orders them: the symbol levels do not split them.
function paintLines(ctx, full, base, { meta, bitmaps, legend, composites }) {
  if (!bitmaps.lines) return;
  const shapes = meta.color.shapes;
  const alpha = (s) => legend.colorOpacity(Math.floor(s / shapes));
  const order = legend.lineOrder(meta.grid.n_series).reverse();
  const lines = composites.take("lines", compositeKey(bitmaps.lines, order, alpha));
  drawTiles(ctx, full, base, meta, () => lines);
}

// Paints the points. With a selection every row fades, and the selected rows
// are drawn again on top (`paintSelection`). The points under box plots, or
// under bars in front of them (`barsInFront`), fade too by
// `POINTS_UNDER_BOXES`, once in a panel under both, so that the boxes and the
// bars stand out: their panels take a composite of their own. Under box
// plots alone, the pixels of the outliers' markers (the masks
// `bitmaps.outliers`, `loadImages`) keep the points' opacity, so that showing
// the boxes leaves them as they are; under bars in front too, they fade with
// the rest, as without the boxes.
function paintPoints(ctx, full, base, state) {
  const { meta, bitmaps, selection, legend, composites } = state;
  const dim = selection ? SELECTION_DIM : 1;
  const alpha = (s) => legend.opacity(s) * dim;
  const order = legend.pointOrder(meta.grid.n_series).reverse();
  const points = composites.take("points", compositeKey(bitmaps, order, alpha));
  const front = barsInFront(state);
  const underBars = (panel) => front && Boolean(panel.points && panel.hist);
  const lifts = (panel) => underBoxes(panel) && !underBars(panel);
  const fadedAlpha = (s) => alpha(s) * POINTS_UNDER_BOXES;
  const faded = meta.panels.some(underBars)
    ? composites.take("faded", compositeKey(bitmaps, order, fadedAlpha))
    : null;
  let lifted = null;
  if (meta.panels.some(lifts)) {
    const masks = bitmaps.outliers ?? [];
    const parts = (s) =>
      masks[s] ? [[fadedAlpha(s), masks[s], false], [alpha(s), masks[s], true]] : fadedAlpha(s);
    lifted = composites.take("lifted", compositeKey(bitmaps, order, parts));
  }
  drawTiles(ctx, full, base, meta, (panel) => {
    if (lifts(panel)) return lifted;
    return underBars(panel) ? faded : points;
  });
}

// Paints the selected rows over the boxes, at the legend's opacity: their
// layer, or until it comes, the drawn result's points in the box's panel,
// clipped to the box. A figure of X alone draws their bars instead
// (`paintSelectedHists`).
function paintSelection(ctx, full, base, state) {
  const { meta, bitmaps, selection, legend, composites } = state;
  if (meta.hist_only) {
    paintSelectedHists(ctx, full, state);
    return;
  }
  const alpha = (s) => legend.opacity(s);
  if (selection?.bitmaps) {
    const { meta: selected } = selection;
    const order = legend.pointOrder(selected.grid.n_series).reverse();
    const image = composites.take("selected", compositeKey(selection.bitmaps, order, alpha));
    drawTiles(ctx, full, base, selected, () => image);
  } else if (selection?.box) {
    const order = legend.pointOrder(meta.grid.n_series).reverse();
    const image = composites.take("boxed", compositeKey(bitmaps, order, alpha));
    drawTiles(ctx, full, base, meta, () => image, selection.box);
  }
}

// Paints the bars of the selected rows of a figure of X alone over its faded
// bars, put together as they are (`histBars`), at the legend's opacity times
// `HIST_SELECTED_OPACITY` for layered bars (`drawHists`), and the lines of
// their ECDF (ecdf.js): those of their layer (`selection.hists`, a histogram
// or null per panel of the result `selection.meta`,
// `ddviz.server.figure.selection_hists`, with the result's histogram of the
// panel as `whole`, which bars filled to 100 % divide by), or until it
// comes, the drawn result's in the box's panel, clipped to the box.
function paintSelectedHists(ctx, full, { meta, selection, legend, histogram }) {
  const alpha = (c) => legend.colorOpacity(c);
  if (selection?.hists) {
    const { meta: drawn, hists } = selection;
    const selected = {
      ...drawn,
      panels: drawn.panels.map((panel, p) => ({ ...panel, hist: hists[p] && { ...hists[p], whole: panel.hist } })),
    };
    drawCounts(ctx, full, selected, alpha, histOrder(drawn, legend), histogram(), HIST_SELECTED_OPACITY);
  } else if (selection?.box) {
    const { box } = selection;
    const panel = meta.panels[box.panel];
    const xa = panel && full[axisKey(panel.xaxis)];
    const ya = panel && full[axisKey(panel.yaxis)];
    if (!xa || !ya) return;
    const bx = box.x_range.map((v) => xa._offset + xa.l2p(v));
    const by = box.y_range.map((v) => ya._offset + ya.l2p(v));
    ctx.save();
    ctx.beginPath();
    ctx.rect(Math.min(...bx), Math.min(...by), Math.abs(bx[1] - bx[0]), Math.abs(by[1] - by[0]));
    ctx.clip();
    const boxed = { ...meta, panels: [panel] };
    drawCounts(ctx, full, boxed, alpha, histOrder(meta, legend), histogram(), HIST_SELECTED_OPACITY);
    ctx.restore();
  }
}

// Whether a panel's points lie under box plots.
function underBoxes(panel) {
  return Boolean(panel.points && panel.boxes?.length);
}

// Draws a composite's tile on each panel that `meta` places: `imageOf(panel)`
// is the composite (tiles as the series' images), or null for none. With
// `box` ({panel, x_range, y_range}), only that panel, clipped to the box.
function drawTiles(ctx, full, base, meta, imageOf, box = null) {
  const { width: w, height: h } = meta.grid;
  meta.panels.forEach((panel, p) => {
    if (box && box.panel !== p) return;
    const image = imageOf(panel);
    const xa = full[axisKey(panel.xaxis)];
    const ya = full[axisKey(panel.yaxis)];
    if (!image || !xa || !ya) return;
    const [x0, x1] = meta.x_ranges[panel.x];
    const [y0, y1] = meta.y_ranges[panel.y];
    const left = xa._offset + xa.l2p(x0);
    const right = xa._offset + xa.l2p(x1);
    const bottom = ya._offset + ya.l2p(y0);
    const top = ya._offset + ya.l2p(y1);
    ctx.save();
    ctx.beginPath();
    ctx.rect(xa._offset, ya._offset, xa._length, ya._length);
    ctx.clip();
    if (box) {
      const bx = box.x_range.map((v) => xa._offset + xa.l2p(v));
      const by = box.y_range.map((v) => ya._offset + ya.l2p(v));
      ctx.beginPath();
      ctx.rect(Math.min(...bx), Math.min(...by), Math.abs(bx[1] - bx[0]), Math.abs(by[1] - by[0]));
      ctx.clip();
    }
    const sx = (p % meta.ncol) * w;
    const sy = Math.floor(p / meta.ncol) * h;
    ctx.setTransform(base);
    ctx.translate(left, bottom);
    // Row 0 of a tile is the bottom bin.
    ctx.scale((right - left) / w, (top - bottom) / h);
    ctx.globalAlpha = 1;
    ctx.drawImage(image, sx, sy, w, h, 0, 0, w, h);
    ctx.restore();
  });
}
