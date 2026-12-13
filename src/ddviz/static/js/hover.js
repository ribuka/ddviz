// Row-level hover over the image layers: the server looks up the row of the
// pixel under the cursor, and this module draws a plotly-like label. Over a
// box plot, near a straight smoothing line (fithover.js), over a bar of a
// figure of X alone or in front of the points (hist.js) or near a line of an
// ECDF (ecdf.js) or over a bar chart in a panel that draws no point
// (barchart.js), the label shows its numbers instead, from the meta.
import { axisKey } from "./axiskey.js";
import { barStatAt } from "./barchart.js";
import { errorName, statOf } from "./barmenu.js";
import { boxAt } from "./boxes.js";
import { levelColors, seriesColors, valueColor } from "./colorscale.js";
import { ecdfAt } from "./ecdf.js";
import { fitAt, fitText } from "./fithover.js";
import { GRADIENT_BAR, barAt, histAt, histOrder } from "./hist.js";
import { MISSING, MISSING_TEXT, levelText } from "./names.js";
import { counted } from "./plural.js";
import { formatTemporal, linearRange } from "./temporal.js";

const HOVER_DISTANCE = 20;

// Returns a hover value as text: a datetime, date or time column's
// (`kind`) as such (`temporal.js`), a number to 6 digits, a null (or NaN,
// which the server sends as null) as the missing level's text.
function formatValue(value, kind = null) {
  if (value === null) return MISSING_TEXT;
  const temporal = formatTemporal(kind, value);
  if (temporal !== null) return temporal;
  if (typeof value === "number" && !Number.isInteger(value)) {
    return value.toPrecision(6);
  }
  return String(value);
}

// Returns the name of a series in the hover label: its color level and its
// symbol level, those that have names. A gradient's single color has none.
function seriesName(meta, s) {
  const shapes = meta.color.shapes;
  const names = [];
  // Without a color column the one series has no name (the server sends "None").
  const color = meta.series[Math.floor(s / shapes)];
  // A gradient's missing level has a name; its own level has none.
  if (meta.color.column !== null && (meta.color.kind !== "gradient" || color === MISSING)) {
    names.push(levelText(color, meta.series));
  }
  if (meta.symbol) names.push(levelText(meta.symbol.levels[s % shapes], meta.symbol.levels));
  return names.join(", ");
}

// Returns the levels of the color or symbol column `column` that the hover
// tells a real "(null)" text apart from the missing level by, or [].
function roleLevels(meta, column) {
  if (meta.symbol?.column === column) return meta.symbol.levels;
  if (meta.color.column === column) return meta.series;
  return [];
}

// Returns a hover line of a column's value: a real "(null)" text of a color
// or symbol column with the missing level marked as text, as the legend.
function valueLine(meta, column, value) {
  if (value === MISSING_TEXT) return `${column}: ${levelText(value, roleLevels(meta, column))}`;
  return `${column}: ${formatValue(value, meta.temporal[column])}`;
}

// Returns the line of a color level's name, as the label of a box plot names
// its series' color level: none without a color column, nor for a
// gradient's own level.
function colorLine(meta, level) {
  const color = meta.series[level];
  if (meta.color.column === null || (meta.color.kind === "gradient" && color !== MISSING)) return [];
  return [`${meta.color.column}: ${levelText(color, meta.series)}`];
}

// Returns the line of bin `bin` of the histogram of `panel` (one of meta's
// panels), along its x or its y column (`hist.axis`): the column's name and
// a numeric column's range, "[a, b)" ("[a, b]" for the last bin), its edges
// as values (powers of 10 of the positions of a log axis); a categorical
// one's level.
function binLine(meta, panel, bin) {
  const { hist } = panel;
  const column = histColumn(meta, panel);
  if (!hist.edges) return `${column}: ${levelText(meta.axis_levels[column][bin], meta.axis_levels[column])}`;
  const value = (position) => edgeText(meta, panel, position);
  const last = bin === hist.edges.length - 2;
  return `${column}: [${value(hist.edges[bin])}, ${value(hist.edges[bin + 1])}${last ? "]" : ")"}`;
}

