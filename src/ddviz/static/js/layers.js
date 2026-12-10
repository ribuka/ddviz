// Series image layers drawn on one canvas from plotly's axes, instead of an
// image trace per panel and series: plotly then only draws the axes, and a
// legend click redraws the canvas instead of the figure. Each layer is drawn
// from a composite of its series (composite.js), kept until they change.
import { axisKey } from "./axiskey.js";
import { toPosition } from "./axisscale.js";
import { BAND, POINTS_UNDER_BOXES, drawBoxes } from "./boxes.js";
import { colorsNow, decode, levelColors, seriesColors } from "./colorscale.js";
import { Composites, compositeKey } from "./composite.js";
import { drawEcdfs } from "./ecdf.js";
import { HIST_OPACITY, HIST_SELECTED_OPACITY, drawHists, histOrder } from "./hist.js";
import { drawSmooths } from "./smooth.js";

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
// they take the series' colors.
export async function loadImages(source, meta = source) {
  const response = await fetch(`/api/images/${source.task}`);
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
  for (;;) {
    const version = colorsNow();
    const bitmaps = await decode(blobs, meta);
    if (lineBlobs) bitmaps.lines = await decode(lineBlobs, meta);
    if (version === colorsNow()) return bitmaps;
    closeImages(bitmaps);
  }
}

// Frees the decoded images of a result.
export function closeImages(bitmaps) {
  bitmaps?.forEach((bitmap) => bitmap?.close());
  bitmaps?.lines?.forEach((bitmap) => bitmap?.close());
}

// The canvas sits between plotly's two SVG layers: above the panels' grid and
// below the zoom box and the selection. It takes no pointer events. The
// series' state comes from the legend (legend.js); `histogram()` returns how
// the histograms are drawn ({stat, multiple, front, ...}: the height of their
// bars, "ratio", "ratio_panel" or "count", and how a figure of X alone puts
// them together, hist.js, and what lies in front, "points" or "hist",
// histmenu.js) and
// `smoothBand()` the band of the straight smoothing lines ("none",
// "prediction" or "confidence", smooth.js).
export class ImageLayers {
  constructor(gd, legend, histogram, smoothBand) {
    this.gd = gd;
    this.legend = legend;
    this.histogram = histogram;
    this.smoothBand = smoothBand;
    this.canvas = document.createElement("canvas");
    this.canvas.className = "image-layers";
    this.meta = null;
    this.bitmaps = null;
    // The selection: `{box}` (the box drawn on a panel of `meta`) until its
    // layer comes, then `{meta, bitmaps}` (the layer and the result it was
    // aggregated for), or null.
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
// composites, histogram, smoothBand}, as ImageLayers holds them) on `ctx`, whose pixels are the
// figure's CSS pixels (`full`: `gd._fullLayout`) through `base` (a
// DOMMatrix): the device pixel ratio on screen, the output's scale and
// offset in a copied image (`plotimage.js`). Each layer of series is drawn
// from its composite (composite.js), one tile per panel. The bars lie under
// every other layer, or with the bars in front (`barsInFront`) over the
// points, under the boxes, the selected rows and the smoothing lines, which
// lie over the points. The canvas is left with `base` and full opacity.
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
  paintLines(ctx, full, base, state);
  paintPoints(ctx, full, base, state);
  reset();
  if (front) paintHists(ctx, full, state);
  reset();
  const order = legend.order(meta.grid.n_series).reverse();
  drawBoxes(ctx, full, meta, seriesColors(meta), alpha, order);
  paintSelection(ctx, full, base, state);
  // The smoothing lines lie over every marker, the selected rows' too, and
  // like the boxes stay at full opacity over a selection; so do their
  // bands, which the inactive series do not draw. Drawing the layers leaves
  // transforms and opacities behind; start from CSS pixels.
  reset();
  drawSmooths(ctx, full, meta, seriesColors(meta), alpha, order, state.smoothBand(), legend.inactive);
  reset();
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
// plots alone, the outliers keep the points' opacity (`outlierClips`), so
// that showing the boxes leaves them as they are; under bars in front too,
// they fade with the rest, as without the boxes.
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
    const { inside, outside } = outlierClips(meta, front);
    const parts = (s) =>
      outside[s] ? [[fadedAlpha(s), inside[s]], [alpha(s), outside[s]]] : fadedAlpha(s);
    lifted = composites.take("lifted", compositeKey(bitmaps, order, parts));
  }
  drawTiles(ctx, full, base, meta, (panel) => {
    if (lifts(panel)) return lifted;
    return underBars(panel) ? faded : points;
  });
}

// The clips of `outlierClips` per meta, by whether the bars lie in front.
const clipsOf = new WeakMap();

