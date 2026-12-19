// The page: drop columns on the graph builder's zones, plot, zoom and pan,
// resize, hover, select rows with a box, and filter rows.
import { ActivityBar } from "./activitybar.js";
import { decorate } from "./axisdialog.js";
import { AxisControls } from "./axiscontrols.js";
import { AxisRanges, autoRanges, axisColumns, lockable, movedAxes } from "./axisranges.js";
import { axisKey } from "./axiskey.js";
import { toValues } from "./axisscale.js";
import { bandTickUpdate, withBandTicks } from "./bandticks.js";
import { followBarsOnly, openBarMenu, sameBars } from "./barmenu.js";
import { Builder, STASHABLE } from "./builder.js";
import { showCasts } from "./casts.js";
import { colorsChanged, isMissingLevel, keepPicked, levelColors, pickColor } from "./colorscale.js";
import { columnSettings, KEEPING_ROLES, loadWaiting, savedWaiting, setColumnSettings } from "./columnsettings.js";
import { openColumnMenu, TABLE_TAB } from "./columnmenu.js";
import { attachColumnList } from "./columns.js";
import { convertingText, showJoining, showProgress } from "./converting.js";
import { openDataMenu } from "./datamenu.js";
import { droppedText, holdsKind, reconcile, referencedColumns } from "./drawfile.js";
import { attachDrawFileKeys } from "./drawfilekeys.js";
import { ElementBar } from "./elements.js";
import { Favorites, FavoritesMenu } from "./favorites.js";
import {
  confirmDelete,
  createFlags,
  DeletedFlags,
  droppedFlagsText,
  FlagDialog,
  flagPlaces,
  refusedFlagText,
  withoutColumns,
} from "./flagdialog.js";
import { DuplicateFlagDialog } from "./duplicateflagdialog.js";
import { FilterFlagDialog, filterFlagBlocked } from "./filterflagdialog.js";
import { attachFlagExpressionKey, FILTER, FlagExpressionDialog, TRANSFORM } from "./flagexpressiondialog.js";
import { FilterPane, filterSettings, filtersKey, RestorePoint } from "./filters.js";
import { countAxisName, countRange } from "./countaxis.js";
import {
  barsOnly,
  drawable,
  drawnRoles,
  hasBarPair,
  hasBoxPair,
  hasHistPair,
  hasLinePair,
  hasNumericX,
  hasSmoothPair,
  histOnly,
} from "./graph.js";
import { openHistMenu } from "./histmenu.js";
import { blankPage, committedOf, editedPage, replaceFilters, tablePage, tabPage } from "./tabpage.js";
import { setRequestTab, tabHeaders } from "./tabrequest.js";
import { GraphTabs, TABLE_ID } from "./tabs.js";
import { TabStrip } from "./tabstrip.js";
import { attachHover } from "./hover.js";
import { JOIN_ONCE, JoinDialog, comparingText, joinedText } from "./joindialog.js";
import { ImageLayers, closeImages, loadImages } from "./layers.js";
import { MARGIN_BOTTOM, MARGIN_LEFT, neededBottom, neededMargin } from "./leftmargin.js";
import { LeftPane } from "./leftpane.js";
import { emptyLevels, Legend } from "./legend.js";
import { levelText } from "./names.js";
import { bottomLimits, bottomMarginOf, leftLimits, leftMarginOf, MarginHandles } from "./marginhandles.js";
import { MemoryMeter } from "./memory.js";
import { showSaveResult, StatusLine, Toasts, errorText } from "./notice.js";
import { PlotBar } from "./plotbar.js";
import { openPlotMenu } from "./plotmenu.js";
import { counted } from "./plural.js";
import { attachSideToggle } from "./sidepane.js";
import { SelectionFlagDialog, selectionFlagBlocked } from "./selectionflagdialog.js";
import { openSelectionMenu } from "./selectionmenu.js";
import { captureScene, PlotImageCopy, thumbnail } from "./plotimage.js";
import {
  RANGE_EXCLUDED,
  exclusionBlocked,
  exclusionToast,
  hasExclusion,
  resultRowsKey,
  rowsKey,
  sendExclusion,
} from "./rangeexclude.js";
import { PlotOptions } from "./plotoptions.js";
import { keptOf, newPlotState } from "./plotstate.js";
import {
  axisCoordinates,
  figureKey,
  marginOnly,
  rangeUpdate,
  sameAxes,
  sameRanges,
  sameSize,
  shownRanges,
  withRanges,
} from "./ranges.js";
import { drawsWithoutPlot, sigmaChanged } from "./refstats.js";
import { markerSizeText, rowsText } from "./resulttext.js";
import { Saves } from "./saves.js";
import { openScaleMenu } from "./scalemenu.js";
import { BoxSelection } from "./boxselection.js";
import {
  AGGREGATION_HEADING,
  LINE_AGGREGATIONS,
  LINE_HEADING,
  LINE_WIDTHS,
  levelHeading,
  openShapeMenu,
  SIZE_HEADING,
} from "./shapemenu.js";
import { openSmoothMenu, smoothingText, smoothRequest } from "./smoothmenu.js";
import { StickyLabels } from "./sticky.js";
import { TickTip } from "./ticktip.js";
import { NO_SELECTION, SelectionTable } from "./table.js";
import { TableSaveDialog } from "./tablesave.js";
import { forPlotly } from "./temporal.js";
import { attachUndoKeys, keyTaken, undoButtons } from "./undo.js";
import { waitingText } from "./waiting.js";
import { closeWrapMenu, openWrapMenu, setWrapAuto, setWrapNullRows } from "./wrapmenu.js";
import { attachZoneMenu } from "./zonemenu.js";

const toasts = new Toasts(document.getElementById("toasts"));
const statusLine = new StatusLine(document.getElementById("status"), toasts);
// The saves of the plot's data; the table says it waits while one is
// written, and the join dialog and the dialog of the table's save let their
// save start again once it ends.
const saves = new Saves(toasts, () => {
  table.exportChanged();
  joinDialog.update();
  tableSaveDialog.update();
});
// The desktop window saves the plot's data to the Downloads folder by itself
// and calls these with how far it got and how it ended
// (ddviz.desktop.downloads); a browser (`--port`) saves it as its own
// download and never calls them.
window.ddvizSaveProgress = (progress) => saves.transferProgress(progress);
window.ddvizSaved = (result) => {
  if (!saves.saved(result)) showSaveResult(toasts, result);
};
// The memory in use, fetched as soon as the page shows and then about every second.
new MemoryMeter(document.getElementById("memory-backend"), document.getElementById("memory-frontend")).fetch();
const hoverWarning = document.getElementById("hover-warning");
const logWarning = document.getElementById("log-warning");
const info = document.getElementById("info");
const gd = document.getElementById("plot");
const stage = document.getElementById("stage");
const timings = { hover: [] };

function setInfo(extra = {}) {
  const hover = timings.hover;
  const recent = hover.slice(-50);
  const median = recent.length ? [...recent].sort((a, b) => a - b)[Math.floor(recent.length / 2)] : null;
  info.textContent = JSON.stringify(
    {
      convert_s: timings.convert,
      task_s: timings.task,
      fetch_ms: timings.fetch,
      newPlot_ms: timings.plot,
      images_ms: timings.images,
      newPlot_and_images_ms: timings.plotAndImages,
      view_task_s: timings.viewTask,
      view_fetch_ms: timings.viewFetch,
      view_react_ms: timings.react,
      figure_kb: timings.size,
      hover_ms_median_last50: median && Number(median.toFixed(2)),
      ...extra,
    },
    null,
    1,
  );
}

const converting = document.getElementById("converting");
// Whether the join of a file of the drawing settings runs, under the overlay
// (`joinInitialDraw`): a progress of another stage leaves it shown.
let joiningInitialDraw = false;

// While a worker converts columns into the cache, or compares the columns a
// join may leave out, only its progress (`text`, then the column) shows; the
// cover takes every click, so the plot cannot be edited.
function showConverting(message, text) {
  converting.hidden = false;
  showProgress(converting, message, text);
}

// What each stage of a plot pool's task does, as the status shows it while
// the task runs. The task number stays internal (Issue #134).
const STAGES = {
  schema: "Reading columns…",
  levels: "Finding ranges and levels…",
  ranges: "Finding the axis ranges after the filter…",
  scale: "Finding the color range after the filter…",
  cuts: "Finding the intervals after the filter…",
  filtered_levels: "Finding the levels after the filter…",
  facets: "Finding the panels' levels…",
  boxes: "Computing box plots…",
  smooth: "Computing smoothing…",
  hist: "Computing histograms…",
  bar: "Computing bar charts…",
  ref_stats: "Computing statistics…",
  lines: "Computing lines between points…",
  bins: "Aggregating points…",
  rows: "Reading hover data…",
  selection: "Aggregating selected rows…",
  raster: "Rendering images…",
  write: "Writing results…",
};

const events = new EventSource("/api/events");
events.onmessage = (event) => {
  const message = JSON.parse(event.data);
  if (message.type !== "progress") return;
  if (message.export !== undefined) {
    saves.exportProgress(message);
    return;
  }
  if (message.stage === "convert") {
    showConverting(message, convertingText(message));
    return;
  }
  if (message.stage === "compare") {
    showConverting(message, comparingText(message));
    return;
  }
  // The progress of an aggregation no longer awaited (a superseded request's,
  // or one that comes late) must not put its stage over the status of the
  // result drawn; the columns' schema is read with no request to await.
  if (message.stage !== "schema" && !plotState.waiting && plotState.plotting === 0) return;
  // The join of a file of the drawing settings keeps its overlay up while
  // the joined table's columns are read (`joinInitialDraw`).
  if (!joiningInitialDraw) converting.hidden = true;
  statusLine.show(waitingText(message) ?? STAGES[message.stage] ?? "Working…");
};

// The state of the figure drawn (`plotstate.js`): only the graph tab shown has
// one, which a tab left drops (`leaveFigure`).
const plotState = newPlotState();
const legend = new Legend(
  document.getElementById("legend"),
  () => layers.draw(),
  (event) => openColorScaleMenu(event),
  (event, kind, i) => {
    if (kind === "shape") {
      const { column, levels, sizes, shapes, choices } = plotState.current.symbol;
      const level = levels[i];
      const heading = levelHeading(levelText(level, levels));
      openShapeMenu(event, heading, sizes[i], (size) => setLevelSize(column, level, size), {
        shape: { current: shapes[i], choices, onPick: (shape) => setLevelShape(column, level, shape) },
      });
    } else if (plotState.current.color.kind === "bins" && !isMissingLevel(plotState.current, i)) {
      // The intervals take their colors from the scale; the missing level
      // takes its own, as a categorical level.
      openColorScaleMenu(event);
    } else {
      const level = plotState.current.series[i];
      openShapeMenu(event, SIZE_HEADING, options.sharedSize(plotState.current), setShapeSize, {
        color: { current: levelColors(plotState.current)[i], onPick: (color) => setLevelColor(level, color) },
      });
    }
  },
);
const layers = new ImageLayers(
  gd,
  legend,
  () => options.histogram,
  () => options.smoothing.band,
  () => options.bar.labels,
);
// The DPI of the copied graph image (`plot.image_copy.dpi`); the copy waits for it.
let imageCopyDpi = null;
// The most intervals of a numeric color column (`plot.max_levels`); null
// until the settings come, and when they fail, which turns the number off.
let maxLevels = null;
// The menu of a numeric color column's scale (`openScaleMenu`).
function openColorScaleMenu(event) {
  openScaleMenu(event, options.colorBins, setColorBins, recolor, options.sharedSize(plotState.current), setShapeSize, maxLevels);
}
// The keys the Preferences applied (`ddvizApplySettings`): the settings of
// the page's start, asked before, do not take them back.
const appliedSettings = new Set();
// The settings the page draws with (`GET /api/settings`), or null when they
// failed: the opacity of the legend's inactive series
// (`plot.legend.inactive_opacity`), and the most graph tabs (`plot.max_tabs`),
// read once as the graph's screen opens.
const pageSettings = fetch("/api/settings").then(
  (response) => (response.ok ? response.json() : null),
  () => null,
);
pageSettings.then((settings) => {
  if (!settings) return;
  if (!appliedSettings.has("plot.legend.inactive_opacity")) legend.inactiveOpacity = settings.inactive_opacity;
  if (!appliedSettings.has("plot.image_copy.dpi")) imageCopyDpi = settings.image_copy_dpi;
  if (!appliedSettings.has("plot.max_levels")) maxLevels = settings.max_levels;
  layers.draw();
});
const sticky = new StickyLabels(document.getElementById("scroller"), gd, (meta, role, index) =>
  axes.angleOn(meta, role, index),
);
// The whole text of a cut tick label of a categorical axis under the pointer.
const tickTip = new TickTip(stage, gd, sticky, () => plotState.current);
const builderRoot = document.getElementById("builder");
// The settings of the axis columns, and the axes' menu and dialog (`axiscontrols.js`).
const axes = new AxisControls({
  gd,
  builderRoot,
  yZone: builderRoot.querySelector(':scope > .zone[data-role="y"]'),
  sticky,
  marginTargets: [builderRoot, ...["stage", "scroller", "canvas"].map((id) => document.getElementById(id))],
  current: () => plotState.current,
  hideHover: () => hideHover(),
  relayoutOwn,
  plotted: () => plotState.plottedEncoding !== null,
  replot: () => plot(plotState.plottedEncoding),
  replotScales: () => replotScales(),
  scalesRestored: () => allowElements(builder.drawn()),
  followMargin,
  openPlotMenu: (event) =>
    openPlotMenu(
      event,
      gd,
      { setDragMode: (mode) => plotBar.setDragMode(mode), resetAxes: () => resetAxes() },
      imageCopy,
    ),
  // Drawn at once, without a plot: committed at once (`recordImmediate`).
  changed: (edit) => recordImmediate("axes", edit),
});
axes.attach();
const empty = document.getElementById("empty");
// Over a plot whose whole result has no rows, which draws empty panels.
const noRows = document.getElementById("no-rows");
// The edges of the left and bottom margins, which drag to set their size by
// hand (`marginhandles.js`): a new size aggregates the figure again as a
// new size of the area does.
const marginHandles = new MarginHandles({
  stage,
  scroller: sticky.scroller,
  gd,
  covers: [empty, noRows],
  limits: (side) => {
    const { width, height } = stageSize();
    return side === "left"
      ? leftLimits(neededMargin(gd, plotState.current, sticky, angledOn, true), width)
      : bottomLimits(neededBottom(gd, plotState.current, sticky, angledOn, true), height);
  },
  changed: () => followMargin(false),
});
// Decoded images on the canvas; freed when replaced, unless the overview's.
let shownImages = null;
// Left margin the y tick labels of the drawn figure need (`leftmargin.js`),
// as measured when a plot, a view or the axis settings were last settled;
// a request asks for it, within the area's width (`stageSize`).
let leftMargin = MARGIN_LEFT;
// Bottom margin the x tick labels at an angle set need, as `leftMargin`.
let bottomMargin = MARGIN_BOTTOM;
// Conditions of the local filter (`ddviz.server.plan.parse_filters`) that every
// request carries; a result's meta has those it was aggregated with.
let filters = [];
// The settings of the plot requests that are not the graph's (`PlotOptions`).
const options = new PlotOptions();
// The state of the page of the tab shown (`tabpage.js`): its drawing
// settings committed, for undo and redo (`page.history`, `history.js`), and
// the settings shown of a step applied without the flag columns removed
// (`page.shownOverride`, `{step, settings}`, or null: `keepShown`). In a
// window it is the object of the tab shown (`graphTabs.active.page`), which
// showing another tab replaces (`enterPage`, `enterTablePage`); a browser
// has this one alone.
let page = blankPage();
// The drawing settings of the empty graph the page opens with, which a
// failed plot goes back to before the first step (`revertSettings`).
let emptySettings = null;
// The flag columns removed on this page (docs/spec/flags.md, "フラグ列"); the
// settings shown of a step applied without them are `page.shownOverride`.
const deletedFlags = new DeletedFlags();

// The buttons of undo and redo (`undo.js`), once made.
let undoControls = null;
// The favorites of the drawing settings and their button (`favorites.js`).
const favorites = new Favorites();
let favoritesMenu = null;
// The graph tabs of the window and their row in the title bar (`tabs.js`,
// `tabstrip.js`), once made; a browser has none. Whether a tab is being
// shown (`showTab`): the tabs take nothing meanwhile.
let graphTabs = null;
let tabStrip = null;
let showingTab = false;

// Marks the plot area busy while a plot is in flight or the page waits for
// a result of a view or a new size (`setPending`), at once and also while a
// new size or margin waits `RESIZE_SETTLE_MS` before it is aggregated. The
// E2E tests wait for its end: the status shows no such state as a whole.
function markBusy() {
  gd.classList.toggle("busy", plotState.waiting || plotState.plotting !== 0);
  showUndo();
}
// Bumped by every plot, view request and return to the overview, so that a
// late answer to an older request is dropped.
let generation = 0;
// Whether a mouse button is held on the plot; a result that comes during a
// drag waits for its end, so the figure does not change under the drag.
let dragging = false;
let dragEnded = null;
// A right button press does not reach plotly: it would count toward a double
// click (which resets the axes) and, in Box Select, drop the selection. The
// right click opens the plot's menu instead (`plotmenu.js`).
gd.addEventListener(
  "mousedown",
  (event) => {
    if (event.button === 2) event.stopPropagation();
  },
  { capture: true },
);
gd.addEventListener("mousedown", () => {
  dragging = true;
});

window.addEventListener("mouseup", () => {
  dragging = false;
  dragEnded?.();
  dragEnded = null;
});

// Resolves once no drag is going on.
function noDrag() {
  if (!dragging) return Promise.resolve();
  return new Promise((resolve) => {
    dragEnded = resolve;
  });
}

const hideHover = attachHover(
  gd,
  () => plotState.current,
  legend,
  (ms) => {
    timings.hover.push(ms);
    if (timings.hover.length % 20 === 0) setInfo();
  },
  () => options.histogram,
);