// Returns the column the histogram of `panel` (one of meta's panels)
// counts: its x or its y column (`hist.axis`).
function histColumn(meta, panel) {
  return panel.hist.axis === "x" ? meta.x_columns[panel.x] : meta.y_columns[panel.y];
}

// Returns the value of a bin edge of the histogram of `panel` (one of meta's
// panels), its position on the axis of the column counted, as text: a power
// of 10 of the position on a log axis.
function edgeText(meta, panel, position) {
  const log = panel.hist.axis === "x" ? meta.x_log[panel.x] : meta.y_log[panel.y];
  return formatValue(log ? 10 ** position : position, meta.temporal[histColumn(meta, panel)] ?? null);
}

// Returns the lines of the hover of the line `line` of an ECDF (`ecdfAt`,
// ecdf.js) in `panel` (one of meta's panels): its color level, the right edge
// of the bin at the cursor, and the rows counted up to it and their
// percentage of the level's rows and of every level's rows in the panel.
function ecdfLines(meta, panel, { level, bin, count, ratio, ratioPanel }) {
  return [
    ...colorLine(meta, level),
    `${histColumn(meta, panel)}: ≤ ${edgeText(meta, panel, panel.hist.edges[bin + 1])}`,
    `Cumulative count: ${count.toLocaleString()}`,
    `Cumulative ratio: ${ratio.toFixed(1)}%`,
    `Cumulative ratio of panel: ${ratioPanel.toFixed(1)}%`,
  ];
}

// Returns the first lines of the label of a box plot or a bar of a bar
// chart of level `level` and series `series` in panel `p`: its x level (none
// in the one band, which is no column of the data), its color level and its
// symbol level, those that have names.
function groupLines(meta, p, level, series) {
  const x = meta.x_columns[meta.panels[p].x];
  const lines = meta.one_band ? [] : [`${x}: ${meta.axis_levels[x][level]}`];
  const shapes = meta.color.shapes;
  const color = meta.series[Math.floor(series / shapes)];
  if (meta.color.column !== null && (meta.color.kind !== "gradient" || color === MISSING)) {
    lines.push(`${meta.color.column}: ${levelText(color, meta.series)}`);
  }
  if (meta.symbol) {
    lines.push(`${meta.symbol.column}: ${levelText(meta.symbol.levels[series % shapes], meta.symbol.levels)}`);
  }
  return lines;
}

// Returns the lines of the label of the bar `placed` of panel `p` of `meta`
// (`placedBars`, barchart.js: its `bar` is `[level, series, n, value, low,
// high]`): its group (`groupLines`), its statistic of the y column,
// "Mean(price): 12.5", and its rows; with an error bar, its ends,
// "Standard error: 11.2 – 13.8"; of stacked bars, the sum of the values of
// its level, "Total: 30", and of bars stacked to 100 % its share,
// "Share: 78.6%".
export function barStatLines(meta, p, placed) {
  const { bar, total, share } = placed;
  const [level, series, n, value, low, high] = bar;
  const y = meta.y_columns[meta.panels[p].y];
  const kind = meta.temporal[y] ?? null;
  const lines = [
    ...groupLines(meta, p, level, series),
    `${statOf(meta.bar_stat, y)}: ${formatValue(value, kind)}`,
    `Rows: ${n.toLocaleString("en-US")}`,
  ];
  if (low !== null && low !== undefined) {
    lines.push(`${errorName(meta.bar_error)}: ${formatValue(low, kind)} – ${formatValue(high, kind)}`);
  }
  if (total !== null) lines.push(`Total: ${formatValue(total, kind)}`);
  if (share !== null) lines.push(`Share: ${share.toFixed(1)}%`);
  return lines;
}

// Puts the label right of the cursor, or left of it where the right has no
// room, and keeps it inside the plot (a label wider than the room left of
// the cursor, of long names, would start left of the plot).
function placeLabel(label, gd, cx, cy) {
  const width = label.offsetWidth;
  const flip = cx + 12 + width > gd.clientWidth;
  const left = flip ? cx - 12 - width : cx + 12;
  label.style.left = `${Math.max(0, left)}px`;
  label.style.top = `${Math.max(0, cy - label.offsetHeight / 2)}px`;
}

