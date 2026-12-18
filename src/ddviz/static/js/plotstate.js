// The state of the figure drawn on the page (docs/spec/development.md,
// "描画の状態"): the results drawn, the plots and views in flight, and what a
// failed plot goes back to. Only the graph tab shown has a figure
// (docs/spec/ui-state.md, "グラフのタブ"). Pure: the page (app.js) reads and
// writes its fields.

// Returns the state of a page with no figure and nothing in flight:
// - `overview`: the overview (whole data range) as the server sent it,
//   `{figure, meta, size, bitmaps}`, with the size it was aggregated for and
//   its decoded images, kept to go back to without a worker; `current` the
//   meta of the result whose images are drawn.
// - `autoMeta`: the meta of the result drawn last, whose automatic ranges
//   (`x_auto`, `y_auto`) are those of its filter and rows left out of them
//   (`resultRowsKey`). An old overview standing in for another filter is no
//   such result.
// - `drawnKey`: the drawn figure without its axis ranges and the ticks of
//   its categorical axes, which follow the ranges (`bandticks.js`). A result
//   of the same plot and size has the same figure, and then only its images
//   and ranges change: plotly redraws the axes of 100 panels in about 0.4s,
//   even for `react`.
// - `plottedEncoding`: the graph last plotted, to plot again with other
//   settings.
// - `plotting`: the generation of the plot request in flight, or 0. A new
//   size waits for it: a request for the old plot would kill its aggregation
//   (or its conversion).
// - `plottingRestore`: whether the plot in flight plots the committed graph
//   again (`plot`'s `restoring`); `drawing` the generation of the plot whose
//   result is being drawn (`drawPlot`), or 0: undo cancels neither (`undo`).
// - `applying`: the settings being applied (`applySettings`): `{index,
//   generation, move}` of their plot, where `index` is the step of undo or
//   redo (null for a favorite recalled) and `move` says whether its result
//   moves to the step (`record`); or null.
// - `serverAhead`: whether the server may hold a result that the page did
//   not draw: a plot whose answer was lost, or that failed after the server
//   replaced its results (its images did not come, or it could not be
//   drawn). A failure then plots the committed graph again, back at the drawn
//   view and selection, so that the server's results are those drawn.
// - `movedWhilePlotting`: whether the axes were zoomed or panned while a plot
//   was in flight: no view is asked for meanwhile, so a failed plot asks for
//   it (`resumeShown`).
// - `keptToDraw`: the result kept by the graph tab being shown (`enterPage`),
//   which its plot draws instead of asking for it (`plot`), or null.
// - `requested`: the ranges of the latest view request, so that the same
//   view is not asked twice.
// - `requestedSize`, `shownSize`: the size of the plot area that the latest
//   request was made for, and that the drawn result was aggregated for, with
//   the left margin (`stageSize`).
// - `waiting`: whether the page waits for a result of a view or a new size
//   (`setPending`).
export function newPlotState() {
  return {
    overview: null,
    current: null,
    autoMeta: null,
    drawnKey: null,
    plottedEncoding: null,
    plotting: 0,
    plottingRestore: false,
    drawing: 0,
    applying: null,
    serverAhead: false,
    movedWhilePlotting: false,
    keptToDraw: null,
    requested: { x: [], y: [] },
    requestedSize: null,
    shownSize: null,
    waiting: false,
  };
}

// Returns what the tab shown keeps of its figure while another tab is shown,
// to draw it again without a worker: the overview drawn of `state` (its
// figure, meta and size), with the step shown of `history` (its
// `SettingsHistory`) and `rangeExclude`, the rows left out of the automatic
// ranges it was drawn for. The server keeps its results, which its images
// and its view are read from again. Null while the figure is not settled: no
// figure, a plot or a view in flight, a result of the server not drawn
// (`serverAhead`), or no step.
export function keptOf(state, history, rangeExclude) {
  if (!state.overview || state.plotting !== 0 || state.waiting || state.serverAhead || history.index < 0) return null;
  const { figure, meta, size } = state.overview;
  return { step: history.steps[history.index], rangeExclude, figure, meta, size };
}