// plotly's mode bar does not show: the plot bar (`plotbar.js`) holds its buttons.
const PLOT_CONFIG = {
  displayModeBar: false,
  displaylogo: false,
  scrollZoom: false,
  // A click on an axis's end would open plotly's box to type that end, and
  // take the second press of a double click there: the axis dialog
  // (`axisdialog.js`) sets the range instead.
  showAxisRangeEntryBoxes: false,
  // A double click resets the axes as Reset axes does (`onDoubleClick`).
  doubleClick: false,
};
// Zoom, Pan, Box Select, Reset axes and the save of the plot's data, at the
// top of the right column; pan is the starting drag mode (`dragmode` in the
// figure). Reset axes is the page's (`resetAxes`), not plotly's own, which
// goes back to the ranges of the figure's first draw.
const plotBar = new PlotBar(document.getElementById("plot-bar"), gd, {
  resetAxes: () => resetAxes(),
  openData: (button) =>
    openDataMenu(
      button,
      () => (plotState.overview ? { task: plotState.overview.meta.task, filters, statistics: plotState.overview.meta.statistics } : null),
      saves,
      selectionFlagState,
    ),
});

// Sets the meta of the result whose images are drawn. Only a grid laid out
// to scroll scrolls: the larger figure drawn while a new size is aggregated
// would otherwise leave scroll bars over a grid that fits. The legend shows
// its levels (`Legend.set`: other series than the legend's start with every
// level active) with the marks of the levels without rows (`emptyLevels`),
// unless `legend` is false: the legend then stays as it is, for a result
// that only stands in until another comes.
function setCurrent(meta, { legend: withLegend = true } = {}) {
  plotState.current = meta;
  if (withLegend) legend.set(meta, emptyLevels(meta, overviewOf(meta)));
  elementBar.setPointsText(markerSizeText(meta));
  elementBar.setLineText(meta.line_width === null ? null : `${meta.line_width} px`);
  stage.classList.toggle("scrolls", meta.scroll);
  options.wrapAuto = meta.wrap_auto_cols;
  setWrapAuto(options.wrapAuto);
  sticky.set(meta);
  showHoverWarning(meta.hover);
  showLogWarning(meta.nonpositive);
  builder.layout();
}

// Returns the span along the axis (`[start, end]`, client coordinates) of
// the drawn axis of each X or Y column, the first panel's of each (the
// leftmost facet column's x axes, the top facet row's y axes), for the
// chips and drops of the role (`Builder.setAxes`). Null without a figure,
// when the drawn columns are not the role's in its order (a plot of the
// new ones is pending), or when the figure scrolls in that direction: the
// axes then move away from the zone.
function drawnAxes(role) {
  const meta = plotState.current;
  const full = gd._fullLayout;
  if (!meta || !full) return null;
  const drawn = meta[`${role}_columns`];
  const placed = builder.placed(role);
  if (drawn.length !== placed.length || drawn.some((column, i) => column !== placed[i])) return null;
  const scroller = document.getElementById("scroller");
  const scrolls =
    role === "x" ? scroller.scrollWidth > scroller.clientWidth : scroller.scrollHeight > scroller.clientHeight;
  if (meta.scroll && scrolls) return null;
  const origin = gd.getBoundingClientRect();
  const spans = [];
  for (const id of meta[`${role}_axes`]) {
    const axis = full[axisKey(id)];
    if (!axis?._length) return null;
    const start = (role === "x" ? origin.left : origin.top) + axis._offset;
    spans.push([start, start + axis._length]);
  }
  return spans;
}

// Tells, in the status bar, which log axis columns have rows left out for a
// value that is not positive (`ddviz.compute.aggregate.Aggregation.nonpositive`).
// It stays with the result drawn, beside the progress and the rows.
function showLogWarning(nonpositive) {
  logWarning.hidden = !nonpositive?.length;
  if (logWarning.hidden) return;
  const names = nonpositive.map(([axis, column]) => `${axis.toUpperCase()} ${column}`).join(", ");
  logWarning.textContent = `Log scale: rows with values of 0 or less in ${names} are not drawn`;
}

// Tells, in the status bar, which hover columns a result left out to keep its
// hover files within the limit of the settings, or that it has no hover.
function showHoverWarning({ files, dropped, kept, limit_gb: limit }) {
  hoverWarning.hidden = files && !dropped.length;
  const why = `The hover files exceed the limit (${Number(limit.toPrecision(3))} GB), so `;
  hoverWarning.textContent = files
    ? `${why}the hover shows only ${kept.join(", ")}`
    : `${why}this view has no hover`;
}

// Frees images that are neither drawn (`shownImages`) nor the overview's:
// the only place in this file that closes the figure's images. Call it after
// switching the owners, as it reads them at the call.
function releaseImages(bitmaps) {
  if (!bitmaps || bitmaps === shownImages || bitmaps === plotState.overview?.bitmaps) return;
  closeImages(bitmaps);
}

// Draws the images of a result on the canvas and frees the ones it replaces.
function showImages(meta, bitmaps) {
  const old = shownImages;
  shownImages = bitmaps;
  layers.set(meta, bitmaps);
  releaseImages(old);
}

// Returns the meta of the overview when it is of the filter of a result (its
// meta), whose marks of the levels without rows a view keeps
// (`emptyLevels`); null for a view of another filter.
function overviewOf(meta) {
  return plotState.overview !== null && filtersKey(plotState.overview.meta.filters) === filtersKey(meta.filters) ? plotState.overview.meta : null;
}

// Keeps `next` as the overview and frees the old overview's images unless drawn.
function setOverview(next) {
  const old = plotState.overview?.bitmaps;
  plotState.overview = next;
  showNoRows(next.meta);
  showSaveTitle();
  releaseImages(old);
}

// Titles the plot bar's save button by the selection and the overview
// (`PlotBar.showSave`).
function showSaveTitle() {
  plotBar.showSave(boxSelection.state !== null, plotState.overview?.meta.statistics ?? false);
}

// Tells, over the plot, that its whole result has no rows: the filter's
// conditions leave none, or the drawn columns have no values together. A
// zoomed view without rows does not count: the legend tells of that.
function showNoRows(meta) {
  noRows.hidden = meta.rows !== 0;
  noRows.textContent = meta.filters.length ? "No rows match the filter" : "No rows have values in the drawn columns";
}

// Fetches and decodes the images of a result, timing it; null on failure
// (a newer result may have replaced it on the server).
async function fetchImages(meta) {
  const started = performance.now();
  try {
    const bitmaps = await loadImages(meta);
    timings.images = Math.round(performance.now() - started);
    return bitmaps;
  } catch (error) {
    console.error(error);
    return null;
  }
}

// Returns the size of the plot area, which the figure is aggregated for, and
// the left and bottom margins it is asked for (`leftMargin` within its
// width, `bottomMargin` within its height, or the sizes set by hand at
// least those: `marginhandles.js`); a grid of many panels may be larger and
// scroll in it.
function stageSize() {
  const width = Math.floor(stage.clientWidth);
  const height = Math.floor(stage.clientHeight);
  const { byHand } = marginHandles;
  return {
    width,
    height,
    margin_left: leftMarginOf(byHand.left, leftMargin, width),
    margin_bottom: bottomMarginOf(byHand.bottom, bottomMargin, height),
  };
}

// Whether the labels of an axis column are at an angle set.
function angledOn(meta, role, index) {
  return axes.angleOn(meta, role, index) !== null;
}

// The margins whose size is set by hand, for `withBandTicks`.
function byHand() {
  const { left, bottom } = marginHandles.byHand;
  return { left: left !== null, bottom: bottom !== null };
}

// Measures the left margin the y tick labels of the figure drawn need, and
// the bottom margin its x tick labels at an angle set need
// (`leftmargin.js`), and keeps them as `leftMargin` and `bottomMargin`. A
// plot, a view or axis settings once settled take them as measured: they
// grow or shrink. Within an operation, the result drawn for the margins
// asked for may need more (its panels and their ticks changed): `grow`
// keeps only a larger margin, and a smaller one waits for the next
// operation. A margin whose size is set by hand measures the least it may
// be: the labels other than a categorical axis's. Returns whether either
// changed.
function measureMargin(grow) {
  const hand = byHand();
  const left = neededMargin(gd, plotState.current, sticky, angledOn, hand.left);
  const bottom = neededBottom(gd, plotState.current, sticky, angledOn, hand.bottom);
  if (left === null || bottom === null) return false;
  const nextLeft = grow ? Math.max(left, leftMargin) : left;
  const nextBottom = grow ? Math.max(bottom, bottomMargin) : bottom;
  if (nextLeft === leftMargin && nextBottom === bottomMargin) return false;
  leftMargin = nextLeft;
  bottomMargin = nextBottom;
  return true;
}

// Measures the left margin (`measureMargin`), and aggregates the shown
// figure again for a new one, as for a new size of the area (`onResize`).
// The same margin, or one that its width does not let grow, asks nothing.
// The labels of the categorical axes are made first: an angle set, or a
// size of a margin set by hand, cuts them (`bandticks.js`). A margin set by
// hand measures only its least, which may stay while the figure drawn has
// another margin (the overview kept, drawn again after the size was set
// during a zoom): the margins asked for, not those drawn, decide then.
async function followMargin(grow) {
  await followBandTicks();
  if (measureMargin(grow) || !sameSize(stageSize(), plotState.requestedSize)) onResize();
}

const CONVERT_RETRY_MS = 300;

// Posts `makeBody()` as JSON to `path` and returns the answer; while the
// server refuses it for an earlier request (409 "converting") or killed it
// (409 `{"cancelled": true}`), waits the delay above and posts a new
// `makeBody()` again, unless a newer request (`mine !== generation`) came.
// Throws what `fetch` throws.
//
// An edit dropped while an earlier request converts its columns is refused
// (it would kill the conversion); it waits for the conversion's end. The
// server orders requests by their arrival, and a task kills the one started
// before it: an earlier request of this page that came or started later
// kills the latest one's task, and its answer is dropped as superseded, so
// the latest is asked again; else it would fail, and nothing would end the
// wait.
async function postRetried(path, makeBody, mine) {
  for (;;) {
    const response = await fetch(path, {
      method: "POST",
      headers: tabHeaders({ "Content-Type": "application/json" }),
      body: JSON.stringify(makeBody()),
    });
    if (response.status !== 409 || mine !== generation) return response;
    const refused = await response.clone().json().catch(() => ({}));
    if (refused.detail !== "converting" && !refused.cancelled) return response;
    await new Promise((resolve) => setTimeout(resolve, CONVERT_RETRY_MS));
    if (mine !== generation) return response;
  }
}

// Posts a plot request and returns its answer and text, posting it again
// on a 409 as `postRetried` does: an earlier plot of this page that came or
// started later kills the latest one's task (Issue #321). Throws what
// `fetch` throws.
async function postPlot(body, mine) {
  const response = await postRetried("/api/plot", () => body, mine);
  return { response, text: await response.text() };
}

// Returns {figure, meta} of an answer's text, timing it (`timings.fetch`,
// `size`, `task`, `convert`). Throws when the text is not a figure.
function readPlot(text, started) {
  const { figure, meta } = JSON.parse(text);
  timings.fetch = Math.round(performance.now() - started);
  timings.size = Math.round(text.length / 1024);
  timings.task = Number(meta.task_seconds.toFixed(2));
  timings.convert = Number(meta.convert_seconds.toFixed(2));
  return { figure, meta };
}

// Plots the figure's events again after `Plotly.newPlot` (which drops them):
// the chips, the relayout, the selection.
function listenToFigure() {
  // The chips of X and Y follow the axes drawn now and on every later draw.
  for (const event of ["plotly_afterplot", "plotly_relayout"]) gd.on(event, () => builder.layout());
  builder.layout();
  // The plot bar shows the drag mode of every draw and relayout.
  for (const event of ["plotly_afterplot", "plotly_relayout"]) gd.on(event, () => plotBar.sync());
  plotBar.sync();
  gd.on("plotly_relayout", onRelayout);
  gd.on("plotly_doubleclick", onDoubleClick);
  gd.on("plotly_selected", (event) => {
    if (!ownReact) boxSelection.pick(event);
  });
  gd.on("plotly_deselect", () => {
    if (!ownReact) boxSelection.deselect();
  });
}

// Draws the plot's result as the committed one: the selection, the
// overview, the figure and its events, the legend and the images, then
// commits the graph (`Builder.commit`) and the filter (`RestorePoint`).
// Returns the view drawn again (`keep` or `carriedView`), or null.
// Throws what drawing throws; the caller rolls back.
async function drawPlot({ encoding, figure, meta, size, bitmaps, keep, carried, candidate, filterCandidate, settled, settings, mine }) {
  const drawStarted = performance.now();
  // The selection and the shapes of another symbol column go with the drawn plot.
  boxSelection.clear(false);
  plotState.movedWhilePlotting = false;
  setOverview({ figure: structuredClone(figure), meta, size, bitmaps });
  plotState.autoMeta = meta;
  // The axes set by hand that the new graph no longer has start over.
  axisRanges.keepOf(meta);
  showFreeze();
  plotState.requested = { x: [], y: [] };
  // The legend changes below, once the figure is drawn.
  setCurrent(meta, { legend: false });
  plotState.shownSize = size;
  setPending(false);
  empty.hidden = true;
  showImages(meta, null);
  // A plot drawn again after a failure has the view and the box drawn before.
  const view = keep && sameAxes(keep, meta) ? keep : carried;
  if (view?.box) boxSelection.restore(view.box);
  const shaped = (ranged) => withBandTicks(oriented(decorate(ranged, meta, axes.settingsOf, axes.angleOf), meta), meta, byHand());
  const layout = shaped(figure.layout);
  plotState.drawnKey = figureKey(figure.data, layout);
  Plotly.purge(gd);
  await Plotly.newPlot(gd, figure.data, forPlotly(boxSelection.withBox(layout, meta)), PLOT_CONFIG);
  // The view's ranges go on after the whole ones: plotly keeps the ranges
  // of its first draw for Reset axes and a double click.
  const zoomedUpdate = view?.zoomed && rangeUpdate(gd, shaped(withRanges(figure.layout, meta, view.ranges)));
  if (zoomedUpdate) await Plotly.relayout(gd, zoomedUpdate);
  timings.plot = Math.round(performance.now() - drawStarted);
  // The legend and the colors and shapes picked change once the figure is
  // drawn: a figure that fails keeps them for the graph drawn again.
  legend.set(meta);
  // The colors picked for the levels stay while the color column does, and
  // the shapes picked while the symbol column does: those of the chips, so
  // a stash (`Builder.toggleStash`) keeps them.
  keepPicked(candidate.encoding.color);
  options.pickedShapes(candidate.encoding.symbol);
  layers.attach();
  sticky.attach();
  marginHandles.attach();
  tickTip.attach();
  listenToFigure();
  showImages(meta, bitmaps);
  if (view?.box) layers.setSelection({ box: view.box });
  settled();
  // A newer request came while the figure was drawn: it decides, and this
  // graph is not committed, nor a step of undo and redo. The server's
  // results stay ahead of the committed graph (`serverAhead`), so a failure
  // of the newer request plots the committed graph again.
  if (mine !== generation) return null;
  // The figure drawn is this graph's: a later failure comes back to it.
  builder.commit(candidate);
  restorePoint.confirm(filterCandidate);
  plotState.serverAhead = false;
  plotState.drawing = 0;
  // The filter pane's state of the request as it is now: a stash changed
  // meanwhile without sending anything (`FilterPane.keepStashes`) is in it.
  record({ ...settings, filters: filterSettings(filterCandidate.state) }, mine);
  showRows(meta);
  timings.plotAndImages = Math.round(performance.now() - drawStarted);
  setInfo();
  // The labels of the new figure set its margin; a new one is aggregated
  // as a new size is (below), or with the view drawn again.
  measureMargin(false);
  return view ?? null;
}

// Aggregates the overview of a graph (`ddviz.server.encoding.Encoding`) and draws it.
// The graph and the state derived from it are a candidate (`Builder`) until
// its result is drawn with its images: only then are they committed, the
// selection dropped and the drawn figure, legend and ranges replaced. A
// failure keeps the drawn figure, its ranges, legend and selection, and
// rolls the zones back to the last committed graph (`plotFailed`). Returns
// the meta drawn, "refused" on a failure, or null when a newer request
// superseded it. `restoring` plots the committed graph again after a
// failure, leaving the error shown; `keep` (`keptView`) is the view and the
// selection it draws again.
async function plot(encoding, { restoring = false, keep = null } = {}) { // noqa: C901
  if (!restoring) statusLine.release();
  const size = stageSize();
  plotState.plottedEncoding = encoding;
  const candidate = builder.snapshot();
  const body = {
    encoding,
    ...size,
    filters,
    range_exclude: rangeExcludeOn,
    ...options.request(encoding),
    axis_scales: axes.scales.request(encoding),
    keep_unfiltered_axis_levels: axes.levels.request(encoding, builder.numeric),
    // The statistics the reference lines of its numeric axes need.
    ref_stats: axes.refStats(encoding, builder.numeric, builder.temporal),
    // Under the lock, the color scale shown (`shownScale`) stays while the color does.
    color_scale: axisRanges.carriedColorScale(shownScale(), encoding.color, options.colorBins),
    // So do the cuts of a numeric symbol, row or col column on its role.
    cuts: axisRanges.carriedCuts(shownScale(), encoding),
  };
  // The filter pane's state of these conditions, which the pane goes back to
  // once the result is drawn (`RestorePoint`).
  const filterCandidate = restorePoint.propose(filterPane.sent);
  // The drawing settings of this request, the step of undo and redo its
  // result makes (`record`).
  const settings = captureSettings(candidate, filterCandidate.state);
  const askedSize = plotState.requestedSize;
  plotState.requestedSize = size;
  statusLine.show("Aggregating…");
  const mine = ++generation;
  // The plot is in flight until it is drawn or has failed, its images
  // included: meanwhile no view, size or selection is asked for, which would
  // supersede it or kill its task.
  plotState.plotting = mine;
  plotState.plottingRestore = restoring;
  markBusy();
  const settled = () => {
    if (plotState.plotting === mine) plotState.plotting = 0;
    markBusy();
  };
  const reuse = plotState.keptToDraw && sameSize(plotState.keptToDraw.size, size) ? plotState.keptToDraw : null;
  plotState.keptToDraw = null;
  const failed = (message) => plotFailed(message, askedSize, restoring);
  // A graph tab shown again draws the result it kept, which the server
  // holds; else, or when the server no longer does, or the area changed
  // size since (the result is aggregated for its size), the plot is asked for.
  const answer =
    (reuse && (await keptPlot(reuse, mine))) ??
    (mine === generation ? await askPlot(body, mine, settled, failed) : { done: null });
  if ("done" in answer) return answer.done;
  const { figure, meta, bitmaps } = answer;
  const kept = keptView();
  // The ranges zoomed of the axes this edit kept, read just before the switch.
  const carried = keep ? null : carriedView(meta);
  try {
    plotState.drawing = mine;
    const view = await drawPlot({ encoding, figure, meta, size, bitmaps, keep, carried, candidate, filterCandidate, settled, settings, mine });
    // Superseded while drawn (`drawPlot`): the newer request decides.
    if (mine !== generation) return null;
    if (view?.zoomed) {
      requestView(view.ranges);
      return meta;
    }
  } catch (error) {
    console.error(error);
    settled();
    releaseImages(bitmaps);
    if (mine !== generation) return null;
    return plotFailed(`Could not draw the plot (${error.message})`, askedSize, restoring, kept);
  } finally {
    if (plotState.drawing === mine) plotState.drawing = 0;
  }
  // The area may have changed size, or the filter or the rows left out of
  // the automatic ranges, while the plot was aggregated, or the lock gone
  // off, which drops the color scale and the cuts kept.
  if (resultRowsKey(meta) !== pageRowsKey()) applyFilters();
  else if ((meta.color.kept || meta.cuts_kept) && !axisRanges.frozen) requestOverview();
  else if (!sameSize(stageSize(), size)) onResize();
  else boxSelection.follow();
  return meta;
}