// Returns where the cursor is: its panel, its position in bins, and the
// screen pixels per bin, or null away from every panel.
function locate(gd, meta, event) {
  const rect = gd.getBoundingClientRect();
  const px = event.clientX - rect.left;
  const py = event.clientY - rect.top;
  const full = gd._fullLayout;
  for (let panel = 0; panel < meta.panels.length; panel++) {
    const { xaxis, yaxis, x: xi, y: yj } = meta.panels[panel];
    const xa = full[axisKey(xaxis)];
    const ya = full[axisKey(yaxis)];
    const lx = px - xa._offset;
    const ly = py - ya._offset;
    if (lx < -HOVER_DISTANCE || lx > xa._length + HOVER_DISTANCE) continue;
    if (ly < -HOVER_DISTANCE || ly > ya._length + HOVER_DISTANCE) continue;
    const x = xa.p2l(lx);
    const y = ya.p2l(ly);
    const [xr0, xr1] = linearRange(xa);
    const [yr0, yr1] = linearRange(ya);
    const x0 = meta.x_ranges[xi][0];
    const y0 = meta.y_ranges[yj][0];
    const dxBin = (meta.x_ranges[xi][1] - x0) / meta.grid.width;
    const dyBin = (meta.y_ranges[yj][1] - y0) / meta.grid.height;
    return {
      panel,
      xa,
      ya,
      x0,
      y0,
      fx: (x - x0) / dxBin,
      fy: (y - y0) / dyBin,
      // Pixels per bin, positive on a reversed axis too (`axisdirection.js`).
      sx: xa._length / (Math.abs(xr1 - xr0) / dxBin),
      sy: ya._length / (Math.abs(yr1 - yr0) / dyBin),
      dxBin,
      dyBin,
    };
  }
  return null;
}

