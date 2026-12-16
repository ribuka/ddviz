// The legend, in HTML beside the figure so that a scrolled grid does not hide
// it. Clicks fade series instead of hiding them, as flat-pca's plot_legend.js:
// a click toggles a level; a right click makes only that level active, or
// every level again when only it already is. The image layers (layers.js)
// and the hover follow its state. A level without rows over the whole ranges
// of the filter (left out by the filter when the levels are those of every
// row: zonemenu.js) stays, its name grayed and struck through, so that the
// colors of the others do not move (`emptyLevels`). A zoom, a pan or a new
// size marks none of the levels it leaves without rows: the legend stays as
// the overview's, as in other tools. A result of other levels (another
// filter) starts with every level active (`set`).
//
// With a symbol beside the color (`meta.symbol`), the color levels and
// the symbol levels (marker shapes) are two legends, each toggled on its
// own: a series (a pair of a color and a symbol level) is inactive when
// either of its levels is. A right click on an item's marker opens the menu
// of the markers (`onMarkerMenu`): on a color item, the level's color and the
// size of every series' markers, or the scale's menu for the intervals of a
// numeric column; on a symbol item, the level's shape and the size of its
// shapes.
//
// A numeric color column shows its scale instead (colorscale.js): a color
// bar for a gradient, or its intervals in colors spread over the scale. A
// right click on the bar, on the title or on an interval's marker opens the
// scale's menu, which also has the size of the markers. Intervals fewer than
// asked for (`fewerIntervals`) put a warning mark at the right end of the
// title, whose tooltip tells how many and why.
//
// The missing level (`MISSING`, names.js: the rows of a null or NaN value,
// drawn with "Show null rows") is the last item of either legend, shown as
// "(null)". Under a gradient's bar it is an item of its own, toggled and
// colored as the levels; a gradient without a finite value shows it alone,
// without a bar. Its marker's menu changes its color (or shape and size),
// whatever the kind of the color column.
//
// An inactive series is drawn at `inactiveOpacity` (`plot.legend.
// inactive_opacity` of the settings, `GET /api/settings`); at 0 it is hidden,
// and the hover does not find it (`hidden`). The legend's own inactive items
// stay at app.css's opacity, so that they can be clicked back at 0.
import { cssColor, isMissingLevel, levelColors } from "./colorscale.js";
import { hasMissing, levelText } from "./names.js";
import { shapeCanvas } from "./shapepanel.js";
import { formatTemporal } from "./temporal.js";

// Until the settings come.
const INACTIVE_OPACITY = 0.15;

// Returns the levels of a result (its meta) that draw nothing, each
// legend's indexes (`{color, shape}` sets): no series of theirs has an
// image, a box plot or a smoothing line, and they have no lines and no bars
// of a histogram. They have no rows over the result's ranges.
export function drawnNothing(meta) {
  const drawn = new Set(meta.images.flatMap((image, i) => (image === null ? [] : [i])));
  // The lines of color level `c` (`meta.line_images`) are of its first series.
  (meta.line_images ?? []).forEach((image, c) => {
    if (image !== null) drawn.add(c * meta.color.shapes);
  });
  for (const panel of meta.panels) {
    for (const box of panel.boxes) drawn.add(box[1]);
    for (const line of panel.smooths) drawn.add(line[0]);
    // The bars of color level `c` are of its first series, as its lines.
    for (const [c] of panel.hist?.counts ?? []) drawn.add(c * meta.color.shapes);
  }
  const shapes = meta.color.shapes;
  const hasColor = new Set([...drawn].map((s) => Math.floor(s / shapes)));
  const hasShape = new Set([...drawn].map((s) => s % shapes));
  return {
    color: new Set(meta.series.flatMap((_, i) => (hasColor.has(i) ? [] : [i]))),
    shape: new Set((meta.symbol?.levels ?? []).flatMap((_, i) => (hasShape.has(i) ? [] : [i]))),
  };
}

// Whether two results (their metas) have the same levels in their legends:
// the same color and symbol levels, and the same color scale and cuts of a
// numeric color or symbol column (which the lock of the axes may keep over
// another filter). The index of a level is then that of the same level in
// both.
export function sameLevels(a, b) {
  const levels = (meta) => JSON.stringify([meta.series, meta.symbol?.levels ?? null, meta.color.scale ?? null, meta.cuts ?? null]);
  return levels(a) === levels(b);
}

// Returns the levels the legend marks without rows for a result (its meta),
// as `drawnNothing`: those the overview of the result's filter draws
// nothing of (`overview`, its meta; the result itself for an overview), so
// that a zoom, a pan or a new size changes no mark. A view of another
// filter than the overview's (`overview` null), or of other levels
// (`sameLevels`), marks the levels the server found without a row among the
// rows of its filter (`meta.empty_levels`: only of a color or symbol column
// that keeps the levels of every row), and none without them.
export function emptyLevels(meta, overview) {
  if (overview !== null && sameLevels(meta, overview)) return drawnNothing(overview);
  const found = meta.empty_levels ?? { color: [], symbol: [] };
  return { color: new Set(found.color), shape: new Set(found.symbol) };
}

