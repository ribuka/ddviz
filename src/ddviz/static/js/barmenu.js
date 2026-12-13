// The menu of the bar charts, opened by a right click on their element icon
// (elements.js): what the bars show of the Y values of each group, their
// mean, median, sum or number of rows, how the bars of the series of a
// level are placed: side by side, stacked, or stacked to 100 %, the
// error bars of the bars of the mean side by side, and whether the bars
// have value labels. The server aggregates them
// (`ddviz.server.plotoptions.parse_bar`, `ddviz.compute.barstats`); the
// page alone draws the value labels (barchart.js). One setting for the
// whole page, not by column.
import { menuHeading, menuItem, Popup } from "./popup.js";

// The statistics of the bars (`ddviz.shared.scatter.BAR_STATS`) and their
// names, those of the lines' "Rows of the same X" (shapemenu.js) for the
// mean and the median.
export const STATS = [
  ["mean", "Mean"],
  ["median", "Median"],
  ["sum", "Sum"],
  ["count", "Count"],
];
// How the bars of the series of a level are placed
// (`ddviz.shared.scatter.BAR_POSITIONS`) and their names, those of the
// histograms' "Bars of the levels" (histmenu.js).
export const POSITIONS = [
  ["dodge", "Side by side"],
  ["stack", "Stacked"],
  ["fill", "Proportion"],
];
// The statistics whose bars stack (`ddviz.shared.scatter.BAR_STACKABLE`):
// the sum over the series of a mean or a median means nothing.
export const STACKABLE = new Set(["sum", "count"]);
// What the error bars of the bars of the mean span
// (`ddviz.shared.scatter.BAR_ERRORS`) and their names.
export const ERRORS = [
  ["none", "None"],
  ["se", "Standard error"],
  ["sd", "Standard deviation"],
  ["ci95", "95% confidence interval"],
];
// Whether the bars have value labels, and the names of the two.
export const LABELS = [
  [false, "None"],
  [true, "Show"],
];
export const DEFAULT_BAR = { stat: "mean", position: "dodge", error: "none", labels: false };

// Why a placement cannot be picked, as the title of its item.
const UNSTACKABLE = "Only with Sum or Count";
const NOT_BARS_ONLY = "Only when the figure draws bar charts alone";
// Why an error bar cannot be picked, as the title of its item.
const NO_ERROR_BARS = "Only with Mean side by side";

const popup = new Popup();

// Returns the name of a statistic of the bars ("mean" → "Mean").
export function statName(stat) {
  return STATS.find(([key]) => key === stat)[1];
}

// Returns the name of a placement of the bars ("stack" → "Stacked").
export function positionName(position) {
  return POSITIONS.find(([key]) => key === position)[1];
}

// Returns the name of what the error bars span ("ci95" → "95% confidence
// interval").
export function errorName(error) {
  return ERRORS.find(([key]) => key === error)[1];
}

// Returns what a bar of `stat` shows of the column `column`, as its hover
// and the y axis of a copied image of bars alone name it: "Mean(price)".
export function statOf(stat, column) {
  return `${statName(stat)}(${column})`;
}

// Returns the setting `bar` ({stat, position, error}) with the statistic
// `stat`: a statistic that does not stack puts the bars side by side, and
// they stay so when a stackable one comes back. Error bars are drawn only
// about the mean side by side (`withErrors`).
export function withStat(bar, stat) {
  return withErrors({ ...bar, stat, position: STACKABLE.has(stat) ? bar.position : "dodge" });
}

// Returns the setting `bar` with the placement `position` (`withErrors`).
export function withPosition(bar, position) {
  return withErrors({ ...bar, position });
}

// Whether the bars of the setting `bar` can have error bars: those of the
// mean side by side.
export function errorsAllowed(bar) {
  return bar.stat === "mean" && bar.position === "dodge";
}

// Returns the setting `bar` with no error bars where it can have none
// (`errorsAllowed`); they stay none when it can again. Returns `bar` itself
// when it is kept.
function withErrors(bar) {
  return bar.error !== "none" && !errorsAllowed(bar) ? { ...bar, error: "none" } : bar;
}

// Returns the setting `bar` as the graph lets it be: bars stacked to 100 %
// are stacked only when the figure no longer draws bar charts alone
// (`barsOnly`, graph.js), the axis of the shares being of no other element,
// and stay so when it does again. Returns `bar` itself when it is kept.
export function followBarsOnly(bar, barsOnly) {
  return bar.position === "fill" && !barsOnly ? { ...bar, position: "stack" } : bar;
}

// Returns why the placement `position` cannot be picked with the setting
// `bar` in a figure that draws bar charts alone or not (`barsOnly`), or null
// when it can.
export function positionBlocked(bar, position, barsOnly) {
  if (position === "dodge") return null;
  if (!STACKABLE.has(bar.stat)) return UNSTACKABLE;
  if (position === "fill" && !barsOnly) return NOT_BARS_ONLY;
  return null;
}

// Returns whether the settings `a` and `b` of the bars ask the server for
// the same bars: the value labels aside, which the page alone draws.
export function sameBars(a, b) {
  return a.stat === b.stat && a.position === b.position && a.error === b.error;
}

// Opens the menu at a right click. `bar` is the current setting ({stat,
// position, error, labels}) and `barsOnly` whether the figure draws bar charts alone
// (`barsOnly`, graph.js); `onPick` gets the setting picked, only when it
// changes.
export function openBarMenu(event, bar, barsOnly, onPick) {
  popup.open(barMenu(bar, barsOnly, onPick), event);
}

// Returns the menu of `openBarMenu`.
export function barMenu(bar, barsOnly, onPick) {
  const menu = document.createElement("div");
  menu.className = "scale-menu";
  const pick = (picked) => {
    popup.close();
    if (!sameBars(picked, bar) || picked.labels !== bar.labels) onPick(picked);
  };
  menu.append(menuHeading("Statistic"));
  for (const [stat, name] of STATS) {
    menu.append(menuItem(name, () => pick(withStat(bar, stat)), { checked: bar.stat === stat }));
  }
  menu.append(menuHeading("Bars of the series"));
  for (const [position, name] of POSITIONS) {
    const blocked = positionBlocked(bar, position, barsOnly);
    menu.append(
      menuItem(name, () => pick(withPosition(bar, position)), {
        checked: bar.position === position,
        disabled: blocked !== null,
        title: blocked,
      }),
    );
  }
  menu.append(menuHeading("Error bars"));
  const errorsBlocked = errorsAllowed(bar) ? null : NO_ERROR_BARS;
  for (const [error, name] of ERRORS) {
    const blocked = error === "none" ? null : errorsBlocked;
    menu.append(
      menuItem(name, () => pick({ ...bar, error }), {
        checked: bar.error === error,
        disabled: blocked !== null,
        title: blocked,
      }),
    );
  }
  menu.append(menuHeading("Value labels"));
  for (const [labels, name] of LABELS) {
    menu.append(menuItem(name, () => pick({ ...bar, labels }), { checked: bar.labels === labels }));
  }
  return menu;
}