// Asks for the plot of the request `body` (`postPlot`) and fetches its
// images: returns `{figure, meta, bitmaps}`, or `{done}` with what `plot`
// returns when a newer request superseded it or it failed (`failed` tells
// of the failure and returns what `plot` does; `settled` ends the plot in
// flight first).
async function askPlot(body, mine, settled, failed) {
  const started = performance.now();
  let response, text;
  try {
    ({ response, text } = await postPlot(body, mine));
  } catch (error) {
    console.error(error);
    settled();
    if (mine !== generation) return { done: null };
    // The answer was lost: the server may have taken the plot.
    plotState.serverAhead = true;
    return { done: failed(`The plot request failed (${error.message})`) };
  }
  // Superseded by a newer request. The server drops a plot that a newer plot
  // superseded while it ran (409), but not one it finished before. Its
  // conversion's overlay goes with it when nothing else is awaited (the
  // figure was removed, or another graph tab with none shown): no answer
  // would take it away.
  if (mine !== generation) {
    if (response.ok) supersededDone(text);
    if (plotState.plotting === 0 && !plotState.waiting && !joiningInitialDraw) converting.hidden = true;
    return { done: null };
  }
  if (!response.ok) {
    settled();
    // A cancel that no newer request of this page made is a failure too.
    return { done: failed(response.status === 409 ? "The plot was interrupted" : errorText(text)) };
  }
  converting.hidden = true;
  // The server's results are this plot's until it is drawn.
  plotState.serverAhead = true;
  let figure, meta;
  try {
    ({ figure, meta } = readPlot(text, started));
  } catch (error) {
    console.error(error);
    settled();
    return { done: failed(`Could not read the plot response (${error.message})`) };
  }
  // The images come before the drawn figure changes: a failure keeps it.
  return withImages(figure, meta, await fetchImages(meta), mine, settled, failed);
}

// Returns the result `{figure, meta, bitmaps}` of a plot whose images came,
// or `{done}` as `askPlot` does when a newer request came meanwhile or the
// images did not.
function withImages(figure, meta, bitmaps, mine, settled, failed) {
  if (mine !== generation) {
    // A newer request decides; the server holds this result (`serverAhead`).
    releaseImages(bitmaps);
    return { done: null };
  }
  if (!bitmaps) {
    settled();
    return { done: failed("Could not load the plot images") };
  }
  return { figure, meta, bitmaps };
}

// ---- the results a graph tab keeps (docs/spec/ui-state.md, "グラフのタブ") ----

// Returns the result `{figure, meta, bitmaps}` a tab kept (`keptOf`)
// with its images, read from the server again; `{done: null}` when a newer
// request came meanwhile; null when the server no longer holds it (it
// dropped it for the limit of the hover files, or its data changed): the
// plot is asked for then. Its timings are a plot's without a request.
async function keptPlot(kept, mine) {
  const started = performance.now();
  let bitmaps;
  try {
    bitmaps = await loadImages(kept.meta);
  } catch {
    return null;
  }
  timings.fetch = 0;
  timings.task = 0;
  timings.convert = 0;
  timings.images = Math.round(performance.now() - started);
  if (mine !== generation) {
    releaseImages(bitmaps);
    return { done: null };
  }
  // The server's results are this plot's until it is drawn.
  plotState.serverAhead = true;
  return { figure: structuredClone(kept.figure), meta: kept.meta, bitmaps };
}

// Returns the view and the selection drawn now, for a plot of the same
// graph to draw again (`plot`'s `keep`): the ranges of each x and y column
// (`shownRanges`), whether they are zoomed from the overview's, and the
// selection's box. Null without a figure.
function keptView() {
  if (!plotState.overview || !gd._fullLayout) return null;
  const ranges = shownRanges(gd, plotState.overview.meta);
  const { x_ranges: x, y_ranges: y } = plotState.overview.meta;
  const zoomed = !(sameRanges(ranges.x, x) && sameRanges(ranges.y, y));
  return { ranges, zoomed, box: boxSelection.state ? structuredClone(boxSelection.state.box) : null };
}

// Returns the view of a new result `meta` that keeps the drawn figure's
// ranges (`shownRanges`) of the axes kept: set by hand, or continuous under
// the lock (`AxisRanges.carried`). Null when no range is kept, or without a
// figure. The shown ranges are positions of the result drawn (`current`),
// not of the overview: a view of another filter has the bands of its own
// levels, which the overview of the old filter may not have.
function carriedView(meta) {
  if (!plotState.overview || !plotState.current || !gd._fullLayout) return null;
  return axisRanges.carried(plotState.current, shownRanges(gd, plotState.current), meta);
}

// A superseded plot that the server finished before the newer request came
// replaced the server's results, unless a newer plot's result replaced them
// since (a later task): the drawn graph is plotted again, now or on the
// failure of the plot in flight (`serverAhead`).
function supersededDone(text) {
  if (!plotState.overview) return;
  let task;
  try {
    task = JSON.parse(text).meta.task;
  } catch {
    return;
  }
  if (task <= plotState.overview.meta.task) return;
  if (plotState.plotting) plotState.serverAhead = true;
  else if (plotState.plottedEncoding) plot(plotState.plottedEncoding, { restoring: true, keep: keptView() });
}

// Tells of a failed plot in the status bar and a toast, and keeps the drawn
// state: the zones go back to the committed graph with what derives from it
// (`Builder.rollback`), and the drawn figure, its ranges, legend and
// selection stay, as the server's results do. When the server may hold a
// result that is not drawn (`serverAhead`), the committed graph is plotted
// again at the drawn view with the drawn selection (`kept`), or the figure
// removed when none was drawn. The error stays shown until the next edit
// (`StatusLine.hold`). Before the first step of undo and redo (the drawing
// settings of a file that failed to plot), the empty graph it went back to
// is that step (`recordFirst`). Returns "refused".
function plotFailed(message, askedSize, restoring, kept = keptView()) {
  if (plotState.applying?.generation === generation && plotState.applying.empty) return emptyAfterFailure(message);
  converting.hidden = true;
  statusLine.error(message);
  statusLine.hold();
  plotState.requestedSize = askedSize;
  if (builder.uncommitted() || plotState.serverAhead) builder.rollback();
  // A step of undo or redo that fails leaves the step shown: its settings
  // come back with the zones.
  if (plotState.applying?.generation === generation) revertSettings();
  plotState.applying = null;
  if (plotState.serverAhead && !restoring) {
    if (plotState.plottedEncoding) {
      plot(plotState.plottedEncoding, { restoring: true, keep: kept });
    } else {
      clearPlot();
      builder.commit();
      plotState.serverAhead = false;
    }
  } else {
    resumeShown();
  }
  recordFirst();
  return "refused";
}

// The plot of the settings without a flag column removed failed
// (`deleteFlag`): the empty graph is applied as a step after the one shown,
// which refers to the column, and the error stays told.
function emptyAfterFailure(message) {
  converting.hidden = true;
  plotState.applying = null;
  applySettings(structuredClone(emptySettings));
  statusLine.error(message);
  statusLine.hold();
  return "refused";
}

// Brings the drawn figure up to date after a failed plot, which superseded
// the requests of its views: a new size, a pending view, a zoom or a filter
// is aggregated again; else the selection, whose task the plot may have
// killed, is asked for again.
function resumeShown() {
  if (!plotState.overview) return;
  if (!sameSize(stageSize(), plotState.requestedSize)) {
    onResize();
  } else if (plotState.waiting || plotState.movedWhilePlotting || resultRowsKey(plotState.current) !== pageRowsKey()) {
    plotState.movedWhilePlotting = false;
    hideHover();
    const shown = shownRanges(gd, plotState.overview.meta);
    if (atWhole(shown)) showWhole();
    else requestView(shown);
  } else {
    boxSelection.follow();
  }
}

// Shows the status of a result drawn, and marks the status with its task:
// tests wait for a new result by the mark, as the text may stay the same.
// While the selected rows' layer is asked for, the status keeps that
// request's "Aggregating selected rows…" until its layer shows its rows: a view
// drawn asks for the layer (`setPending(false)`) before it shows its rows.
function showRows(meta, where = "") {
  statusLine.element.dataset.task = meta.task;
  if (boxSelection.asking) return;
  statusLine.show(rowsText(meta, where));
}

// The ranges this page is setting with `Plotly.relayout`, whose own
// `plotly_relayout` is not a view to aggregate.
let ownRelayout = null;

// Relayouts the figure with `update` as this page's own: `onRelayout` does
// not take its `plotly_relayout` for a view to aggregate.
async function relayoutOwn(update) {
  ownRelayout = update;
  try {
    await Plotly.relayout(gd, update);
  } finally {
    ownRelayout = null;
  }
}
// Whether this page is drawing a new figure with `Plotly.react`, which drops
// plotly's box of the selection: its events do not drop the selection.
let ownReact = false;

// Returns `layout` of the result `meta` with its axes in the direction of
// their columns (`AxisControls.orientedLayout`), and the counts' axes of a
// figure of X alone over the range of the bars' height drawn (hist.js): the
// server's are of the counts.
function oriented(layout, meta) {
  if (!meta.hist_only) return axes.orientedLayout(layout, meta);
  const range = countRange(meta, options.histogram);
  const counted = { ...layout };
  for (const panel of meta.panels) {
    const key = axisKey(panel.yaxis);
    counted[key] = { ...counted[key], range };
  }
  return axes.orientedLayout(counted, meta);
}

// Draws `data` with `layout`, and the images of `meta` over it, with the
// ticks and reference lines of the axis settings.
async function draw(data, plain, meta, bitmaps) {
  const started = performance.now();
  const layout = withBandTicks(oriented(decorate(plain, meta, axes.settingsOf, axes.angleOf), meta), meta, byHand());
  const key = figureKey(data, layout);
  if (key === plotState.drawnKey) {
    const update = rangeUpdate(gd, layout);
    if (update) await relayoutOwn(update);
  } else {
    ownReact = true;
    try {
      await Plotly.react(gd, data, forPlotly(boxSelection.withBox(layout, meta)));
    } finally {
      ownReact = false;
    }
    plotState.drawnKey = key;
  }
  showImages(meta, bitmaps);
  timings.react = Math.round(performance.now() - started);
}

// Marks the drawn images as a stand-in while a view is aggregated: they fade
// and a notice shows, so that they are not taken for the result. They mark it
// only when no result came within `PENDING_DELAY_MS`: a mark that flashes on
// a fast result makes it look slow. Once a result is drawn, the selection
// follows it, however soon it came.
const PENDING_DELAY_MS = 200;
const pending = document.getElementById("pending");
let pendingTimer = 0;
function setPending(on) {
  plotState.waiting = on;
  markBusy();
  clearTimeout(pendingTimer);
  if (on) {
    // A request that supersedes one already marked keeps the mark.
    if (pending.hidden) pendingTimer = setTimeout(markPending, PENDING_DELAY_MS);
    return;
  }
  gd.classList.remove("pending");
  pending.hidden = true;
  boxSelection.follow();
}
function markPending() {
  gd.classList.add("pending");
  pending.hidden = false;
}

// The selection of rows with a box, its layer and the table of its rows.
const table = new SelectionTable(document.getElementById("table"), document.getElementById("table-open"), stage);
table.exporting = () => saves.running;
// The ⋮ menu of the table's bar: what the selected rows can do. In the
// table of every row there is no selection, so every item is off with that
// one reason.
table.onMenu = (button) => {
  const all = () => table.kind === "all";
  openSelectionMenu(
    button,
    { blocked: () => (all() ? NO_SELECTION : selectionFlagReason()), open: openSelectionFlag },
    { blocked: (include) => (all() ? NO_SELECTION : exclusionReason(include)), paint: paintExclusion },
  );
};
const boxSelection = new BoxSelection({
  gd,
  layers,
  table,
  statusLine,
  current: () => plotState.current,
  busy: () => ({ plotting: plotState.plotting !== 0, waiting: plotState.waiting }),
  showRows,
  changed: () => {
    showSaveTitle();
    showTableButton();
  },
});

// "Copy graph image" of the plot's menu (plotimage.js). The figure must be
// settled: no plot, view or size pending (`markBusy`), the drawn result's
// images on the canvas, and no selected rows' layer being asked for.
const imageCopy = new PlotImageCopy({
  capture: () => ({ gd, meta: plotState.current, layers, legend }),
  ready: () =>
    plotState.current !== null &&
    layers.meta === plotState.current &&
    layers.bitmaps !== null &&
    !plotState.waiting &&
    plotState.plotting === 0 &&
    !boxSelection.asking,
  dpi: () => imageCopyDpi,
  toasts,
});

// Goes back to the overview's images and ranges; no worker runs, unless the
// overview was aggregated for another size of the plot area or another
// filter. The overview of another filter stands in over `ranges`, the
// automatic ranges of the page's filter (`showWhole`): its images keep
// their place on the axes, cut at the new ranges' ends.
async function showOverview(ranges = null) {
  const mine = ++generation;
  plotState.requested = { x: [], y: [] };
  const { meta, size, bitmaps } = plotState.overview;
  const figure = structuredClone(plotState.overview.figure);
  // The overview has its own margin, which its labels are measured at below.
  const area = stageSize();
  const otherFilter = resultRowsKey(meta) !== pageRowsKey();
  // The overview of an old filter stands in with the legend of the result
  // shown, until the overview of the filter comes.
  setCurrent(meta, { legend: !otherFilter });
  if (size.width !== area.width || size.height !== area.height || otherFilter) {
    // The overview of the old size or filter stands in, stretched to the drawn figure.
    setPending(true);
    const { width, height } = gd._fullLayout;
    const layout = otherFilter && ranges ? withRanges(figure.layout, meta, ranges) : figure.layout;
    await draw(figure.data, { ...layout, width, height }, meta, bitmaps);
    measureMargin(false);
    requestOverview();
    return;
  }
  setPending(false);
  plotState.requestedSize = size;
  plotState.shownSize = size;
  await draw(figure.data, figure.layout, meta, bitmaps);
  showRows(meta);
  setInfo();
  // The overview's labels set the margin again: back from a zoom, it may shrink.
  if (mine === generation) followMargin(false);
}

// Whether a result is the one drawn, at the figure size drawn: a new size of
// the area that keeps the layout gets the drawn result back, with no redraw.
function isDrawn(meta, layout) {
  const full = gd._fullLayout;
  return (
    meta.task === plotState.current.task &&
    full.width === layout.width &&
    full.height === layout.height &&
    full.margin.l === layout.margin.l
  );
}

// Aggregates the drawn plot again, at the stage's size with the page's
// filters, and draws the result: the overview (`whole`) or the view of
// `ranges` (`{x, y}`, as the axes show them; null for an axis column that
// takes the automatic range of the filter, which the result brings).
// `path` is the endpoint, `body` what it takes besides the size and the
// filters, `status` the text shown meanwhile, `onFailed` what to put back
// when the request fails.
async function requestAgain({ path, body, ranges, whole, status, onFailed = null }) { // noqa: C901
  const mine = ++generation;
  const size = stageSize();
  plotState.requestedSize = size;
  // An automatic range is no range asked for yet: any zoom differs from it.
  const asked = (list) => list.map((range) => range ?? [NaN, NaN]);
  plotState.requested = { x: asked(ranges.x), y: asked(ranges.y) };
  statusLine.show(status);
  setPending(true);
  const filterCandidate = restorePoint.propose(filterPane.sent);
  const started = performance.now();
  // Under the lock, the color scale and the cuts shown stay
  // (`AxisRanges.colorScale`, `AxisRanges.cuts`); each post takes the
  // filters and the scale of its time.
  const makeBody = () => ({
    ...body,
    ...size,
    filters,
    range_exclude: rangeExcludeOn,
    color_scale: axisRanges.colorScale(shownScale()),
    cuts: axisRanges.cuts(shownScale()),
  });
  let response;
  try {
    response = await postRetried(path, makeBody, mine);
  } catch (error) {
    console.error(error);
    if (mine === generation) {
      setPending(false);
      statusLine.error(`The aggregation request failed (${error.message})`);
      onFailed?.();
    }
    return;
  }
  if (mine !== generation) return; // superseded
  if (!response.ok) {
    const text = await response.text();
    // A newer request may have come while the answer was read.
    if (mine === generation) {
      viewFailed(text);
      onFailed?.();
    }
    return;
  }
  let figure, meta, drawn;
  try {
    ({ figure, meta } = await response.json());
  } catch (error) {
    return againFailed(mine, `Could not read the aggregation response (${error.message})`, onFailed, error);
  }
  const drawFailed = (error) => againFailed(mine, `Could not draw the plot (${error.message})`, onFailed, error);
  try {
    drawn = isDrawn(meta, figure.layout);
  } catch (error) {
    return drawFailed(error);
  }
  const images = drawn ? Promise.resolve(shownImages) : fetchImages(meta);
  await noDrag();
  // A pan or zoom during the request or the drag supersedes it. Its relayout
  // comes after the mouseup, so let it run first.
  await new Promise((resolve) => setTimeout(resolve));
  const bitmaps = await images;
  if (mine !== generation || !bitmaps) {
    releaseImages(bitmaps);
    // `fetchImages` told the console of the images it could not get.
    if (!bitmaps) againFailed(mine, "Could not load the plot images", onFailed);
    return;
  }
  timings.viewFetch = Math.round(performance.now() - started);
  try {
    await showAgain({ figure, meta, size, bitmaps, ranges, whole, drawn, mine, filterCandidate });
  } catch (error) {
    // The images not drawn yet are freed; the state switched before the
    // failure stays (docs/spec/).
    releaseImages(bitmaps);
    drawFailed(error);
  }
}