// Attaches the hover to the plot element once; `getMeta` returns the meta of
// the result whose images are drawn (the overview or a zoomed view). Only one
// lookup is in flight; moves during it collapse into the latest one. It
// returns what hides the hover and drops the answers still in flight, for a
// change that makes them wrong (another result, the series made invisible
// by the opacity 0 or visible again). `histogram()` returns how the
// histograms are drawn ({stat, multiple, front, ...}: the height of their
// bars, "ratio", "ratio_panel" or "count", and how a figure of X alone puts
// them together, hist.js, and what lies in front, "points" or "hist",
// histmenu.js).
export function attachHover(gd, getMeta, legend, onTiming, histogram) {
  const label = document.getElementById("hover-label");
  const ring = document.getElementById("hover-ring");
  let queued = null;
  let busy = false;
  // Bumped by the function returned: a lookup of an older one shows nothing.
  let epoch = 0;

  function hide() {
    label.hidden = true;
    ring.hidden = true;
  }

  async function show(event) {
    const meta = getMeta();
    if (!meta) return;
    const mine = epoch;
    const at = locate(gd, meta, event);
    if (!at) {
      hide();
      return;
    }
    if (showOwn(meta, at, event)) return;
    // The series drawn invisible (inactive at opacity 0) are not found.
    const hidden = legend.hidden();
    // The points' order: the topmost drawn point answers.
    const order = legend.pointOrder(meta.grid.n_series);
    const query = new URLSearchParams({
      task: meta.task,
      panel: at.panel,
      fx: at.fx,
      fy: at.fy,
      sx: at.sx,
      sy: at.sy,
      order: order.join(","),
      hidden: [...hidden].join(","),
    });
    const started = performance.now();
    const response = await fetch(`/api/hover?${query}`);
    const body = await response.json();
    onTiming?.(performance.now() - started);
    const hit = body.hit;
    if (mine !== epoch) return;
    if (!hit || meta !== getMeta()) {
      hide();
      return;
    }
    const cx = at.xa._offset + at.xa.l2p(at.x0 + (hit.bx + 0.5) * at.dxBin);
    const cy = at.ya._offset + at.ya.l2p(at.y0 + (hit.by + 0.5) * at.dyBin);
    // Of the axis columns, the panel's own x and y show: the row may lack the others.
    const panel = meta.panels[at.panel];
    const own = new Set([meta.x_columns[panel.x], meta.y_columns[panel.y]]);
    const others = new Set([...meta.x_columns, ...meta.y_columns].filter((c) => !own.has(c)));
    const lines = Object.entries(hit.values)
      .filter(([k]) => !others.has(k))
      .map(([k, v]) => valueLine(meta, k, v));
    lines.push(`Row: ${hit.row}`);
    const series = seriesName(meta, hit.series);
    const ofSeries = series === "" ? "" : ` (${series}: ${counted(hit.count, "row")})`;
    lines.push(`This pixel: ${counted(hit.pixel_count, "row")}${ofSeries}`);
    label.textContent = lines.join("\n");
    const column = meta.color.column;
    label.style.background =
      meta.color.kind === "gradient" && typeof hit.values[column] === "number"
        ? valueColor(meta, hit.values[column])
        : // A gradient's own series has no color (its column may be left out of the hover).
          (seriesColors(meta)[hit.series] ?? "#444");
    label.hidden = false;
    ring.hidden = false;
    ring.style.left = `${cx}px`;
    ring.style.top = `${cy}px`;
    placeLabel(label, gd, cx, cy);
  }

  // Shows the numbers of a box plot beside the cursor: no lookup, the meta
  // holds them.
  function showBox(meta, p, box, event) {
    const [level, series, n, low, q1, median, q3, high] = box;
    const kind = meta.temporal[meta.y_columns[meta.panels[p].y]];
    showGroup(meta, series, [
      ...groupLines(meta, p, level, series),
      `Upper whisker: ${formatValue(high, kind)}`,
      `75%: ${formatValue(q3, kind)}`,
      `50%: ${formatValue(median, kind)}`,
      `25%: ${formatValue(q1, kind)}`,
      `Lower whisker: ${formatValue(low, kind)}`,
      `Rows: ${n.toLocaleString("en-US")}`,
    ], event);
  }

  // Shows the numbers of a bar of a bar chart beside the cursor
  // (`barStatLines`): no lookup, the meta holds them.
  function showBarStat(meta, p, placed, event) {
    showGroup(meta, placed.bar[1], barStatLines(meta, p, placed), event);
  }

  // Shows `lines` beside the cursor on the color of series `series`.
  function showGroup(meta, series, lines, event) {
    label.textContent = lines.join("\n");
    label.style.background = seriesColors(meta)[series] ?? "#444";
    label.hidden = false;
    ring.hidden = true;
    const rect = gd.getBoundingClientRect();
    const cx = event.clientX - rect.left;
    const cy = event.clientY - rect.top;
    placeLabel(label, gd, cx, cy);
  }

  // Shows what the meta holds under the cursor (`at`, `locate`), without a
  // lookup: the bars of a figure of X alone (which draws no point; the label
  // hides off them), a bar in front of the points, a box plot, a straight
  // smoothing line or, in a panel that draws no point, a bar of a bar chart,
  // the first found. Returns whether it did, so that no row is looked up.
  function showOwn(meta, at, event) {
    if (meta.hist_only) {
      showBar(meta, at, event);
      return true;
    }
    const rect = gd.getBoundingClientRect();
    const px = event.clientX - rect.left;
    const py = event.clientY - rect.top;
    const { stat, front } = histogram();
    if (front === "hist") {
      const opacity = (c) => legend.colorOpacity(c);
      const bar = barAt(meta, gd._fullLayout, at.panel, px, py, stat, histOrder(meta, legend), opacity);
      if (bar) {
        showBarLabel(meta, at.panel, bar, px, py);
        return true;
      }
    }
    // The series drawn invisible (inactive at opacity 0) are not found.
    const hidden = legend.hidden();
    const x = at.x0 + at.fx * at.dxBin;
    const y = at.y0 + at.fy * at.dyBin;
    const box = boxAt(meta, at.panel, x, y, hidden);
    if (box) {
      showBox(meta, at.panel, box, event);
      return true;
    }
    const fit = fitAt(meta.panels[at.panel], at.xa, at.ya, px, py, HOVER_DISTANCE, hidden);
    if (fit) {
      showFit(meta, at.panel, fit, px, py);
      return true;
    }
    // The bar charts lie behind the points: a panel that draws points
    // answers with their rows.
    const bar = meta.panels[at.panel].points ? null : barStatAt(meta, at.panel, x, y, hidden);
    if (bar) showBarStat(meta, at.panel, bar, event);
    return Boolean(bar);
  }

  // Shows the numbers of the line of an ECDF near the cursor (`at`,
  // `locate`) or of the bar of a figure of X alone under it beside it, or
  // hides the label without one: no lookup, the meta holds them.
  function showBar(meta, at, event) {
    const rect = gd.getBoundingClientRect();
    const px = event.clientX - rect.left;
    const py = event.clientY - rect.top;
    const order = histOrder(meta, legend);
    const opacity = (c) => legend.colorOpacity(c);
    const shown = histogram();
    const line = ecdfAt(meta, gd._fullLayout, at.panel, px, py, shown.stat, order, opacity, HOVER_DISTANCE);
    if (line) {
      showLabel(meta, line.level, ecdfLines(meta, meta.panels[at.panel], line), px, py);
      return;
    }
    const x = at.x0 + at.fx * at.dxBin;
    const y = at.y0 + at.fy * at.dyBin;
    const bar = histAt(meta, at.panel, x, y, shown, order, opacity, at.xa);
    if (bar) showBarLabel(meta, at.panel, bar, px, py);
    else hide();
  }

  // Shows the numbers of bar `bar` (`barOf`, hist.js) of panel `p` beside the
  // cursor at (cx, cy): its color level, its bin, its rows and their
  // percentage of the level's rows and of every level's rows in the panel,
  // and of the bin's rows for bars filled to 100 % (`share`).
  function showBarLabel(meta, p, { level, bin, count, ratio, ratioPanel, share }, cx, cy) {
    const lines = [
      ...colorLine(meta, level),
      binLine(meta, meta.panels[p], bin),
      `Count: ${count.toLocaleString()}`,
      `Ratio: ${ratio.toFixed(1)}%`,
      `Ratio (panel): ${ratioPanel.toFixed(1)}%`,
    ];
    if (share !== undefined) lines.push(`Share: ${share.toFixed(1)}%`);
    showLabel(meta, level, lines, cx, cy);
  }

  // Shows `lines` of color level `level` beside the cursor at (cx, cy), on
  // the level's color.
  function showLabel(meta, level, lines, cx, cy) {
    label.textContent = lines.join("\n");
    label.style.background = levelColors(meta)[level] ?? GRADIENT_BAR;
    label.hidden = false;
    ring.hidden = true;
    placeLabel(label, gd, cx, cy);
  }

  // Shows the numbers of a straight smoothing line beside the cursor at
  // (cx, cy): no lookup, the meta holds them.
  function showFit(meta, p, [series, fit], cx, cy) {
    const kind = meta.temporal[meta.x_columns[meta.panels[p].x]] ?? null;
    label.textContent = fitText(fit, seriesName(meta, series), kind).join("\n");
    label.style.background = seriesColors(meta)[series] ?? "#444";
    label.hidden = false;
    ring.hidden = true;
    placeLabel(label, gd, cx, cy);
  }

  async function pump() {
    busy = true;
    while (queued) {
      const event = queued;
      queued = null;
      try {
        await show(event);
      } catch (error) {
        console.error(error);
      }
    }
    busy = false;
  }

  gd.addEventListener("mousemove", (event) => {
    if (event.buttons) {
      hide();
      return;
    }
    queued = event;
    if (!busy) pump();
  });
  gd.addEventListener("mouseleave", () => {
    queued = null;
    hide();
  });
  return () => {
    epoch += 1;
    queued = null;
    hide();
  };
}