// Returns the text of the warning on a numeric color column's intervals
// (its meta's `color`) when they are fewer than the `n` asked for: cuts of
// the same value are one (ddviz.compute.cuts), so tied values at the rows'
// quantiles, or a column of one finite value, leave fewer. The missing level
// is not an interval. Null when they are `n`, for another coloring, and
// without a finite value (no breaks), which has no interval at all.
export function fewerIntervals(color) {
  if (color.kind !== "bins") return null;
  const { n, by } = color.bins;
  const k = color.scale.breaks.length - 1;
  if (k < 1 || k >= n) return null;
  const reason = by === "values" ? "all values are equal" : "tied values";
  return `Only ${k} of ${n} intervals: ${reason}`;
}

export class Legend {
  // `element` holds the items; `onChange` runs after each click, `onMenu`
  // with the right click's event on a numeric column's scale, and
  // `onMarkerMenu` with the right click's event on a marker, its legend
  // ("color" or "shape") and the item's index.
  constructor(element, onChange, onMenu, onMarkerMenu) {
    this.element = element;
    this.onChange = onChange;
    this.onMenu = onMenu;
    this.onMarkerMenu = onMarkerMenu;
    this.series = [];
    this.shapes = [];
    // Inactive color levels and symbol levels; `inactive` holds the series
    // they make inactive.
    this.off = { color: new Set(), shape: new Set() };
    this.inactive = new Set();
    this.empty = { color: new Set(), shape: new Set() };
    this.inactiveOpacity = INACTIVE_OPACITY;
  }

  // Returns the opacity series `s` is drawn at.
  opacity(s) {
    return this.inactive.has(s) ? this.inactiveOpacity : 1;
  }

  // Returns the opacity the lines of color level `c` are drawn at: the
  // symbol levels do not split the lines, so only the color legend fades them.
  colorOpacity(c) {
    return this.off.color.has(c) ? this.inactiveOpacity : 1;
  }

  // Returns the series drawn invisible (inactive at opacity 0), which the
  // hover does not find.
  hidden() {
    return this.inactiveOpacity === 0 ? this.inactive : new Set();
  }

  // Shows the levels of a result (its meta): the color column is the title
  // (none for a single color, which shows no color legend).A result of the same levels keeps their
  // state. `empty` marks the levels without rows (`emptyLevels`); by
  // default those the result draws nothing of, for an overview.
  set(meta, empty = drawnNothing(meta)) {
    const shapes = meta.symbol?.levels ?? [];
    const same = (a, b) => a.length === b.length && a.every((s, i) => s === b[i]);
    if (!same(meta.series, this.series) || !same(shapes, this.shapes)) {
      this.off.color.clear();
      this.off.shape.clear();
    }
    this.title = meta.color.column;
    this.color = meta.color;
    this.meta = meta;
    this.series = meta.series;
    this.shapes = shapes;
    this.update();
    this.empty = empty;
    this.render();
  }

  // Returns which levels are inactive, with the levels they are of, for a
  // graph tab left (docs/spec/ui-state.md, "グラフのタブ").
  state() {
    return {
      series: this.series,
      shapes: this.shapes,
      off: { color: new Set(this.off.color), shape: new Set(this.off.shape) },
    };
  }

  // Takes the inactive levels of `state` (`state()`) back into an empty
  // legend: the next result of the same levels shows them so (`set`).
  restoreState(state) {
    this.series = state.series;
    this.shapes = state.shapes;
    this.off = { color: new Set(state.off.color), shape: new Set(state.off.shape) };
  }

  clear() {
    this.series = [];
    this.shapes = [];
    this.color = null;
    this.meta = null;
    this.off.color.clear();
    this.off.shape.clear();
    this.inactive.clear();
    this.element.replaceChildren();
  }

  render() {
    this.element.replaceChildren(...this.entries().map((entry) => this.node(entry)));
  }

  // Returns what the legend shows, from the top: the page draws it as
  // elements (`render`), a copied graph image on a canvas (`legendimage.js`).
  // Each entry is one of
  // - `{type: "title", text, legend: "color" | "shape", scale, warning}`: a
  //   legend's title; `scale` for a numeric color column's, `warning` the
  //   text of its mark (`fewerIntervals`) or null. A copied image leaves the
  //   mark out: it guides the use of the page, and is not of the figure;
  // - `{type: "item", legend, i, text, color, kernel, inactive, empty}`: a
  //   level's item, its marker a disc of `color` or the shape `kernel`;
  // - `{type: "bar", stops, ticks, inactive}`: a gradient's color bar, the
  //   colors from its low end up and the ticks from the top down.
  // An item marked `empty` has no rows (`emptyLevels`): its name is grayed
  // and struck through.
  entries() {
    if (!this.meta) return [];
    const entries = this.color.kind === "gradient" ? this.barEntries() : this.colorEntries();
    if (this.meta.symbol) entries.push(...this.shapeEntries());
    return entries;
  }