// Tells of a view or overview whose answer came (200) but could not be
// drawn, when it is the latest request: the wait ends and the footer tells
// `message`, as a failed request (`viewFailed`) does. Nothing is asked again:
// the next zoom, resize or filter edit asks. An older one tells nothing; the
// wait is the newer one's.
function againFailed(mine, message, onFailed, error = null) {
  if (mine !== generation) return;
  if (error) console.error(error);
  setPending(false);
  statusLine.error(message);
  onFailed?.();
}

// Draws the result of `requestAgain` (the latest request, its images got).
async function showAgain({ figure, meta, size, bitmaps, ranges, whole, drawn, mine, filterCandidate }) {
  timings.viewTask = Number(meta.task_seconds.toFixed(2));
  if (whole) setOverview({ figure: structuredClone(figure), meta, size, bitmaps });
  plotState.autoMeta = meta;
  // The images and the panels' placement change; the axes of a view stay
  // where the user put them, but for those that take the automatic range
  // of the filter, and those whose coordinates changed (a categorical axis
  // with other levels), which the server drew over their automatic range
  // (`rangeLevels`). The figure on screen is still of the result drawn: a
  // result with more panels names axes that it lacks.
  const shown = shownRanges(gd, plotState.current);
  const own = (role, i) =>
    ranges[role][i] === null || axisCoordinates(plotState.current, role, i) !== axisCoordinates(meta, role, i);
  const kept = (role) => shown[role].map((range, i) => (own(role, i) ? meta[`${role}_ranges`][i] : range));
  const view = { x: kept("x"), y: kept("y") };
  if (!whole) plotState.requested = view;
  setCurrent(meta);
  plotState.shownSize = size;
  hideHover();
  const layout = whole ? figure.layout : withRanges(figure.layout, meta, view);
  if (!drawn) await draw(figure.data, layout, meta, bitmaps);
  restorePoint.confirm(filterCandidate);
  // A filter drawn is committed: a step of undo and redo, unless the
  // settings are those of the step shown (a zoom, a pan, a new size).
  if (mine === generation) record({ ...shownSettings(), filters: filterSettings(filterCandidate.state) });
  if (mine === generation) setPending(false);
  showRows(meta, whole ? "" : "In view: ");
  setInfo();
  if (mine === generation) followMargin(true);
}

// Aggregates the overview again for the current size of the plot area and
// the page's filter, over the filter's automatic ranges. The drawn images
// stand in, stretched and faded, until the result comes.
async function requestOverview({ onFailed = null } = {}) {
  return requestAgain({
    path: "/api/overview",
    body: {},
    ranges: { x: [], y: [] },
    whole: true,
    status: "Aggregating for the new size…",
    onFailed,
  });
}

// Returns the levels of the result shown (`current`) of each categorical axis
// column with a range in `ranges`: the bands its range is a position among.
// The server draws such an axis over its automatic range when the levels it
// draws are others (`View.range_levels`). The one band of a figure without
// x is no column.
function rangeLevels(ranges) {
  const levels = {};
  for (const role of ["x", "y"]) {
    ranges[role].forEach((range, i) => {
      if (range === null || (role === "x" && plotState.current.one_band)) return;
      const column = plotState.current[`${role}_columns`][i];
      const own = plotState.current.axis_levels?.[column];
      if (own) levels[column] = own;
    });
  }
  return levels;
}

// Aggregates the shown ranges again. Until the result comes, plotly keeps
// drawing the current images stretched to the new axes, faded, and the area
// they do not cover stays blank. A null range is the automatic range of the
// filter, which the server finds or knows. The range of a categorical axis
// goes with its levels (`rangeLevels`).
async function requestView({ x: xRanges, y: yRanges }, { onFailed = null } = {}) {
  // The server takes values, ascending: the powers of 10 of the exponents of
  // a log axis (`axisscale.js`).
  const logs = plotState.overview.meta;
  const values = {
    x: xRanges.map((range, i) => range && toValues(logs.x_log[i], range)),
    y: yRanges.map((range, i) => range && toValues(logs.y_log[i], range)),
  };
  return requestAgain({
    path: "/api/view",
    body: { x_ranges: values.x, y_ranges: values.y, range_levels: rangeLevels({ x: xRanges, y: yRanges }) },
    ranges: { x: xRanges, y: yRanges },
    whole: false,
    status: "Aggregating the view…",
    onFailed,
  });
}


// Tells of a failed view or overview (the latest request), whose answer is
// `text`. One that the levels of its filter refused
// (`ddviz.shared.scatter.FilteredLevelsError`) leaves the figure, the
// legend and the selection drawn, and puts the filter pane back to the
// conditions of the result drawn last (`RestorePoint`), without asking for
// anything; but when the axes were moved meanwhile, or the result shown is
// not of those conditions, the shown ranges are aggregated with them. The error stays shown until
// the next edit (`StatusLine.hold`).
function viewFailed(text) {
  setPending(false);
  statusLine.error(errorText(text));
  let refused = false;
  try {
    refused = JSON.parse(text).error === "filtered_levels";
  } catch {
    // Not the server's JSON: no filter to go back from.
  }
  if (!refused || !plotState.current) return;
  statusLine.hold();
  filterPane.restore(restorePoint.point());
  filters = filterPane.conditions();
  tableFollowsFilters();
  const whole = plotState.current === plotState.overview.meta;
  plotState.requested = whole ? { x: [], y: [] } : { x: plotState.current.x_ranges, y: plotState.current.y_ranges };
  // The result shown may be an old overview standing in (`showOverview`):
  // it has other conditions, so the shown ranges are aggregated again.
  const shown = shownRanges(gd, plotState.current);
  const sameFilter = resultRowsKey(plotState.current) === pageRowsKey();
  if (sameFilter && sameRanges(shown.x, plotState.current.x_ranges) && sameRanges(shown.y, plotState.current.y_ranges)) return;
  hideHover();
  if (atWhole(shown)) showWhole();
  else requestView(shown);
}

// The panels of one x or y column share its axis (`matches`), so the view is
// the range of each column.
// A relayout during a figure change of this page is not ignored: a pan
// dropped then would be lost, leaving the axes over images of another range.
function onRelayout(event) {
  hideHover();
  if (!plotState.overview) return;
  const keys = Object.keys(event);
  if (ownRelayout && keys.every((key) => key in ownRelayout)) return;
  const autorange = keys.some((key) => key.endsWith("autorange"));
  if (!autorange && !keys.some((key) => /^[xy]axis\d*\.range/.test(key))) return;
  // The labels of the new range come at once, before its result.
  setTimeout(followBandTicks);
  if (autorange) {
    resetAxes();
    return;
  }
  // A zoom, a pan or the axis dialog sets the axes it moved by hand: they
  // keep their ranges through a new filter (`AxisRanges`).
  for (const { role, index } of movedAxes(plotState.current, event)) axisRanges.setByHand(plotState.current, role, index);
  // A view asked for now would kill the plot in flight: a failed plot asks for it.
  if (plotState.plotting) {
    plotState.movedWhilePlotting = true;
    return;
  }
  statusLine.release();
  const shown = shownRanges(gd, plotState.overview.meta);
  if (
    resultRowsKey(plotState.overview.meta) === pageRowsKey() &&
    sameRanges(shown.x, plotState.overview.meta.x_ranges) &&
    sameRanges(shown.y, plotState.overview.meta.y_ranges)
  ) {
    showOverview();
    return;
  }
  // The labels of the new range, drawn now, set the margin the view asks for.
  measureMargin(false);
  if (sameRanges(shown.x, plotState.requested.x) && sameRanges(shown.y, plotState.requested.y) && sameSize(stageSize(), plotState.requestedSize)) {
    return;
  }
  requestView(shown);
}

// The lock of the continuous axes' ranges and the axes set by hand
// (`axisranges.js`); the meta whose automatic ranges they go back to is
// `plotState.autoMeta`.
const axisRanges = new AxisRanges();
const freezeButton = document.getElementById("axis-freeze");

// Returns the automatic ranges of the page's filter and rows left out of
// them (`pageRowsKey`), or null while no result of them has come.
function knownAuto() {
  if (!plotState.autoMeta || resultRowsKey(plotState.autoMeta) !== pageRowsKey()) return null;
  return autoRanges(plotState.autoMeta);
}

// Returns the meta of the result whose color scale and cuts (`meta.cuts`)
// the page shows: that of the legend. An old overview standing in for another filter (`showOverview`)
// is drawn with its own, but the legend, and so the scale the lock keeps,
// stay those of the result shown before it.
function shownScale() {
  return legend.meta;
}

// Shows the lock as it is: pressed while on, and of use with a continuous
// axis or a numeric color drawn (`lockable`).
function showFreeze() {
  const on = axisRanges.frozen;
  freezeButton.setAttribute("aria-pressed", String(on));
  freezeButton.title = on ? "Unfreeze the axis and color ranges (fit them automatically)" : "Freeze the axis and color ranges";
  freezeButton.disabled = !plotState.overview || !lockable(plotState.overview.meta);
}

// Turns the lock on, which keeps the ranges shown now, or off, which takes
// every continuous axis back to the automatic ranges of the filter at once
// (those set by hand too); a categorical axis set by hand keeps its range.
// On while a result is waited for (a new filter's, whose axes not kept
// would take its automatic ranges), the shown ranges are asked for again,
// so that the answer of the older request does not move them. Off
// aggregates the overview of the filter unless it is drawn, or the view of
// the categorical ranges kept; a figure drawn with a color scale or cuts
// kept (`meta.color.kept`, `meta.cuts_kept`), not those of its filter, is
// aggregated again too. A
// failure puts the lock and the axes set by hand back, with the figure as
// it was.
function setFrozen(on) {
  if (axisRanges.frozen === on) return;
  const before = axisRanges.snapshot();
  axisRanges.setFrozen(on, plotState.current);
  showFreeze();
  if (!plotState.overview || !plotState.current || !gd._fullLayout) return;
  const ranges = axisRanges.filterRanges(plotState.current, shownRanges(gd, plotState.current));
  if (on) {
    if (plotState.waiting && !plotState.plotting) {
      hideHover();
      requestView(ranges);
    }
    return;
  }
  hideHover();
  statusLine.release();
  const auto = knownAuto();
  if (plotState.plotting) {
    plotState.movedWhilePlotting = true;
    // The axes kept (a categorical one set by hand) stay where they are.
    const pick = (role) => ranges[role].map((range, i) => range ?? auto[role][i]);
    if (auto) moveAxes({ x: pick("x"), y: pick("y") });
    return;
  }
  const onFailed = () => {
    axisRanges.restore(before);
    showFreeze();
  };
  if ([...ranges.x, ...ranges.y].some((range) => range !== null)) {
    requestView(ranges, { onFailed });
    return;
  }
  const kept = [plotState.overview.meta, plotState.current, shownScale()].some((meta) => meta?.color.kept || meta?.cuts_kept);
  if (resultRowsKey(plotState.overview.meta) === pageRowsKey() && !kept) {
    showOverview();
    return;
  }
  requestOverview({ onFailed });
}
freezeButton.addEventListener("click", () => setFrozen(!axisRanges.frozen));

// Moves the drawn figure's axes to `ranges` (`{x, y}`, ascending) as this
// page's own relayout, which aggregates nothing.
async function moveAxes(ranges) {
  const layout = withBandTicks(oriented(withRanges(gd.layout, plotState.current, ranges), plotState.current), plotState.current, byHand());
  const update = rangeUpdate(gd, layout);
  if (update) await relayoutOwn(update);
}

// Shows the whole figure of the page's filter: the overview when it is of
// that filter; else the old overview stands in over the automatic ranges of
// the filter while the overview of the filter is aggregated, or, when they
// are not known yet (a result of the filter in flight or cancelled), the
// figure drawn stays, faded, until the overview comes. The axes never go
// through the ranges of an old filter.
function showWhole() {
  if (resultRowsKey(plotState.overview.meta) === pageRowsKey()) return showOverview();
  const auto = knownAuto();
  if (auto) return showOverview(auto);
  return requestOverview();
}

// Whether ranges shown (`shownRanges`) are the whole figure of the page's
// filter: its automatic ranges, or the overview's while they are not known.
// An old overview standing in shows the former.
function atWhole(shown) {
  const whole = knownAuto() ?? { x: plotState.overview.meta.x_ranges, y: plotState.overview.meta.y_ranges };
  return sameRanges(shown.x, whole.x) && sameRanges(shown.y, whole.y);
}

// Reset axes, and the double click on the plot (`onDoubleClick`): the axes
// go back to the automatic ranges of the filter (`showWhole`), and are no
// longer set by hand, and the selection of rows with a box is dropped;
// `only` lists the axis columns ({role, index}) of a double click on an
// axis, which alone go back, keeping the selection. The lock stays as it
// is: on, it keeps the ranges gone back to.
function resetAxes(only = null) { // noqa: C901
  hideHover();
  if (!plotState.overview || !plotState.current || !gd._fullLayout) return;
  statusLine.release();
  const auto = knownAuto();
  let ranges = auto;
  if (only?.length) {
    for (const { role, index } of only) axisRanges.reset(plotState.current, role, index);
    const shown = shownRanges(gd, plotState.current);
    ranges = { x: [...shown.x], y: [...shown.y] };
    for (const { role, index } of only) ranges[role][index] = auto ? auto[role][index] : null;
    if (!auto || !(sameRanges(ranges.x, auto.x) && sameRanges(ranges.y, auto.y))) {
      if (auto) moveAxes(ranges);
      if (plotState.plotting) plotState.movedWhilePlotting = true;
      else requestView(ranges);
      return;
    }
  } else {
    axisRanges.reset();
    boxSelection.clear();
  }
  // A view asked for now would kill the plot in flight: a failed plot asks for it.
  if (plotState.plotting) {
    plotState.movedWhilePlotting = true;
    if (ranges) moveAxes(ranges);
    return;
  }
  showWhole();
}

// The drag element of plotly's last press on the figure: a double click on
// an axis resets that axis, one on a corner the axes of its panel, and one
// on the plot area every axis.
let pressedDrag = null;
gd.addEventListener(
  "mousedown",
  (event) => {
    pressedDrag = event.target.closest?.(".drag") ?? null;
  },
  { capture: true },
);
// plotly takes the first press on its box of the selection to edit the box
// and draws it again, so a double click there makes no `plotly_doubleclick`:
// the second click (`detail` 2, which Chromium counts by time and place, not
// by the element pressed) resets the axes as a double click elsewhere does.
gd.addEventListener("click", (event) => {
  if (event.detail === 2 && event.target.closest?.(".selectionlayer")) resetAxes();
});
function onDoubleClick() {
  const kind = /\b(\w+)drag\b/.exec(pressedDrag?.getAttribute("class") ?? "")?.[1];
  const ids = /^(x\d*)(y\d*)$/.exec(pressedDrag?.parentNode?.getAttribute?.("class") ?? "");
  if (!plotState.current || !kind || kind === "nsew" || !ids) {
    resetAxes();
    return;
  }
  const columns = axisColumns(plotState.current);
  const picked = [];
  if (/[ew]/.test(kind)) picked.push(columns.get(axisKey(ids[1])));
  if (/[ns]/.test(kind)) picked.push(columns.get(axisKey(ids[2])));
  resetAxes(picked.filter(Boolean));
}

// Gives the categorical axes drawn the ticks of their shown ranges (`bandticks.js`).
async function followBandTicks() {
  if (!plotState.current || !gd._fullLayout || ownRelayout) return;
  const update = bandTickUpdate(gd, plotState.current, byHand());
  if (!update) return;
  await relayoutOwn(update);
}

// A new size of the plot area (the window, or a pane beside it) aggregates
// the shown range again, once the size has stopped changing. Meanwhile the
// drawn images stand in, faded; a grid that fits the area is stretched to it
// when the size settles, and a scrolled grid keeps its size. A new margin
// alone (the tick labels changed, at the same width and height) is aggregated
// at once: it is one change, not a drag whose end must be waited for, and a
// figure already of the area's size is not relaid out to that same size.
const RESIZE_SETTLE_MS = 300;
let resizeTimer = null;
// The least width and height plotly draws a figure at (the minimum of
// `layout.width` and `layout.height`). A narrower or lower area (a narrow
// window leaves the plot area 0 wide) is neither relaid out nor aggregated:
// the figure drawn stays, and once the area can be drawn again, it is
// relaid out to the area (if of another size) and aggregated even if the
// area is the size asked for last. A width of 0 would make
// `Plotly.relayout` go back to the size of autosize, which a figure drawn at
// a set size lacks: a TypeError (Issue #302).
const MIN_PLOT_PX = 10;
let tooSmall = false;

function onResize() {
  clearTimeout(resizeTimer);
  // A plot in flight checks the size when its result comes.
  if (!plotState.overview || plotState.plotting === generation) return;
  if (!tooSmall && sameSize(stageSize(), plotState.requestedSize)) {
    // Back to the size asked for last: nothing new to aggregate.
    if (sameSize(plotState.requestedSize, plotState.shownSize)) setPending(false);
    return;
  }
  hideHover();
  setPending(true);
  if (!tooSmall && marginOnly(stageSize(), plotState.requestedSize)) {
    onResizeSettled();
    return;
  }
  resizeTimer = setTimeout(onResizeSettled, RESIZE_SETTLE_MS);
}