// Returns the clips of the outliers of `meta` in its panels with points under
// box plots alone (`paintPoints`; `front` as `barsInFront`), in its images'
// space (tiles as panels, row 0 of a tile the bottom bin): per series,
// `outside` a Path2D over its outliers, or null for none, and `inside` one
// over the rest of those panels' tiles (both by the even-odd rule). The
// points come as pixels, so the statistics (`boxes`) find them: a point
// beyond the whiskers is an outlier by their definition. A pixel of a series
// is an outlier's where every level whose markers may cover it
// (`levelReach`) has it beyond its whiskers past the radius of the marker
// (`ddviz.shared.shapes.marker`): a pixel the marker of a point within the
// whiskers of some level may cover stays faded. A clip at the whisker would
// light up the outer half of the marker of the point at its end (a whisker
// ends at a row) on every box; past the radius, an outlier nearer the
// whisker than the marker's width keeps a part faded instead.
function outlierClips(meta, front) {
  let byFront = clipsOf.get(meta);
  if (!byFront) clipsOf.set(meta, (byFront = new Map()));
  if (!byFront.has(front)) byFront.set(front, buildOutlierClips(meta, front));
  return byFront.get(front);
}

// Builds the clips `outlierClips` returns for `meta` and `front`.
function buildOutlierClips(meta, front) {
  const { width: w, height: h, n_series: nSeries } = meta.grid;
  const inside = Array.from({ length: nSeries }, () => new Path2D());
  const outside = Array(nSeries).fill(null);
  meta.panels.forEach((panel, p) => {
    if (!underBoxes(panel) || (front && panel.hist)) return;
    const sx = (p % meta.ncol) * w;
    const sy = Math.floor(p / meta.ncol) * h;
    for (const path of inside) path.rect(sx, sy, w, h);
    for (const [s, spans] of boxSpans(meta, panel)) {
      for (const [left, right, rows] of columnRuns(spans)) {
        for (const [bottom, top] of rowGaps(rows, h)) {
          for (const path of [inside[s], (outside[s] ??= new Path2D())]) {
            path.rect(sx + left, sy + bottom, right - left, top - bottom);
          }
        }
      }
    }
  });
  return { inside, outside };
}

// Returns per series the spans of its boxes in `panel` of `meta`, in its
// tile's bins: the columns [left, right) its level's markers may cover
// (`levelReach`) and the rows [bottom, top) the markers of its points within
// the whiskers may cover (all of them when a whisker has no bin).
function boxSpans(meta, panel) {
  const { width: w, height: h } = meta.grid;
  const sizes = meta.symbol?.sizes.length ? meta.symbol.sizes : [meta.marker_size];
  const [x0, x1] = meta.x_ranges[panel.x];
  const [y0, y1] = meta.y_ranges[panel.y];
  const log = meta.y_log[panel.y];
  // The bin of a value (`ddviz.compute.aggregate._bin_expr`, before its
  // clip to the tile).
  const bin = (v) => Math.floor((toPosition(log, v) - y0) * (h / (y1 - y0)));
  const spans = new Map();
  for (const [level, s, , low, , , , high] of panel.boxes) {
    const radius = Math.floor(sizes[s % sizes.length] / 2);
    const [left, right] = levelReach(level, radius, x0, x1, w);
    const bottom = bin(low) - radius;
    const top = bin(high) + radius + 1;
    const rows = bottom <= top ? [bottom, top] : [0, h];
    if (!spans.has(s)) spans.set(s, []);
    spans.get(s).push({ left, right, rows });
  }
  return spans;
}

// Returns the columns [left, right) of a tile `w` bins wide over x positions
// `x0`..`x1` that the markers (of `radius` bins) of the points of `level` may
// cover: a point lies at the center of its band, its marker `radius` bins
// around its bin, or in a stack whose markers lie within `BAND` of the
// center (`ddviz.compute.stacks`). Where the bands are narrow, the markers
// of two levels may meet.
function levelReach(level, radius, x0, x1, w) {
  const scale = w / (x1 - x0);
  const center = (level - x0) * scale;
  const left = Math.min(Math.floor(center - BAND * scale), Math.floor(center) - radius);
  const right = Math.max(Math.floor(center + BAND * scale), Math.floor(center) + radius) + 1;
  return [Math.max(left, 0), Math.min(right, w)];
}

// Returns the runs of columns of `spans` (`boxSpans`) as [left, right, rows]:
// the columns between two edges of the spans, and the rows of the spans that
// cover them, for the columns some span covers.
function columnRuns(spans) {
  const edges = [...new Set(spans.flatMap(({ left, right }) => [left, right]))].sort((a, b) => a - b);
  const runs = [];
  for (let i = 0; i + 1 < edges.length; i += 1) {
    const [left, right] = [edges[i], edges[i + 1]];
    const rows = spans.filter((span) => span.left <= left && span.right >= right).map((span) => span.rows);
    if (rows.length) runs.push([left, right, rows]);
  }
  return runs;
}

// Returns the rows [bottom, top) of a tile `h` bins high that none of `rows`
// (each [bottom, top)) covers.
function rowGaps(rows, h) {
  const gaps = [];
  let from = 0;
  for (const [bottom, top] of [...rows].sort((a, b) => a[0] - b[0])) {
    if (Math.min(bottom, h) > from) gaps.push([from, Math.min(bottom, h)]);
    from = Math.max(from, top);
  }
  if (from < h) gaps.push([from, h]);
  return gaps;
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
