// The menu of the bar charts, opened by a right click on their element icon
// (elements.js): what the bars show of the Y values of each group, their
// mean, median, sum or number of rows, and how the bars of the series of a
// level are placed: side by side, stacked, or stacked to 100 %. The server
// aggregates them (`ddviz.server.plotoptions.parse_bar`,
// `ddviz.compute.barstats`); one setting for the whole page, not by column.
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
export const DEFAULT_BAR = { stat: "mean", position: "dodge" };

// Why a placement cannot be picked, as the title of its item.
const UNSTACKABLE = "Only with Sum or Count";
const NOT_BARS_ONLY = "Only when the figure draws bar charts alone";

const popup = new Popup();

// Returns the name of a statistic of the bars ("mean" → "Mean").
export function statName(stat) {
  return STATS.find(([key]) => key === stat)[1];
}

// Returns the name of a placement of the bars ("stack" → "Stacked").
export function positionName(position) {
  return POSITIONS.find(([key]) => key === position)[1];
}

// Returns what a bar of `stat` shows of the column `column`, as its hover
// and the y axis of a copied image of bars alone name it: "Mean(price)".
export function statOf(stat, column) {
  return `${statName(stat)}(${column})`;
}

// Returns the setting `bar` ({stat, position}) with the statistic `stat`:
// a statistic that does not stack puts the bars side by side, and they stay
// so when a stackable one comes back.
export function withStat(bar, stat) {
  return { stat, position: STACKABLE.has(stat) ? bar.position : "dodge" };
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

// Opens the menu at a right click. `bar` is the current setting ({stat,
// position}) and `barsOnly` whether the figure draws bar charts alone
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
    if (picked.stat !== bar.stat || picked.position !== bar.position) onPick(picked);
  };
  menu.append(menuHeading("Statistic"));
  for (const [stat, name] of STATS) {
    menu.append(menuItem(name, () => pick(withStat(bar, stat)), { checked: bar.stat === stat }));
  }
  menu.append(menuHeading("Bars of the series"));
  for (const [position, name] of POSITIONS) {
    const blocked = positionBlocked(bar, position, barsOnly);
    menu.append(
      menuItem(name, () => pick({ ...bar, position }), {
        checked: bar.position === position,
        disabled: blocked !== null,
        title: blocked,
      }),
    );
  }
  return menu;
}