async function onResizeSettled() {
  if (plotState.plotting === generation) return;
  const { width, height } = stageSize();
  tooSmall = width < MIN_PLOT_PX || height < MIN_PLOT_PX;
  if (tooSmall) return;
  // A figure that fits, of another size than the area, is stretched to it;
  // one of the area's size already (a new margin alone) keeps its panels,
  // and so the margin measured.
  if (!plotState.current.scroll && (gd._fullLayout.width !== width || gd._fullLayout.height !== height)) {
    // The figure no longer matches a result of its size.
    plotState.drawnKey = null;
    await Plotly.relayout(gd, { width, height });
    // Its panels, and so its labels, changed with the size.
    measureMargin(false);
  }
  if (plotState.requested.x.length) {
    requestView(shownRanges(gd, plotState.current));
  } else {
    requestOverview();
  }
}

new ResizeObserver(onResize).observe(stage);

// A new filter aggregates the figure again. The axes kept (set by hand, or
// continuous under the lock: `AxisRanges.holds`) keep their shown ranges;
// the others take the automatic ranges of the filter, which the server finds
// (`ddviz.compute.aggregate.Aggregation.x_auto`). With no axis kept, that is
// the overview of the filter; else a view, and the overview keeps its old
// filter until it is shown again. The levels stay those of every row
// (`ddviz.compute.aggregate.aggregate`). Another n of the lines of the
// standard deviations than the result's plots the graph again instead
// (`sigmaChanged`): a view and the overview widen the ranges with the n of
// the result's spec. The axes kept stay (`AxisRanges.carried`).
function applyFilters() {
  clearTimeout(resizeTimer);
  // A plot in flight checks the filter when its result comes.
  if (!plotState.overview || plotState.plotting === generation) return;
  hideHover();
  if (plotState.plottedEncoding && plotState.current && sigmaChanged(plotState.current, axes.settingsOf)) {
    plot(plotState.plottedEncoding);
    return;
  }
  const ranges = axisRanges.filterRanges(plotState.current, shownRanges(gd, plotState.current));
  if ([...ranges.x, ...ranges.y].every((range) => range === null)) requestOverview();
  else requestView(ranges);
}

const leftPane = new LeftPane(document.getElementById("left"));
const activityBar = new ActivityBar(document.getElementById("activity"), leftPane);
// The state of the filter pane that the result drawn last was aggregated
// with: a filter whose color levels are refused goes back to it (`viewFailed`).
const restorePoint = new RestorePoint();
const filterPane = new FilterPane(
  document.getElementById("filters"),
  (conditions) => {
    filters = conditions;
    tableFollowsFilters();
    statusLine.release();
    applyFilters();
  },
  // A card added, removed or moved is committed at once (`recordImmediate`).
  (edit) => recordImmediate("filters", edit),
  // The dialog of a card of an expression (Issue #633), while no other
  // dialog is open.
  (card) => {
    if (document.querySelector("dialog[open]") === null) filterExpressionDialog.open(card);
  },
  // "Create flag…" of a card's menu (Issue #680): the flag columns the
  // column list's last answer knows, and the overlay of a conversion.
  {
    blocked: ({ expression, columns, active }) =>
      filterFlagBlocked({ expression, columns, active, flags: columnList.flags(), converting: !converting.hidden }),
    open: (condition, temporal) => {
      if (document.querySelector("dialog[open]") === null) filterFlagDialog.open(condition, temporal);
    },
  },
);
// The dialog of a flag column of a card's condition (Issue #680).
const filterFlagDialog = new FilterFlagDialog(document.getElementById("filter-flag"), { created: flagCreated, toasts });
// The dialog that writes the expression of a card of the filter pane: it
// only checks the expression, and the pane takes what it made.
const filterExpressionDialog = new FlagExpressionDialog(document.getElementById("filter-expression"), {
  created: (made) => filterPane.takeExpression(made),
  toasts,
  mode: FILTER,
});
activityBar.attach(filterPane);
// The bar's table button opens the table of the selected rows, or of every
// row that passes the local filter without a selection (Issue #545), and
// shows whether the table is open. The window has none: its Table tab shows
// every row (docs/spec/ui-state.md, "グラフのタブ").
if (!document.documentElement.classList.contains("desktop")) {
  activityBar.onTable = () => table.toggle(boxSelection.state !== null, filters);
}
table.onState = () => showTableButton();
showTableButton();

function showTableButton() {
  activityBar.setTable(table.opened(), boxSelection.state !== null);
}
// The window's title bar folds the right column; its size change aggregates
// again as the left pane's does.
attachSideToggle(document.getElementById("side"));

// Removes the figure of a graph that cannot be drawn (`drawable`).
function clearPlot() {
  boxSelection.clear();
  generation++;
  plotState.plotting = 0;
  // A new cutting or number to a row has no graph to plot again.
  plotState.plottedEncoding = null;
  setPending(false);
  hideHover();
  Plotly.purge(gd);
  plotBar.sync();
  plotState.drawnKey = null;
  legend.clear();
  showImages(null, null);
  const old = plotState.overview?.bitmaps;
  plotState.overview = null;
  showSaveTitle();
  releaseImages(old);
  plotState.current = null;
  plotState.autoMeta = null;
  // The next figure starts unlocked over its automatic ranges.
  axisRanges.setFrozen(false);
  showFreeze();
  options.wrapAuto = null;
  setWrapAuto(null);
  elementBar.setPointsText(null);
  elementBar.setLineText(null);
  stage.classList.remove("scrolls");
  sticky.set(null);
  builder.layout();
  empty.hidden = false;
  noRows.hidden = true;
  statusLine.show("");
  hoverWarning.hidden = true;
  logWarning.hidden = true;
}

// Plots the drawn graph again, when there is one and, with `element`, when it draws that element.
function replot(element = null) {
  if (!plotState.plottedEncoding) return;
  if (element !== null && !plotState.plottedEncoding.elements.includes(element)) return;
  plot(plotState.plottedEncoding);
}

// Draws the markers of every series in another size, dropping the sizes of
// single symbol levels: the graph is plotted again.
function setShapeSize(size) {
  options.setShapeSize(size);
  replot();
}

// Draws the shapes of a symbol level in another size: the graph is plotted again.
function setLevelSize(column, level, size) {
  options.setLevelSize(column, level, size);
  replot();
}

// Draws the points of a symbol level in another shape, or in the shape of
// its place again (null): the graph is plotted again.
function setLevelShape(column, level, shape) {
  options.setLevelShape(column, level, shape);
  replot();
}

// Draws the lines of every series in another width: a graph with them is
// plotted again.
function setLineWidth(width) {
  options.lineWidth = width;
  replot("line");
}

// Joins the rows of one X another way: a graph with lines is plotted again.
function setLineAggregation(aggregation) {
  options.lineAggregation = aggregation;
  replot("line");
}

// Fits the smoothing lines another way: a graph with them is plotted again.
// Another band of the straight lines only draws them again, committed at
// once: its step takes the band alone, not a method still being plotted.
function setSmoothing(picked) {
  const refit = JSON.stringify(smoothRequest(picked)) !== JSON.stringify(smoothRequest(options.smoothing));
  options.smoothing = picked;
  elementBar.setSmoothText(smoothingText(picked));
  if (refit) {
    replot("smooth");
    return;
  }
  layers.draw();
  recordImmediate("options", (settings) => ({
    ...settings,
    smoothing: { ...settings.smoothing, band: picked.band },
  }));
}

// Draws the histograms another way: another axis, number of bins or kind
// (the histograms or their ECDF) counts them again (a graph with them is
// plotted again); another height only draws the bars again, committed at
// once: its step takes the height alone, not an axis or a number of bins
// still being plotted. So do what lies in front, the points or the bars,
// and the way a figure of X alone puts its bars together. A figure of X
// alone moves its counts' axes to the new range and names it in the Y zone.
function setHistogram(picked) {
  const recount = ["axis", "bins", "kind"].some((key) => picked[key] !== options.histogram[key]);
  options.histogram = picked;
  elementBar.setHistogram(picked);
  builder.render();
  if (recount) {
    replot("hist");
    return;
  }
  layers.draw();
  if (plotState.current?.hist_only && gd._fullLayout) moveAxes(shownRanges(gd, plotState.current));
  recordImmediate("options", (settings) => ({
    ...settings,
    histogram: { ...settings.histogram, stat: picked.stat, front: picked.front, multiple: picked.multiple },
  }));
}

// Shows another statistic in the bars of the bar charts, places them
// another way or draws other error bars: a graph with them is plotted again
// (the server takes the range of the y axis of stacked bars). The value
// labels alone are drawn again at once, from the meta.
function setBar(picked) {
  const replotted = !sameBars(picked, options.bar);
  options.bar = picked;
  elementBar.setBar(picked);
  if (replotted) {
    replot("bar");
    return;
  }
  layers.draw();
  recordImmediate("options", (settings) => ({ ...settings, bar: { ...settings.bar, labels: picked.labels } }));
}

// Whether the graph `encoding` draws bar charts alone with the axes' scales
// now (`barsOnly`), which the bars stacked to 100 % need.
function drawsBarsOnly(encoding) {
  return barsOnly(encoding, encoding.elements, builder.numeric, builder.temporal, axes.scales);
}

// Stacks the bars stacked to 100 % when the graph `encoding` no longer draws
// bar charts alone (`followBarsOnly`): an element added, a column placed
// whose pairs draw no bar, a Y put on a log axis. The plot the caller makes
// takes the setting with the graph's.
function followBars(encoding) {
  const bar = followBarsOnly(options.bar, drawsBarsOnly(encoding));
  if (bar === options.bar) return;
  options.bar = bar;
  elementBar.setBar(bar);
}

// Returns whether the graph `encoding` can have each element, with the axes'
// scales now (`ElementBar.allow`): a Y on a log axis has no bar charts
// (`hasBarPair`).
function allowedElements(encoding) {
  return {
    line: hasLinePair(encoding, builder.numeric),
    box: hasBoxPair(encoding, builder.numeric),
    smooth: hasSmoothPair(encoding, builder.numeric),
    hist: hasHistPair(encoding),
    bar: hasBarPair(encoding, builder.numeric, builder.temporal, axes.scales),
  };
}

// Judges the elements of the graph `encoding` again (`allowedElements`);
// those no longer possible are turned off, an edit that plots the graph
// (`onChange`). Returns whether the elements drawn changed.
function allowElements(encoding) {
  return elementBar.allow(allowedElements(encoding), histOnly(encoding));
}

// Judges the bar charts of the graph `encoding` again with the axes' scales
// now, without plotting it (`hasBarPair`): of the elements, only theirs
// follows the scales, and the others keep the state they came with (a step
// of undo or a favorite as it was taken). The zones take the elements that
// changed as an edit of theirs, which the plot the caller makes commits or
// rolls back. Returns the graph with them.
function allowQuietly(encoding) {
  const allowed = { bar: allowedElements(encoding).bar };
  if (!elementBar.allow(allowed, histOnly(encoding), false)) return encoding;
  builder.setElementsQuietly(elementBar.elements());
  return { ...encoding, elements: elementBar.elements() };
}

// Plots the graph again after an axis changed its scale
// (`AxisControls.setLog`), with the elements the scales let it have: a Y on
// a log axis turns the bar charts off, and a linear one lets them be pressed
// again. A refused plot rolls the elements back with the zones; returns the
// plot's result.
function replotScales() {
  const encoding = allowQuietly(plotState.plottedEncoding);
  followBars(encoding);
  drawnRolesKey = drawnRoles(encoding);
  return plot(encoding);
}

let drawnRolesKey = drawnRoles({
  x: [],
  y: [],
  color: null,
  row: null,
  col: null,
  wrap: null,
  elements: ["points"],
  symbol: null,
});
// The columns of the chips of the roles that can be stashed (`STASHABLE`),
// stashed or not: the key of the zones as last edited.
function placedRoles(encoding) {
  return JSON.stringify(Object.fromEntries(STASHABLE.map((role) => [role, encoding[role]])));
}
let placedRolesKey = placedRoles({ color: null, symbol: null, row: null, col: null, wrap: null });
// Cuts a numeric color column another way, or draws it as a gradient (null):
// the series change, so the graph is plotted again.
function setColorBins(bins) {
  options.colorBins = bins;
  replot();
}

// Picks the color of a color level, or the palette's again (null).
function setLevelColor(level, color) {
  pickColor(level, color);
  recolor();
}

// Draws the decoded images again in new colors (of the scale, or picked for
// the levels): the overview's, the drawn result's and the selection layer's.
// Their files are still on the server, so no aggregation runs. Images being
// decoded meanwhile are decoded again in the new colors (`loadImages`).
async function recolor() { // noqa: C901
  colorsChanged();
  legend.render();
  // The boxes and the smoothing lines take the new colors at once.
  layers.draw();
  if (!plotState.overview) return;
  const mine = generation;
  const shown = plotState.current;
  const layerOf = boxSelection.layerToRecolor();
  const [overviewImages, shownImages_, layerImages] = await Promise.all([
    plotState.overview.bitmaps ? fetchImages(plotState.overview.meta) : null,
    shown && shown !== plotState.overview.meta ? fetchImages(shown) : null,
    layerOf ? loadImages(layerOf.layer, shown).catch(() => null) : null,
  ]);
  if (mine !== generation) {
    for (const b of [overviewImages, shownImages_, layerImages]) releaseImages(b);
    return;
  }
  if (overviewImages) {
    const old = plotState.overview.bitmaps;
    plotState.overview.bitmaps = overviewImages;
    if (plotState.current === plotState.overview.meta) showImages(plotState.current, overviewImages);
    releaseImages(old);
  }
  if (shownImages_ && plotState.current === shown) showImages(shown, shownImages_);
  else releaseImages(shownImages_);
  if (layerImages) boxSelection.replaceBitmaps(layerOf, layerImages);
}

// The element icons, made after the builder whose elements they set.
let elementBar = null;
const builder = new Builder(
  builderRoot,
  document.getElementById("columns"),
  (encoding) => {
    // Elements no longer possible are turned off; that edit comes back here.
    if (elementBar && allowElements(encoding)) return;
    followBars(encoding);
    // The settings of a column go with the column of its chip, not the one
    // drawn: a stash (`Builder.toggleStash`) keeps them.
    const placed = placedRoles(builder.encoding);
    const key = drawnRoles(encoding);
    // A stashed chip removed leaves the drawn graph as it is, but is an edit
    // as any other: it is plotted again, so that its result commits it.
    if (key === drawnRolesKey && placed === placedRolesKey) return;
    // A zone's new column takes the settings kept with it in the zone's
    // history when it was picked from there, else the defaults.
    const before = JSON.parse(placedRolesKey);
    for (const role of KEEPING_ROLES) {
      const column = builder.encoding[role];
      if (column !== before[role]) setColumnSettings(options, role, column, builder.restoredSettings(role));
    }
    if (builder.encoding.wrap !== before.wrap) closeWrapMenu();
    drawnRolesKey = key;
    placedRolesKey = placed;
    if (drawable(encoding, builder.numeric)) {
      plot(encoding);
    } else {
      // A graph without a figure is committed at once: no plot can fail.
      statusLine.release();
      clearPlot();
      plotState.serverAhead = false;
      builder.commit();
      record(captureSettings());
    }
  },
  {
    // The state derived from the graph, which a failed plot rolls back with
    // it. The wrap's number to a row with none set is the drawn result's.
    // The axis columns that keep their levels go back too, before the plot
    // that restores the committed graph (`plotFailed`) asks for them.
    save: () => ({
      drawnRolesKey,
      placedRolesKey,
      plottedEncoding: plotState.plottedEncoding,
      elements: elementBar?.state() ?? null,
      keepAxisLevels: axes.levels.columns(),
      waiting: savedWaiting(options),
      ...options.saved(),
    }),
    load: (state) => {
      const wrap = plotState.plottedEncoding?.wrap;
      ({ drawnRolesKey, placedRolesKey, plottedEncoding: plotState.plottedEncoding } = state);
      options.load(state);
      loadWaiting(options, state.waiting);
      axes.levels.clear();
      for (const column of state.keepAxisLevels) axes.levels.set(column, true);
      if (state.elements) elementBar.restore(state.elements);
      options.wrapAuto = plotState.current?.wrap_auto_cols ?? null;
      setWrapAuto(options.wrapAuto);
      // The Wrap form stays, with its draft, for the same wrap column (a
      // failed "Show null rows" of its own), showing the setting rolled
      // back; it closes for another one (Issue #101).
      if (plotState.plottedEncoding?.wrap === wrap) {
        setWrapNullRows(options.showNullRows.wrap);
      } else {
        closeWrapMenu();
      }
    },
  },
);
// A column leaving a zone goes into its history with the settings the zone
// kept for it; the history offers no flag column removed.
builder.columnSettings = (role, name) => columnSettings(options, role, name);
builder.available = (name) => !deletedFlags.has(name);
// An empty Y zone of a figure of X alone names the counts' axis, in the
// height of its bars and the way they are put together, or of its ECDF,
// drawn only with a numeric x column.
builder.emptyYName = () => {
  const encoding = builder.drawn();
  if (!histOnly(encoding)) return null;
  const ecdf = options.histogram.kind === "ecdf" && hasNumericX(encoding, builder.numeric);
  return countAxisName(options.histogram, ecdf);
};
builder.render();
// ---- undo and redo of the drawing settings (docs/spec/ui-state.md, "undo/redo") ----

// Returns the drawing settings of the zones' snapshot `snapshot`
// (`Builder.snapshot`) and the filter pane's state `filterState`
// (`FilterPane.snapshot`), with the element icons and the settings of the
// plot and of the axes as they are now: JSON values only.
function captureSettings(snapshot = builder.snapshot(), filterState = filterPane.sent) {
  return {
    zones: Builder.settings(snapshot),
    elements: elementBar.settings(),
    options: options.settings(snapshot.encoding.symbol),
    axes: axes.settings(),
    filters: filterSettings(filterState),
  };
}

// Returns the settings of the step shown (a copy).
// A step applied without the flag columns removed is shown without them,
// though the step keeps them (`applyStep`): its settings here are those
// shown (`keepShown`), whatever flags are made again after. The Table tab,
// without steps, shows the empty graph with its filter cards.
function shownSettings() {
  if (onTableTab()) return { ...structuredClone(emptySettings), filters: filterSettings(filterPane.snapshot()) };
  const step = page.history.steps[page.history.index];
  return structuredClone(page.shownOverride?.step === step ? page.shownOverride.settings : step.settings);
}