  // The color legend: none for a single color (Color empty), whose one item
  // would tell nothing. The title is the column's name alone: the intervals'
  // items and the scale's menu tell how a numeric column is cut.
  colorEntries() {
    if (this.title === null) return [];
    const colors = levelColors(this.meta);
    const items = this.series.map((name, i) =>
      this.itemEntry("color", i, levelText(name, this.series), { color: colors[i] }),
    );
    return [this.titleEntry(), ...items];
  }

  shapeEntries() {
    const { column, kernels } = this.meta.symbol;
    const items = this.shapes.map((name, i) =>
      this.itemEntry("shape", i, levelText(name, this.shapes), { kernel: kernels[i] }),
    );
    return [{ type: "title", text: column, legend: "shape", scale: false, warning: null }, ...items];
  }

  titleEntry() {
    const scale = this.color.kind !== "levels";
    return { type: "title", text: this.title, legend: "color", scale, warning: fewerIntervals(this.color) };
  }

  itemEntry(legend, i, text, marker) {
    const inactive = this.off[legend].has(i);
    const empty = this.empty[legend].has(i);
    return { type: "item", legend, i, text, color: null, kernel: null, ...marker, inactive, empty };
  }

  // A gradient's color bar, high values at the top, and under it the missing
  // level's item; only the item without a finite value.
  barEntries() {
    const missing = hasMissing(this.series);
    const last = this.series.length - 1;
    const missingEntries = () =>
      missing
        ? [this.itemEntry("color", last, levelText(this.series[last]), { color: levelColors(this.meta)[last] })]
        : [];
    if (missing && last === 0) return [this.titleEntry(), ...missingEntries()];
    const [lo, hi] = this.color.range;
    const bar = {
      type: "bar",
      stops: [...Array(11).keys()].map((i) => cssColor(i / 10)),
      ticks: [hi, (lo + hi) / 2, lo].map((value) => formatTick(value, this.color.temporal)),
      inactive: this.off.color.has(0),
    };
    return [this.titleEntry(), bar, ...missingEntries()];
  }

  // Returns the element of an entry (`entries`).
  node(entry) {
    if (entry.type === "title") return this.titleNode(entry);
    if (entry.type === "item") return this.itemNode(entry);
    return this.barNode(entry);
  }

  // The title; for a numeric column, a right click opens the scale's menu
  // (on the warning mark too). A long name ends in "…" before the mark,
  // which keeps its size.
  titleNode({ text, legend, scale, warning }) {
    const title = document.createElement("div");
    title.className = "legend-title";
    title.classList.toggle("shapes", legend === "shape");
    const name = document.createElement("span");
    name.className = "legend-title-name";
    name.textContent = text;
    title.append(name);
    if (warning) {
      const mark = document.createElement("span");
      mark.className = "legend-warning";
      mark.setAttribute("role", "img");
      mark.setAttribute("aria-label", warning);
      mark.title = warning;
      title.append(mark);
    }
    title.title = text;
    if (scale) {
      title.classList.add("scale");
      title.title = `${text}
Right-click to change the coloring`;
      title.addEventListener("contextmenu", (event) => {
        event.preventDefault();
        this.onMenu(event);
      });
    }
    return title;
  }

  // One item of a legend.
  itemNode({ legend: kind, i, text, color, kernel, inactive, empty }) {
    const item = document.createElement("div");
    item.className = "legend-item";
    item.classList.toggle("inactive", inactive);
    item.classList.toggle("empty", empty);
    const marker = document.createElement("span");
    marker.className = "legend-marker";
    const swatch = document.createElement("span");
    swatch.className = "swatch";
    if (kernel) {
      swatch.classList.add("shape");
      swatch.append(shapeCanvas(kernel));
    } else {
      swatch.style.background = color;
    }
    marker.append(swatch);
    // A long name ends in "…" within the side pane; its tooltip has it whole.
    const name = document.createElement("span");
    name.className = "legend-name";
    name.textContent = text;
    item.title = empty ? `${text}
No rows to draw in the whole range` : text;
    item.append(marker, name);
    item.addEventListener("click", () => this.toggle(kind, i));
    item.addEventListener("contextmenu", (event) => {
      event.preventDefault();
      this.isolate(kind, i);
    });
    marker.classList.add("menu");
    marker.title = this.markerTip(kind, i);
    marker.addEventListener("contextmenu", (event) => {
      event.preventDefault();
      event.stopPropagation();
      this.onMarkerMenu(event, kind, i);
    });
    return item;
  }