// Takes `settings` as those shown of the step `index` (`shownSettings`).
function keepShown(index, settings) {
  page.shownOverride = { step: page.history.steps[index], settings: structuredClone(settings) };
}

// Returns `settings` with the settings committed at once (`recordImmediate`)
// as they are now: the axes' but their scales and the columns that keep their
// levels, which a plot commits, the height of the histograms' bars, what
// lies in front and the way a figure of X alone puts them together, the band
// of the straight smoothing lines, the value labels of the bar charts, and
// the cards of the filter pane with the conditions of `settings`
// (`FilterPane.withCards`).
function withImmediate(settings) {
  const { stat, front, multiple } = options.histogram;
  const histogram = { ...settings.options.histogram, stat, front, multiple };
  const smoothing = { ...settings.options.smoothing, band: options.smoothing.band };
  const bar = { ...settings.options.bar, labels: options.bar.labels };
  return {
    ...settings,
    options: { ...settings.options, histogram, smoothing, bar },
    axes: { ...axes.settings(), logs: settings.axes.logs, keepLevels: settings.axes.keepLevels },
    filters: filterPane.withCards(settings.filters),
  };
}

// Takes the settings just committed (with those committed at once since,
// `withImmediate`) as a step after the one shown, unless they are its
// settings. A result of the step applied (its plot's, `mine`) moves to it
// first, so that it is the step shown.
function record(settings, mine = null) {
  if (plotState.applying !== null && mine !== null && plotState.applying.generation === mine && plotState.applying.move) {
    page.history.moveTo(plotState.applying.index);
    // A step applied without the flag columns removed (`applyStep`) stays
    // as it is, with the steps after it.
    if (plotState.applying.kept) {
      keepShown(plotState.applying.index, plotState.applying.kept);
      plotState.applying = null;
      showUndo();
      return;
    }
  }
  page.history.push(withImmediate(settings));
  plotState.applying = null;
  showUndo();
}

// Takes a change drawn at once, without a plot, as committed: the dialog's
// settings, the angle or the direction of an axis column (`part` "axes"), a
// card of the filter pane added, removed or moved ("filters"), the height of
// the histograms' bars, what lies in front of them, the way a figure of X
// alone puts them together, the band of the straight smoothing lines or the
// value labels of the bar charts ("options"). Its step is
// the step shown with that change alone (`edit` of that part): an edit
// being plotted or applied (`applySettings`), or a condition whose result is
// not drawn yet, is not in it, but in the step its result makes. The step
// being applied no longer moves there: its result is a step of its own.
function recordImmediate(part, edit) {
  if (page.history.index < 0) return;
  if (plotState.applying !== null) plotState.applying.move = false;
  const settings = shownSettings();
  settings[part] = edit(settings[part]);
  page.history.push(settings);
  showUndo();
}

// Sets the settings that are not the zones' from `settings`: the plot's,
// the axes', the element icons and the filter pane.
function applyOthers(settings) {
  options.applySettings(settings.options);
  elementBar.setSmoothText(smoothingText(options.smoothing));
  elementBar.setHistogram(options.histogram);
  elementBar.setBar(options.bar);
  axes.applySettings(settings.axes);
  elementBar.restore({ ...settings.elements, histOnly: histOnly(settings.zones.encoding) });
  filterPane.applySettings(settings.filters);
  filters = filterPane.conditions();
  tableFollowsFilters();
}

// The table of every row shows the rows passing the page's local filter: a
// change of its conditions shows it again from the top, folded or not; the
// table of the selected rows follows them with the selection's layer.
function tableFollowsFilters() {
  if (table.showsAll() && filtersKey(table.allFilters) !== filtersKey(filters)) table.showAll(filters);
}

// Puts back the settings of the step shown, after the zones went back to the
// committed graph (`Builder.rollback`); before the first step, those of the
// empty graph.
function revertSettings() {
  const shown = page.history.steps[page.history.index];
  applyOthers(shown ? shownSettings() : structuredClone(emptySettings));
}

// Takes the settings now as the first step of undo and redo when there is
// none yet: the page opened with the drawing settings of a file waits for
// their result to be the first step (`applyInitialDraw`), and their failed or
// cancelled plot leaves the empty graph as that step.
function recordFirst() {
  if (page.history.index < 0) record(captureSettings());
}

// Applies the drawing settings `settings`, as an edit of them by hand: the
// graph is plotted, and its result committed (`record`); a failure puts the
// settings of the step shown back (`plotFailed`). A graph without a figure
// is committed at once. Settings that change the axis dialog's settings
// alone, whose lines need no statistics the drawn result lacks
// (`drawsWithoutPlot`), are drawn on that result at once instead, as from
// the dialog. With `index`, the step of undo or redo they are, the history
// moves to that step; without (a favorite recalled), they are a new step
// after the one shown, as an edit's (`record`, `recordImmediate`). `keep`
// (`keptView`) is the view and the selection their plot draws again: those
// of a graph tab shown again (`showTab`).
function applySettings(settings, index = null, keep = null) {
  statusLine.release();
  const shown = page.history.steps[page.history.index]?.settings;
  if (plotState.current && gd._fullLayout && plotState.plotting === 0 && shown && drawsWithoutPlot(plotState.current, shown, settings)) {
    axes.applySettings(settings.axes);
    plotState.applying = null;
    if (index === null) {
      recordImmediate("axes", () => structuredClone(settings.axes));
    } else {
      page.history.moveTo(index);
      showUndo();
    }
    axes.redraw();
    return;
  }
  const wrap = builder.encoding.wrap;
  applyOthers(settings);
  loadWaiting(options, null);
  builder.load(settings.zones);
  // The log axes put back judge the bar charts again (`hasBarPair`).
  const encoding = allowQuietly(builder.drawn());
  drawnRolesKey = drawnRoles(encoding);
  placedRolesKey = placedRoles(builder.encoding);
  if (builder.encoding.wrap !== wrap) {
    options.wrapAuto = null;
    closeWrapMenu();
  }
  if (drawable(encoding, builder.numeric)) {
    plot(encoding, { keep });
    // `plot` took its generation before its first wait. A failure puts the
    // step shown back (`plotFailed`) for a favorite too, whose settings
    // are not the zones' alone.
    plotState.applying = { index, generation, move: index !== null };
  } else {
    clearPlot();
    plotState.serverAhead = false;
    builder.commit();
    plotState.applying = null;
    if (index === null) record(captureSettings());
    else page.history.moveTo(index);
  }
  showUndo();
}

// ---- the file of the drawing settings (docs/spec/ui-state.md, "描画設定のファイル") ----

// Whether the drawing settings can be saved to a file: a figure drawn, no
// plot in flight and no conversion's overlay, as a favorite's save.
function canSaveDrawFile() {
  return page.history.index >= 0 && plotState.current !== null && Boolean(gd._fullLayout) && plotState.plotting === 0 && converting.hidden;
}

// Returns the server's answer of the file of the committed drawing settings
// (`POST /api/draw-file`): the file's content, with its default name in
// `Content-Disposition`. Throws when the server refuses.
async function drawFileResponse() {
  const settings = shownSettings();
  const response = await fetch("/api/draw-file", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ settings, columns: referencedColumns(settings) }),
  });
  if (!response.ok) throw new Error(errorText(await response.text(), response.status));
  return response;
}

// The window's `File → Save drawing settings…` (`titlebar.js`): whether it is
// enabled, the file's content to save (null when it cannot be saved now),
// and the result of the save, `{saved}`, `{error}` or null when the dialog
// was closed.
window.ddvizCanSaveDrawFile = canSaveDrawFile;
window.ddvizDrawFile = async () => (canSaveDrawFile() ? (await drawFileResponse()).text() : null);
window.ddvizDrawFileSaved = (result) => {
  if (!result) return;
  if (result.saved) toasts.show(`Saved the drawing settings (${result.saved})`, "success");
  else toasts.show(`Could not save the drawing settings: ${result.error}`);
};
// What the window's `File → Open…` cannot open, which leaves the graph as it is.
window.ddvizShowError = (text) => toasts.show(text);
// The file of the drawing settings of the tab shown, read as the window's
// save starts (`path`, or null) and kept once saved there (`saved`): a tab
// shown meanwhile does not take it (docs/spec/ui-state.md, "グラフのタブ").
window.ddvizTabFile = () => {
  const tab = graphTabs?.active ?? null;
  return {
    path: tab?.file ?? null,
    saved: (path) => {
      if (tab) tab.file = path;
    },
  };
};
// What the window compares a file of the drawing settings opened from the
// graph with (`pick_open`): the data as the file would keep it
// (`GET /api/draw-file/source`) and whether the tabs are at their limit;
// null when the server does not answer, which opens the file as one of
// other data.
window.ddvizDrawHere = async () => {
  if (graphTabs === null) return null;
  try {
    const response = await fetch("/api/draw-file/source");
    if (!response.ok) return null;
    return { source: await response.json(), full: !graphTabs.canAdd };
  } catch (error) {
    console.error(error);
    return null;
  }
};
window.ddvizOpenDrawTab = (opened) => openDrawTab(opened);
// Ctrl+S and Ctrl+Shift+S, in the window only, before the page waits for its
// data, so that WebView2's own `Save page` does not open meanwhile.
if (document.documentElement.classList.contains("desktop")) {
  attachDrawFileKeys(canSaveDrawFile, () => window.ddvizSaveDrawFile(), () => window.ddvizSaveDrawFileAs());
}

// ---- the join (docs/spec/join.md, "横の結合") ----

// Whether the input is joined (`GET /api/source`), null until known, and
// the joined table's name, which the column list shows on the joined columns.
let joined = null;
let joinLabel = "";
// The transformations of columns on the server, `[{column, expr}]` in the
// order made (`GET /api/source`), which a favorite keeps (docs/spec/flags.md,
// "列の置き換え").
let transformList = [];
const joinDialog = new JoinDialog(document.getElementById("join"), {
  // The window's OS dialog, through the title bar (`titlebar.js`): the page
  // never calls pywebview itself.
  choose: document.documentElement.classList.contains("desktop") ? (kind) => window.ddvizChooseJoin(kind) : null,
  joined: joinDone,
  // A dry run and the join convert their keys first, which shows the
  // overlay of a conversion; no plot result follows to take it away.
  answered: () => {
    converting.hidden = true;
  },
  // The rows of both tables are saved as the plot's data is, its toasts
  // above the dialog.
  saves,
  toasts,
});

// The rows of the whole data in the footer, left of the memory: those of
// the input after Load and the join (`GET /api/source`), whatever the
// filter and the selection.
const totalRows = document.getElementById("total-rows");
function showTotalRows(rows) {
  totalRows.textContent = `${counted(rows, "row")} in all`;
  totalRows.hidden = false;
}

// The number of the last `readSource` sent: an answer to an older one does
// not overwrite what a newer one read.
let sourceSeq = 0;

// Reads the input's files, its join and its transformations
// (`GET /api/source`); null when the server does not answer. The answer to
// the first read at start, late, does not take back the transformations
// the file of the drawing settings made since (`flagInitialDraw`).
async function readSource() {
  const seq = ++sourceSeq;
  try {
    const response = await fetch("/api/source");
    if (!response.ok) return null;
    const found = await response.json();
    if (seq !== sourceSeq) return found;
    joined = found.join !== null;
    joinLabel = found.join?.label ?? "";
    transformList = found.transforms;
    showTotalRows(found.rows);
    return found;
  } catch (error) {
    console.error(error);
    return null;
  }
}

// Whether the join dialog may open: not joined yet, no conversion's overlay,
// the dialog not open.
function canJoin() {
  return joined === false && converting.hidden && !joinDialog.isOpen;
}

function openJoin() {
  if (canJoin()) joinDialog.open();
}

// After a join: tells what was added and searches the column list again as
// it is, with the joined columns marked, and the table shown reads its
// columns again (`followColumns`). The graph, filters, favorites and
// undo's steps stay; the join is not a step.
async function joinDone(answer, kind, sameNames) {
  joined = true;
  toasts.show(joinedText(answer, kind, sameNames), "success");
  await readSource();
  await followColumns();
}

// Ctrl+J, in the window and in a browser, unless `keyTaken` (as undo's
// keys) or with Shift, Alt or Meta: opens the dialog, or after the join
// tells it is done once; nothing while it cannot open otherwise. The
// browser's own Ctrl+J (its downloads) never opens.
function attachJoinKey() {
  document.addEventListener("keydown", (event) => {
    if (!event.ctrlKey || event.shiftKey || event.altKey || event.metaKey || event.isComposing) return;
    if (event.key.toLowerCase() !== "j" || keyTaken(event)) return;
    event.preventDefault();
    if (canJoin()) joinDialog.open();
    else if (joined === true) toasts.show(JOIN_ONCE);
  });
}

// The window's `Data → Join…` (`titlebar.js`): whether it is enabled, and
// opening the dialog.
window.ddvizCanJoin = canJoin;
window.ddvizOpenJoin = openJoin;

// Joins the table of the file of the drawing settings (`source.join`, #345)
// before its columns are checked, under the overlay of a conversion: reads
// the table, joins it, then lists the columns again. A join that fails is
// told in the status bar (and its toast), and the settings are applied
// without it: the joined columns are taken out as any the data lacks. No
// toast of the join done (`joinedText`).
async function joinInitialDraw(join) {
  await sourceRead;
  // Joined already (the page loaded again): its columns are listed.
  if (joined === true) return;
  showJoining(converting);
  converting.hidden = false;
  joiningInitialDraw = true;
  try {
    for (const [url, body] of [
      ["/api/join/source", { paths: join.paths, recursive: join.recursive }],
      ["/api/join", { kind: join.kind, keys: join.keys, columns: join.columns, same_names: join.same_names }],
    ]) {
      const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!response.ok) throw new Error(errorText(await response.text(), response.status));
    }
  } catch (error) {
    console.error(error);
    statusLine.error(`Could not make the join of the drawing settings (${error.message})`);
    return;
  } finally {
    joiningInitialDraw = false;
    converting.hidden = true;
  }
  await readSource();
  await columnList.refresh();
}

// Makes the flag columns and the transformations of columns of the file of
// the drawing settings (`source.flags`) after its join, in their order, then
// lists the columns again. A flag or a transformation refused is told in
// the status bar, and the next is made: the settings that refer to a flag
// refused are taken out as any column the data lacks. The transformations
// are made only while the server has none: a page loaded again finds them
// made (docs/spec/flags.md, "列の置き換え"). The transformations made are read
// again (`readSource`), for a favorite saved next to keep them. Returns
// those refused (`createFlags`).
async function flagInitialDraw(flags) {
  const transforms = ((await readSource())?.transforms ?? []).length === 0;
  const refused = await createFlags(flags, transforms);
  for (const flag of refused) statusLine.error(refusedFlagText(flag));
  await readSource();
  await columnList.refresh();
  return refused;
}

// ---- the flag columns (docs/spec/flags.md, "フラグ列") ----

// The dialogs that make a flag column and confirm the removal of one in use.
const flagDialog
 = new FlagDialog(document.getElementById("flag"), { created: flagCreated, toasts });
const flagDeleteDialog = document.getElementById("flag-delete");

// What the column menu does with the flag columns and the columns
// transformed (`openColumnMenu`).
const flagActions = {
  busy: () => ({ plotting: plotState.plotting !== 0, converting: !converting.hidden }),
  create: (column) => flagDialog.open(column),
  duplicate: (column) => openFlagDuplicates(column),
  remove: (name) => deleteFlag(name),
  transform: (column) => openTransform(column),
  restore: (name) => restoreColumn(name),
};

// The dialog of a flag by expression (`Data → Flag by expression…`,
// Ctrl+Shift+J): it may open on the graph's screen with no conversion's
// overlay and no dialog open.
const flagExpressionDialog = new FlagExpressionDialog(document.getElementById("flag-expression"), {
  created: flagCreated,
  // Its parts are written under the overlay of a conversion; no plot
  // result follows to take it away.
  answered: () => {
    converting.hidden = true;
  },
  toasts,
});

function canFlagExpression() {
  return converting.hidden && document.querySelector("dialog[open]") === null;
}

function openFlagExpression() {
  if (canFlagExpression()) flagExpressionDialog.open();
}

window.ddvizCanFlagExpression = canFlagExpression;
window.ddvizOpenFlagExpression = openFlagExpression;
attachFlagExpressionKey(canFlagExpression, () => flagExpressionDialog.open());

// The dialog of a flag of duplicates (`Data → Flag duplicates…`, and
// `Flag duplicates…` of the column menu with its column in the first row):
// it may open as the dialog of a flag by expression does.
const duplicateFlagDialog = new DuplicateFlagDialog(document.getElementById("duplicate-flag"), {
  created: flagCreated,
  // Its parts are written under the overlay of a conversion, as a flag by
  // expression's.
  answered: () => {
    converting.hidden = true;
  },
  toasts,
});

function openFlagDuplicates(column = null) {
  if (canFlagExpression()) duplicateFlagDialog.open(column);
}

window.ddvizCanFlagDuplicates = canFlagExpression;
window.ddvizOpenFlagDuplicates = () => openFlagDuplicates();

// The save of the whole table as Parquet (`File → Save table as Parquet…`,
// Issue #634): every column, of the rows the page's local filter keeps or of
// every row, with or without a figure. Its dialog may open as the dialog of
// a flag by expression does.
const tableSaveDialog = new TableSaveDialog(document.getElementById("table-save"), {
  saves,
  start: (rows) => saves.start("parquet", { url: "/api/plot-data/table", fields: { rows, filters } }),
});

window.ddvizCanSaveTable = canFlagExpression;
window.ddvizOpenSaveTable = () => {
  if (canFlagExpression()) tableSaveDialog.open();
};

// ---- the columns transformed (docs/spec/flags.md, "列の置き換え") ----

// The dialog that transforms a column (`Transform column…` of the column
// menu), that of a flag by expression titled for it: it may open as that
// one does.
const transformDialog = new FlagExpressionDialog(document.getElementById("transform"), {
  created: (name) => columnChanged(name, `Transformed column: ${name}`),
  // Its parts are written under the overlay of a conversion, as a flag by
  // expression's.
  answered: () => {
    converting.hidden = true;
  },
  toasts,
  mode: TRANSFORM,
});

function openTransform(column) {
  if (canFlagExpression()) transformDialog.open(column);
}

// Removes the last transformation of the column `name` (`POST
// /api/transforms/restore`): it holds the values before it again
// (`columnChanged`). A refusal (something reads it) is told in the status
// bar and changes nothing.
async function restoreColumn(name) {
  const response = await fetch("/api/transforms/restore", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ column: name }),
  });
  if (!response.ok) {
    statusLine.error(errorText(await response.text(), response.status));
    return;
  }
  await columnChanged(name, `Restored column: ${name}`);
}

// After the values of the column `name` changed (transformed or restored),
// told by a toast `message`: the column list is searched again, the table
// shown reads its rows again, and the filter card of the column loads its
// summary again. Settings shown that refer to it are plotted again; when
// its kind changed, those settings without it are applied
// (`applyWithout`). Undo's steps and favorites applied later that hold it
// of another kind are taken without it (`DeletedFlags.forget`).
async function columnChanged(name, message) {
  const settings = shownSettings();
  const kinds = await followTransforms([name]);
  toasts.show(message, "success");
  const referenced = referencedColumns(settings).includes(name);
  if (referenced && kinds[name] !== null && !holdsKind(settings, name, kinds[name])) {
    applyWithout(settings, name);
    return;
  }
  // The card's range follows the new values (`loadSummary`), and the plot
  // the card: a range of the values before is not sent again. The graph is
  // plotted again, its axes from the new values.
  await filterPane.reloadSummary(name);
  filterPane.commit();
  if (referenced) replot();
}

// Follows the columns `names` whose values changed: the transformations
// are read again (`readSource`), the column list is searched again, the
// table shown reads its rows again, and the summaries of their filter
// cards known are dropped (`FilterPane.forget`). Undo's steps and favorites applied later that hold one
// of another kind are taken without it (`DeletedFlags.forget`). Returns
// the kind of each (`columnKinds`; null when not known).
async function followTransforms(names) {
  let kinds = Object.fromEntries(names.map((name) => [name, null]));
  try {
    kinds = { ...kinds, ...(await columnKinds(names)) };
  } catch (error) {
    statusLine.error(error.message);
  }
  for (const name of names) {
    deletedFlags.add(name);
    deletedFlags.forget(name, kinds[name]);
    filterPane.forget(name);
  }
  await readSource();
  await followColumns();
  return kinds;
}

// Follows a change of the data's columns or of their values: the column
// list is searched again as it is (a refusal told in the status bar), then
// the table shown reads its columns and rows again (`SelectionTable.reload`;
// nothing while it is hidden).
async function followColumns() {
  try {
    await columnList.refresh();
  } catch (error) {
    statusLine.error(error.message);
  }
  table.reload();
}

// Makes the transformations of the server those of a favorite, `wanted`
// (`[{column, expr}]` in the order made): those after the ones both share
// first are restored, the last first, then those of the favorite made in
// order, under the overlay of a conversion. A refusal stops there and is
// told in the status bar. Returns the columns changed.
async function syncTransforms(wanted) {
  const have = transformList;
  let shared = 0;
  const alike = (a, b) => a.column === b.column && a.expr === b.expr;
  while (shared < have.length && shared < wanted.length && alike(have[shared], wanted[shared])) shared++;
  if (shared === have.length && shared === wanted.length) return [];
  const steps = [
    ...have.slice(shared).reverse().map(({ column }) => ["/api/transforms/restore", { column }]),
    ...wanted.slice(shared).map(({ column, expr }) => ["/api/transforms", { column, expr }]),
  ];
  const changed = new Set();
  try {
    for (const [url, body] of steps) {
      const response = await fetch(url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(body),
      });
      if (!response.ok) throw new Error(errorText(await response.text(), response.status));
      changed.add(body.column);
    }
  } catch (error) {
    statusLine.error(`Could not make the favorites' transforms again (${error.message})`);
  } finally {
    converting.hidden = true;
  }
  if (changed.size) await followTransforms([...changed]);
  return [...changed];
}

// Returns the settings a favorite saves and is compared by: the settings of
// the step shown with the transformations of the server (`transforms`).
function favoriteSettings() {
  return { ...shownSettings(), transforms: structuredClone(transformList) };
}

// Recalls a favorite (`favoriteSettings`): its transformations made first
// (`syncTransforms`), then its settings applied, once the summaries of its
// filter cards are loaded again when they changed (those of the cards shown
// of the columns changed, `FilterPane.reloadSummary`, and those of the cards
// to come, `FilterPane.prepare`, as the file of the drawing settings does);
// when the settings draw without a plot, a graph drawn is plotted again once
// the transformations changed.
async function applyFavorite({ transforms, ...settings }) {
  const changed = await syncTransforms(transforms);
  const kept = withoutDeleted(settings);
  if (changed.length) {
    try {
      await Promise.all(changed.map((name) => filterPane.reloadSummary(name)));
      await filterPane.prepare(kept.filters);
    } catch (error) {
      statusLine.error(error.message);
    }
  }
  applySettings(kept);
  if (changed.length && plotState.applying === null) replot();
}

// ---- the flags of the selected rows (docs/spec/flags.md, "範囲選択のフラグ") ----

// The dialog of a flag of the selected rows (`Create flag from selection…`
// of the table's ⋮ menu), which paints over
// the flags of the selected rows the column list's last answer knows.
const selectionFlagDialog = new SelectionFlagDialog(document.getElementById("selection-flag"), {
  flags: () => columnList.flags(),
  created: selectionFlagMade,
  // Its parts are written under the overlay of a conversion, as a flag by
  // expression's.
  answered: () => {
    converting.hidden = true;
  },
  toasts,
});

// Returns what a flag of the selected rows needs (`selectionFlagBlocked`):
// the server holds the selection's layer over the result drawn once it
// came for it.
function selectionFlagState() {
  const state = boxSelection.state;
  return {
    selected: state !== null,
    gathering: state !== null && !boxSelection.holds(plotState.current),
    rows: table.rows,
    plotting: plotState.plotting !== 0,
    converting: !converting.hidden,
  };
}

// Returns why a flag of the selected rows cannot be made now, "" when it
// can (`selectionFlagBlocked`).
function selectionFlagReason() {
  return selectionFlagBlocked(selectionFlagState());
}

function openSelectionFlag() {
  if (selectionFlagReason() || document.querySelector("dialog[open]") !== null) return;
  selectionFlagDialog.open();
}

// After a flag of the selected rows made or painted over from the dialog:
// `flagPainted` with the toast of either.
function selectionFlagMade({ name, merged }) {
  return flagPainted(name, merged, merged ? `Painted over flag column: ${name}` : `Created flag column: ${name}`);
}

// After a flag of the selected rows made or painted over (`merged`), from
// the dialog or by Exclude and Include: as after a flag made
// (`flagCreated`), with the toast `message`. Painted over, its values
// changed: its filter card loads its summary again (the table shown reads
// its values again with its columns, as after a flag made). The step shown is
// plotted again (the same settings, so no new step of undo) when its
// settings refer to the flag painted over, or when the flag is that of the
// rows left out of the automatic ranges and they are left out, whichever
// way it was made or painted (docs/spec/axes.md, "自動範囲から除外する行").
async function flagPainted(name, merged, message) {
  await forgetDeleted(name);
  toasts.show(message, "success");
  await followColumns();
  if (merged) filterPane.reloadSummary(name);
  if (page.history.index < 0) return;
  const excluded = name === RANGE_EXCLUDED && rangeExcludeOn;
  if (excluded || (merged && referencedColumns(shownSettings()).includes(name))) replot();
}

// ---- the rows left out of the automatic ranges (docs/spec/axes.md, "自動範囲から除外する行") ----

// Whether the rows flagged out of the automatic ranges are left out of them
// (`Data → Exclude flagged rows from auto range`): on by default, held by
// this page alone. A browser page (`--port`) has no title bar: always on.
let rangeExcludeOn = true;
// Whether a paint of Exclude or Include awaits its answer.
let paintingExclusion = false;

// Returns whether the page leaves rows out of the automatic ranges: it is
// on and the column list's last answer has the flag of the selected rows.
function excluding() {
  return rangeExcludeOn && hasExclusion(columnList.flags());
}

// Returns the key of the rows the page's automatic ranges are found among
// (`rowsKey`): its filter and the exclusion in effect.
function pageRowsKey() {
  return rowsKey(filters, excluding());
}

// Returns why Exclude (`include` false) or Include cannot be pressed now,
// "" when it can (`exclusionBlocked`): as a flag of the selected rows.
function exclusionReason(include) {
  return exclusionBlocked(include, selectionFlagState(), () => columnList.flags());
}

// Paints the selected rows out of the automatic ranges (`include` false)
// or back into them, with no dialog, under the overlay of a conversion. A
// refusal is told in the status bar.
async function paintExclusion(include) {
  if (paintingExclusion || exclusionReason(include)) return;
  paintingExclusion = true;
  let refused;
  try {
    refused = await sendExclusion(include);
  } catch (error) {
    refused = error.message;
  } finally {
    paintingExclusion = false;
    converting.hidden = true;
  }
  if (refused) {
    statusLine.error(refused);
    return;
  }
  await flagPainted(RANGE_EXCLUDED, true, exclusionToast(include));
}

// Aggregates the drawn figure again when the exclusion in effect changed
// from `before` (`excluding`), as a new filter does (`applyFilters`).
function followExclusion(before) {
  if (excluding() === before) return;
  statusLine.release();
  applyFilters();
}

// `Data → Exclude flagged rows from auto range` of the window's menu
// (titlebar.js): whether it is on, and the switch.
window.ddvizRangeExclude = () => rangeExcludeOn;
window.ddvizToggleRangeExclude = () => {
  const before = excluding();
  rangeExcludeOn = !rangeExcludeOn;
  followExclusion(before);
};

// After a flag column made: its name is no longer one removed, a toast
// tells it, and the column list and the table shown follow it
// (`followColumns`).
async function flagCreated(name) {
  await forgetDeleted(name);
  toasts.show(`Created flag column: ${name}`, "success");
  await followColumns();
}

// Forgets the flag column `name` made among those removed on this page,
// with the kind it is made of (`DeletedFlags.forget`); a kind not read is
// told in the status bar, and the settings that hold it keep it.
async function forgetDeleted(name) {
  if (!deletedFlags.has(name)) return;
  let kind = null;
  try {
    kind = (await columnKinds([name]))[name] ?? null;
  } catch (error) {
    statusLine.error(error.message);
  }
  deletedFlags.forget(name, kind);
}

// Returns the kind of each column `names` in the data (`POST
// /api/column-kinds`): "numeric", "categorical", a temporal kind, or null
// for one it lacks.
async function columnKinds(names) {
  const response = await fetch("/api/column-kinds", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ names }),
  });
  if (!response.ok) throw new Error(errorText(await response.text(), response.status));
  return response.json();
}

// Returns `settings` without the flag columns removed on this page they
// refer to, told in a toast; the settings themselves stay as they are.
function withoutDeleted(settings) {
  const { settings: kept, dropped } = deletedFlags.strip(settings);
  if (dropped.length) toasts.show(droppedFlagsText(dropped));
  return kept;
}

// Removes the flag column `name` (`POST /api/flags/delete`), once
// confirmed when the settings of the step shown use it (`flagPlaces`): the
// filter pane forgets its card, the column list and the table shown follow
// the removal (`followColumns`), and the settings without it are applied
// (`applyWithout`). Without such settings, the figure is aggregated again
// when the removal changed the exclusion in effect (`followExclusion`). The removal is no
// step of undo and redo. A refusal is told in the status bar and changes
// nothing.
async function deleteFlag(name) {
  const settings = shownSettings();
  const places = flagPlaces(settings, name);
  const before = excluding();
  if (places.length && !(await confirmDelete(flagDeleteDialog, name, places, toasts))) return;
  const response = await fetch("/api/flags/delete", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ name }),
  });
  if (!response.ok) {
    statusLine.error(errorText(await response.text(), response.status));
    return;
  }
  deletedFlags.add(name);
  filterPane.forget(name);
  await followColumns();
  if (!places.length) {
    followExclusion(before);
    return;
  }
  applyWithout(settings, name);
}

// Applies the settings shown, `settings`, without the column `name` (a flag
// removed, a column of another kind): as a favorite is, a step after the
// one shown, whose plot failing applies the empty graph
// (`emptyAfterFailure`); on the Table tab, its filter cards alone.
function applyWithout(settings, name) {
  const without = withoutColumns(settings, [name]).settings;
  if (onTableTab()) {
    applyOthers(without);
    return;
  }
  applySettings(without);
  if (plotState.applying !== null) plotState.applying.empty = true;
}

// Applies the drawing settings of the file opened with the input
// (`/api/initial-draw`) once its columns are known: its table joined first
// (`joinInitialDraw`) and its flag columns made (`flagInitialDraw`), then
// those of the settings the data lacks, or holds

// with another kind, are taken out with a warning (`reconcile`), and the
// summaries of their filter cards are loaded (`FilterPane.prepare`). Their
// result is the first step of undo and redo (`record` after the plot, or
// `recordFirst` after a failure).
// Settings the page cannot apply (the chooser checks their shape,
// `ddviz.shared.drawfile.SETTINGS_SHAPE`) leave the empty graph as that step.
async function applyInitialDraw(draw) {
  try {
    if (draw.source.join) await joinInitialDraw(draw.source.join);
    if (draw.source.flags.length) await flagInitialDraw(draw.source.flags);
    const checked = reconcile(draw.settings, draw.columns, await columnKinds(referencedColumns(draw.settings)));
    if (checked.dropped.length) toasts.show(droppedText(checked.dropped));
    // The filter cards' summaries come first: without them, the conditions
    // taken as the settings are applied would be none (Issue #342).
    await filterPane.prepare(checked.settings.filters);
    applySettings(checked.settings);
  } catch (error) {
    console.error(error);
    statusLine.error(`Could not apply the drawing settings (${error.message})`);
    builder.rollback();
    revertSettings();
    recordFirst();
  }
}

// Applies the step `{index, settings}` of undo or redo (`applySettings`),
// without the flag columns removed (`withoutDeleted`).
// Their plot's result moves to the step without taking a step of its own
// (`record`): the history is not rewritten. `keep` is as `applySettings`'s.
function applyStep({ index, settings }, keep = null) {
  // What the step showed before is dropped: applied as it is, it shows its own.
  if (page.shownOverride?.step === page.history.steps[index]) page.shownOverride = null;
  const kept = withoutDeleted(settings);

  applySettings(kept, index, keep);
  if (kept === settings) return;
  if (plotState.applying !== null) plotState.applying.kept = kept;
  else keepShown(index, kept);
}


// Cancels the edit being plotted: the plot is dropped (a newer generation)
// and the zones, the filter pane and the other settings go back to the
// committed ones, those of the step shown, which stays. The figure drawn
// stays; only when the server already holds the dropped plot's result
// (`serverAhead`) is the committed graph plotted again, as after a failure.
function cancelPlot() {
  generation++;
  plotState.plotting = 0;
  markBusy();
  plotState.applying = null;
  statusLine.release();
  builder.rollback();
  revertSettings();
  recordFirst();
  plotState.requestedSize = plotState.shownSize;
  if (plotState.serverAhead) {
    if (plotState.plottedEncoding) {
      plot(plotState.plottedEncoding, { restoring: true, keep: keptView() });
    } else {
      clearPlot();
      builder.commit();
      plotState.serverAhead = false;
    }
    return;
  }
  if (plotState.current) showRows(plotState.current);
  else statusLine.show("");
  resumeShown();
}

// Undoes the drawing settings to the step before; while a plot is in
// flight, cancels its edit instead (`cancelPlot`), unless it plots the
// committed graph again or its result is being drawn.
function undo() {
  if (!converting.hidden) return;
  if (plotState.plotting !== 0) {
    if (!plotState.plottingRestore && plotState.drawing !== plotState.plotting) cancelPlot();
    return;
  }
  const target = page.history.undoTarget();
  if (target) applyStep(target);
}

// Redoes the drawing settings to the step after; nothing while a plot is in flight.
function redo() {
  if (!converting.hidden || plotState.plotting !== 0) return;
  const target = page.history.redoTarget();
  if (target) applyStep(target);
}

// Enables the buttons as undo and redo can go: undo while a plot is in
// flight too; neither while a conversion's overlay is shown. The favorites'
// button and the row of the tabs follow too (what they take).
function showUndo() {
  favoritesMenu?.refresh();
  tabStrip?.render();
  if (undoControls === null) return;
  const blocked = !converting.hidden;
  undoControls.undo.disabled = blocked || !(plotState.plotting !== 0 || page.history.canUndo);
  undoControls.redo.disabled = blocked || plotState.plotting !== 0 || !page.history.canRedo;
}

// ---- the graph tabs (docs/spec/ui-state.md, "グラフのタブ") ----

// Each graph tab keeps the state of the page of its graph (`tabpage.js`)
// while another is shown; the page has the figure of the tab shown alone.
// A tab shown again draws the result it kept (`keptOf`), which the
// server keeps for it, at its view; one whose result is gone, or that was
// left while plotting, is aggregated again with its settings.

// Writes into the state of the page of the tab shown (`page`, `tabpage.js`)
// what it keeps to be shown again (`enterPage`): the edit not committed yet
// (`pending`, with the step of undo or redo it goes to), the view and the
// selection (`keptView`), the lock and the axes set by hand, the legend's
// inactive levels, the table's drawer, the zones' history, and the result
// it keeps (`keptOf`). Its history of undo and redo is already the page's.
function keepPage() {
  const inFlight = plotState.plotting !== 0 && !plotState.plottingRestore;
  const edited = inFlight || builder.uncommitted() || plotState.waiting;
  Object.assign(page, {
    pending: edited ? captureSettings() : null,
    pendingIndex: inFlight ? (plotState.applying?.index ?? null) : null,
    view: keptView(),
    axisRanges: axisRanges.snapshot(),
    legend: legend.state(),
    table: table.place(),
    zoneHistory: builder.history,
    kept: edited ? null : keptOf(plotState, page.history, rangeExcludeOn),
  });
}