  // The tooltip of a marker of a legend (`kind` "color" or "shape").
  markerTip(kind, i) {
    if (kind === "shape") return "Right-click to change this level's shape and size";
    if (this.color.kind === "bins" && !isMissingLevel(this.meta, i)) return "Right-click to change the coloring";
    return "Right-click to change the color and the marker size";
  }

  barNode({ stops, ticks, inactive }) {
    const bar = document.createElement("div");
    bar.className = "colorbar";
    const strip = document.createElement("div");
    strip.className = "colorbar-strip";
    strip.style.background = `linear-gradient(to top, ${stops.join(", ")})`;
    const labels = document.createElement("div");
    labels.className = "colorbar-ticks";
    for (const text of ticks) {
      const tick = document.createElement("span");
      tick.textContent = text;
      labels.append(tick);
    }
    bar.append(strip, labels);
    bar.title = "Right-click to change the coloring";
    bar.classList.toggle("inactive", inactive);
    bar.addEventListener("contextmenu", (event) => {
      event.preventDefault();
      this.onMenu(event);
    });
    return bar;
  }

  // Whether the color legend has no items to toggle: a gradient without its
  // missing level.
  barOnly(kind) {
    return kind === "color" && this.color?.kind === "gradient" && !hasMissing(this.series);
  }

  toggle(kind, i) {
    if (this.barOnly(kind)) return;
    const off = this.off[kind];
    if (!off.delete(i)) off.add(i);
    this.changed();
  }

  isolate(kind, i) {
    if (this.barOnly(kind)) return;
    const levels = kind === "color" ? this.series : this.shapes;
    const off = this.off[kind];
    const isolated = levels.every((_, j) => off.has(j) !== (j === i));
    off.clear();
    if (!isolated) levels.forEach((_, j) => j !== i && off.add(j));
    this.changed();
  }

  // Makes the series of the inactive levels inactive.
  update() {
    this.inactive.clear();
    if (!this.meta) return;
    const shapes = this.meta.color.shapes;
    for (let s = 0; s < this.meta.grid.n_series; s++) {
      if (this.off.color.has(Math.floor(s / shapes)) || this.off.shape.has(s % shapes)) {
        this.inactive.add(s);
      }
    }
  }

  changed() {
    this.update();
    this.render();
    this.onChange();
  }

  // Returns the series from the top drawn layer down: active series before
  // inactive ones (which sit behind), later series above earlier ones.
  order(nSeries) {
    const down = [...Array(nSeries).keys()].reverse();
    return [...down.filter((s) => !this.inactive.has(s)), ...down.filter((s) => this.inactive.has(s))];
  }

  // Returns the series of the points from the top drawn layer down: as
  // `order`, but of the series of the same activity, those of the missing
  // color level (`isMissingLevel`) sit behind the others, so that a gray
  // point does not cover the colored ones. The box plots and the smoothing
  // lines keep `order`.
  pointOrder(nSeries) {
    return this.missingBehind(nSeries, (s) => this.inactive.has(s));
  }

  // Returns the series of the lines joining the points (each at its color
  // level's first series) from the top drawn layer down, as `pointOrder`;
  // a line is inactive by its color level alone, as `colorOpacity` fades it.
  lineOrder(nSeries) {
    const shapes = this.meta?.color.shapes ?? 1;
    return this.missingBehind(nSeries, (s) => this.off.color.has(Math.floor(s / shapes)));
  }

  // Returns the series from the top drawn layer down: the active non-missing
  // ones, the active missing ones, the inactive non-missing ones and the
  // inactive missing ones (`inactive(s)`), each later series above earlier ones.
  missingBehind(nSeries, inactive) {
    const shapes = this.meta?.color.shapes ?? 1;
    const missing = (s) => !!this.meta && isMissingLevel(this.meta, Math.floor(s / shapes));
    const down = [...Array(nSeries).keys()].reverse();
    const group = (off, miss) => down.filter((s) => inactive(s) === off && missing(s) === miss);
    return [...group(false, false), ...group(false, true), ...group(true, false), ...group(true, true)];
  }
}

// Returns a tick of a gradient: a datetime, date or time column's (`kind`) as such.
function formatTick(value, kind) {
  const temporal = formatTemporal(kind, value);
  if (temporal !== null) return temporal;
  // An integer of 16 digits or more is shown as 4 significant digits, as the
  // others, so that the tick fits the side pane.
  if (Math.abs(value) >= 1e15) return value.toPrecision(4);
  return Number.isInteger(value) ? String(value) : Number(value.toPrecision(4)).toString();
}