// Writes into the state of the Table tab shown (`page`, `tablePage`) what
// it keeps to be shown again (`enterTablePage`): its filter cards'
// settings, as the pane has them now, and the table's drawer.
function keepTablePage() {
  Object.assign(page, { filters: filterSettings(filterPane.snapshot()), table: table.place() });
}

// Whether the tab shown is the Table tab; never in a browser.
function onTableTab() {
  return graphTabs?.active.kind === "table";
}

// Keeps the state of the tab shown (`keepPage`, `keepTablePage`).
function keepShownTab() {
  if (onTableTab()) keepTablePage();
  else keepPage();
}

// Drops the figure of the tab left, with the requests in flight, its
// selection and its table: the next tab has none of them. The selection
// goes as a new plot drops it (`drawPlot`): plotly's box goes with the
// figure, which a relayout of its own would reach once purged.
function leaveFigure() {
  clearTimeout(resizeTimer);
  boxSelection.clear(false);
  plotState.applying = null;
  plotState.drawing = 0;
  plotState.serverAhead = false;
  plotState.movedWhilePlotting = false;
  statusLine.release();
  clearPlot();
  table.show(null);
}

// Shows the state of the page of a tab, `shown` (`keepPage`, `tabPage`),
// which becomes the page's (`page`): its history and zones' history, its
// lock and inactive levels, then its edit not committed as an edit by hand,
// or else its step of undo and redo, drawn again at its view and selection:
// from the result it kept (`keptOf`) when that is of the step shown and of
// the rows left out of the automatic ranges now; its table's drawer
// follows. The summaries of its filter cards load first
// (`FilterPane.prepare`). The settings of its step shown are committed
// first: a failed plot goes back to them (`plotFailed`), not to the tab
// left. Once applied, its edit, view and result kept are dropped: they mean
// nothing while it is shown (`keepPage` writes them again).
async function enterPage(shown) {
  page = shown;
  builder.setHistory(page.zoneHistory);
  axisRanges.restore(page.axisRanges);
  showFreeze();
  if (page.legend) legend.restoreState(page.legend);
  const index = page.history.index;
  const committed = withoutDeleted(index < 0 ? structuredClone(emptySettings) : committedOf(page));
  const pending = page.pending ? withoutDeleted(page.pending) : null;
  try {
    await filterPane.prepare(committed.filters);
    if (pending) await filterPane.prepare(pending.filters);
  } catch (error) {
    statusLine.error(error.message);
  }
  applyOthers(committed);
  builder.load(committed.zones);
  builder.commit();
  if (pending || index < 0) {
    applySettings(pending ?? committed, page.pendingIndex, page.view);
  } else {
    const kept = page.kept;
    plotState.keptToDraw = kept?.step === page.history.steps[index] && kept.rangeExclude === rangeExcludeOn ? kept : null;
    applyStep(page.history.target(index), page.view);
    plotState.keptToDraw = null;
  }
  table.putPlace(page.table, filters);
  Object.assign(page, { pending: null, pendingIndex: null, view: null, kept: null });
}

// Shows the state of the Table tab, `shown` (`keepTablePage`, `tablePage`),
// which becomes the page's (`page`): the empty graph with the tab's
// filters, without a figure, and the table of every row passing them over
// the whole builder, from its registration when it is of those filters
// (`SelectionTable.putPlace`). The summaries of its filter cards load
// first (`FilterPane.prepare`).
async function enterTablePage(shown) {
  page = shown;
  builder.setHistory(page.zoneHistory);
  const settings = withoutDeleted({ ...structuredClone(emptySettings), filters: structuredClone(page.filters) });
  try {
    await filterPane.prepare(settings.filters);
  } catch (error) {
    statusLine.error(error.message);
  }
  applyOthers(settings);
  builder.load(settings.zones);
  builder.commit();
  table.putPlace(page.table, filters);
}

// Shows the tab `tab` in place of the tab shown, whose state is kept
// unless `keepLeft` is false (it closed).
async function showTab(tab, keepLeft = true) {
  showingTab = true;
  try {
    if (keepLeft) keepShownTab();
    graphTabs.shown = tab.id;
    tabStrip.render();
    leaveFigure();
    setRequestTab(tab.id);
    // The server learns of the tab shown even when it asks for nothing (no
    // figure): a result of another tab whose data changes meanwhile is then
    // dropped once that tab is shown again.
    fetch(`/api/tabs/${tab.id}/show`, { method: "POST" }).catch((error) => console.error(error));
    // The Table tab has no drawing settings for the element icons to change.
    elementBar.setOff(tab.kind === "table");
    if (tab.kind === "table") await enterTablePage(tab.page);
    else await enterPage(tab.page);
  } finally {
    showingTab = false;
    showUndo();
  }
}

// Adds a tab of the empty graph at the end of the row, and shows it.
function addTab() {
  const tab = graphTabs.add(tabPage(structuredClone(emptySettings)));
  if (tab) showTab(tab);
}

// Adds a copy of the tab `id` right of it, and shows it: its drawing
// settings committed as the copy's first step, and its view. The tab shown
// is kept first, whichever tab is copied: the copy is shown in its place.
function duplicateTab(id) {
  keepShownTab();
  const source = graphTabs.get(id);
  const settings = committedOf(source.page);
  if (settings === null) return;
  const tab = graphTabs.duplicate(id, tabPage(settings, source.page));
  if (tab) showTab(tab, false);
}

// Closes the tab `id`, whose results the server drops; the tab shown after
// it, if it was shown, is drawn.
function closeTab(id) {
  const shown = id === graphTabs.shown;
  const next = graphTabs.close(id);
  if (next === null) return;
  fetch(`/api/tabs/${id}`, { method: "DELETE" }).catch((error) => console.error(error));
  if (shown) showTab(next, false);
  else tabStrip.render();
}

// Opens a file of the drawing settings of the data shown (the window's
// `pick_open`, `{settings, columns, flags, name, path, file}`) in a new tab
// at the end of the row, which is shown, named after the file and keeping
// it as its file. The flag columns of the file the data lacks are made
// first (`flagInitialDraw`), for every tab, and those made are no longer
// ones removed on this page (`forgetDeleted`, as `flagCreated`): a flag
// removed and made again by the file is applied; the settings the data lacks,
// or holds with another kind, are taken out with a warning (`reconcile`);
// the rest is applied as an edit by hand, whose result is the tab's first
// step (`editedPage`). At the limit of the tabs it does not open.
async function openDrawTab(opened) {
  const full = `Close a tab first to open "${opened.file}".`;
  if (!graphTabs.canAdd) {
    toasts.show(full);
    return;
  }
  let checked;
  try {
    if (opened.flags.length) {
      const refused = new Set((await flagInitialDraw(opened.flags)).map((flag) => flag.name));
      for (const { name } of opened.flags) if (!refused.has(name)) await forgetDeleted(name);
    }
    checked = reconcile(opened.settings, opened.columns, await columnKinds(referencedColumns(opened.settings)));
  } catch (error) {
    console.error(error);
    statusLine.error(`Could not apply the drawing settings (${error.message})`);
    return;
  }
  if (checked.dropped.length) toasts.show(droppedText(checked.dropped));
  const tab = graphTabs.add(editedPage(checked.settings), opened.name, opened.path);
  if (tab) await showTab(tab);
  else toasts.show(full);
}

// `Apply filters to all tabs` of the filter pane's ⋮ menu: the filters of
// the tab shown (a graph tab's committed, the Table tab's cards) replace
// those of every other tab: a graph tab's as a step of its undo and redo
// (and in its edit not committed), each aggregated once it is shown; the
// Table tab's alone (`replaceFilters`).
function filtersToAllTabs() {
  const entries = shownSettings().filters;
  const others = graphTabs.list.filter((tab) => tab.id !== graphTabs.shown);
  for (const tab of others) replaceFilters(tab.page, entries);
  toasts.show(`Applied the filters to ${counted(others.length, "tab")}`, "success");
}

// Plots the graph again for the "Show null rows" of `role` just toggled: its
// levels change. As keeping the levels the filter leaves out, a plot that
// fails turns the setting back, unless it was toggled again meanwhile: the
// rollback of the graph does (`PlotOptions.saved`), and so does this when
// nothing was rolled back. The drawn figure, legend, selection and ranges
// stay (`plotFailed`). Without a graph to plot, the setting is committed for
// the next plot to take.
async function plotNullRows(role) {
  if (!plotState.plottedEncoding) {
    builder.commit();
    record(captureSettings());
    return;
  }
  const toggled = options.showNullRows[role];
  if ((await plot(plotState.plottedEncoding)) === "refused" && options.showNullRows[role] === toggled) {
    options.showNullRows[role] = !toggled;
    if (role === "wrap") setWrapNullRows(!toggled);
  }
}
// A right click on the Wrap zone while it holds a column opens the form of
// the number to a row; a new number plots the graph again. Its "Show null
// rows" plots the graph again at once, as that of the other zones' menu.
document.querySelector('#builder .zone[data-role="wrap"]').addEventListener("contextmenu", (event) => {
  event.preventDefault();
  closeWrapMenu();
  if (!builder.placed("wrap").length) return;
  openWrapMenu(
    event,
    options.wrapCols,
    options.wrapAuto,
    (cols) => {
      if (cols === options.wrapCols) return;
      options.wrapCols = cols;
      if (plotState.plottedEncoding?.wrap) {
        plot(plotState.plottedEncoding);
      } else {
        // Not drawn (the column stashed, or no figure): the number goes to
        // the committed state too, so that a later failed plot's rollback
        // keeps it (`Builder.rollback`).
        const { committed } = builder;
        if (committed.related) builder.commit({ ...committed, related: { ...committed.related, wrapCols: cols } });
        record(captureSettings());
      }
    },
    {
      stashed: builder.isStashed("wrap"),
      onStash: () => builder.toggleStash("wrap"),
      showNullRows: options.showNullRows.wrap,
      onNullRows: (checked) => {
        options.showNullRows.wrap = checked;
        plotNullRows("wrap");
      },
    },
  );
});
// A changed "Show null rows" (`plotNullRows`), or keeping the levels the
// filter leaves out, plots the graph again: its levels change. A plot that
// fails turns the setting back (`plotFailed` keeps the drawn figure);
// without a graph to plot, the next plot takes it.
attachZoneMenu(builderRoot, {
  hasColumn: (role) => builder.placed(role).length > 0,
  isStashed: (role) => builder.isStashed(role),
  toggleStash: (role) => builder.toggleStash(role),
  showNullRows: options.showNullRows,
  onNullRows: plotNullRows,
  categorical: (role) => {
    const [column] = builder.placed(role);
    return column !== undefined && !builder.numeric.get(column);
  },
  keepLevels: (role) => options.keepLevels[role],
  onKeepLevels: async (role) => {
    const before = options.keepLevels[role];
    options.keepLevels[role] = !before;
    if (!plotState.plottedEncoding) {
      builder.commit();
      record(captureSettings());
      return;
    }
    const toggled = options.keepLevels[role];
    if ((await plot(plotState.plottedEncoding)) === "refused" && options.keepLevels[role] === toggled) {
      options.keepLevels[role] = before;
    }
  },
});
elementBar = new ElementBar(
  document.getElementById("elements"),
  (elements) => builder.setElements(elements),
  (event) => openSmoothMenu(event, options.smoothing, setSmoothing),
  (event) => {
    if (plotState.current) openShapeMenu(event, SIZE_HEADING, options.sharedSize(plotState.current), setShapeSize);
  },
  (event) => {
    if (!plotState.current) return;
    openShapeMenu(event, LINE_HEADING, plotState.current.line_width, setLineWidth, {
      sizes: LINE_WIDTHS,
      choices: {
        heading: AGGREGATION_HEADING,
        items: LINE_AGGREGATIONS,
        current: plotState.current.line_aggregation,
        onPick: setLineAggregation,
      },
    });
  },
  (event) =>
    openHistMenu(
      event,
      options.histogram,
      setHistogram,
      elementBar.histOnly,
      hasNumericX(builder.drawn(), builder.numeric),
    ),
  (event) => openBarMenu(event, options.bar, drawsBarsOnly(builder.drawn()), setBar),
);
elementBar.setSmoothText(smoothingText(options.smoothing));
elementBar.setHistogram(options.histogram);
elementBar.setBar(options.bar);
// The file of the drawing settings the window's chooser opened with the
// input (docs/spec/ui-state.md, "描画設定のファイル"), or null.
let initialDraw = null;
try {
  const response = await fetch("/api/initial-draw");
  if (response.ok) initialDraw = await response.json();
} catch (error) {
  console.error(error);
}
// The empty graph with its element icons is the first committed state,
// and the first step of undo and redo; with the drawing settings of a
// file, their result is that step instead (`applyInitialDraw`).
builder.commit();
emptySettings = captureSettings();
if (!initialDraw) record(captureSettings());
attachUndoKeys(undo, redo);
// The buttons of undo and redo and of the favorites are in the window's
// title bar; a browser has none, and neither favorites nor the file of the
// drawing settings, which the window's menu saves (Issue #521).
const titlebarMenu = document.querySelector("#titlebar .titlebar-menu");
if (titlebarMenu) {
  undoControls = undoButtons(titlebarMenu, undo, redo);
  favoritesMenu = new FavoritesMenu({
    favorites,
    // As saved: a step applied without the flag columns removed shows without them.
    shown: () => (page.history.index < 0 ? null : favoriteSettings()),
    canSave: () => plotState.current !== null && Boolean(gd._fullLayout) && plotState.plotting === 0,
    capture: () => {
      let image = null;
      try {
        image = thumbnail(captureScene({ gd, meta: plotState.current, layers, legend }), window.devicePixelRatio || 1).canvas;
      } catch (error) {
        console.error(error);
      }
      return { settings: favoriteSettings(), thumbnail: image };
    },
    // A favorite recalled while a plot is in flight replaces it, as an edit
    // by hand does: the newer request supersedes the older.
    apply: applyFavorite,
    // The Table tab has no drawing settings to save or replace.
    blocked: () => !converting.hidden || onTableTab(),
  });
  favoritesMenu.placeAfter(undoControls.redo);
  graphTabs = new GraphTabs(null, tablePage(), page);
  setRequestTab(graphTabs.shown);
  tabStrip = new TabStrip(document.querySelector("#titlebar .titlebar-tabs"), graphTabs, {
    show: (id) => showTab(graphTabs.get(id)),
    add: addTab,
    duplicate: duplicateTab,
    close: closeTab,
    blocked: () => showingTab || !converting.hidden,
  }, builderRoot);
  filterPane.tabsAction = {
    // The Table tab is always another tab to apply to.
    enabled: () => !showingTab && converting.hidden && (onTableTab() || page.history.index >= 0),
    apply: filtersToAllTabs,
  };
  // No tab is added until the limit comes; without the settings, one tab.
  pageSettings.then((settings) => {
    graphTabs.max = settings?.max_tabs ?? 1;
    tabStrip.render();
  });
  // The first tab's file is the one the input opened with, if any.
  const first = graphTabs.active;
  window.ddvizOpenedDrawFile?.().then(
    (path) => {
      first.file = path ?? null;
    },
    (error) => console.error(error),
  );
}
showUndo();
// The overlay of a conversion turns the buttons and keys off while shown.
new MutationObserver(showUndo).observe(converting, { attributes: true, attributeFilter: ["hidden"] });
// The chips of X and Y follow the drawn axes, and their zones' sizes.
builder.setAxes(drawnAxes);
const axisZones = builderRoot.querySelectorAll(':scope > .zone[data-role="x"], :scope > .zone[data-role="y"]');
const zoneObserver = new ResizeObserver(() => builder.layout());
for (const zone of axisZones) zoneObserver.observe(zone);
// A right click on a listed column opens its menu of the roles and the
// filter pane to place it on; on the Table tab, whose graph the table
// covers, the filter pane alone. The joined columns are marked with the
// joined table's name. While the table is maximized, a click on a listed column
// jumps the table to it (Issue #509).
const columnList = attachColumnList(
  document.getElementById("columns"),
  (event, column) => openColumnMenu(event, column, builder, filterPane, flagActions, onTableTab() ? TABLE_TAB : null),
  () => joinLabel,
  (name) => table.jumpTo(name),
);
table.onJumpable = () => columnList.setJumpable(table.jumpable());
// Load starts on the table of every row, over the whole builder (Issue
// #629): the window on its Table tab, a browser with the table's drawer
// maximized. A file of the drawing settings starts on its graph instead.
// After `onJumpable`: the column list jumps the table from the start.
if (!initialDraw) {
  if (graphTabs) showTab(graphTabs.get(TABLE_ID));
  else table.startAll(filters);
}
// The Preferences dialog of the title bar (`titlebar.js`) calls this after a
// save, with the values now in effect and the keys changed: the opacity of
// the inactive series redraws the images drawn, without aggregating again,
// the column list searches again as it is, and the limit of the color bins
// and the DPI of the image copy are taken for the next ones; the server reads the other
// settings at its next task (docs/spec/ui-state.md, "Preferences"). It rejects when
// the page could not follow, which the dialog tells apart from a failed save.
window.ddvizApplySettings = async (values, changed) => {
  for (const key of changed) appliedSettings.add(key);
  if (changed.includes("plot.legend.inactive_opacity")) {
    const opacity = values["plot.legend.inactive_opacity"];
    // At 0 the inactive series are not found by the hover: what it shows
    // or looks up now may be of a series that turned invisible or visible.
    if (opacity === 0 || legend.inactiveOpacity === 0) hideHover();
    legend.inactiveOpacity = opacity;
    layers.draw();
  }
  // The next bins entered and image copied take the new limit and DPI; the
  // bins and graph shown stay as they are.
  if (changed.includes("plot.max_levels")) maxLevels = values["plot.max_levels"];
  if (changed.includes("plot.image_copy.dpi")) imageCopyDpi = values["plot.image_copy.dpi"];
  if (changed.includes("columns.max_listed")) await columnList.refresh();
};
await columnList.loaded;
attachJoinKey();
// The join of a file of the drawing settings waits for it
// (`joinInitialDraw`): its answer, read before the join, must not come after.
const sourceRead = readSource().then((found) => {
  if (found === null) return;
  showCasts(document.getElementById("casts"), found);
  // Already joined (the page loaded again): mark the columns.
  if (found.join !== null) columnList.refresh().catch((error) => statusLine.error(error.message));
});
if (initialDraw) await applyInitialDraw(initialDraw);
