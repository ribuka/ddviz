// The menu of the bar charts, opened by a right click on their element icon
// (elements.js): what the bars show of the Y values of each group, their
// mean, median, sum or number of rows. The server aggregates them
// (`ddviz.server.plotoptions.parse_bar`, `ddviz.compute.barstats`); one
// setting for the whole page, not by column.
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
export const DEFAULT_BAR = { stat: "mean" };

const popup = new Popup();

// Returns the name of a statistic of the bars ("mean" → "Mean").
export function statName(stat) {
  return STATS.find(([key]) => key === stat)[1];
}

// Returns what a bar of `stat` shows of the column `column`, as its hover
// and the y axis of a copied image of bars alone name it: "Mean(price)".
export function statOf(stat, column) {
  return `${statName(stat)}(${column})`;
}

// Opens the menu at a right click. `bar` is the current setting ({stat});
// `onPick` gets the setting picked, only when it changes.
export function openBarMenu(event, bar, onPick) {
  const menu = document.createElement("div");
  menu.className = "scale-menu";
  menu.append(menuHeading("Statistic"));
  for (const [stat, name] of STATS) {
    const pick = () => {
      popup.close();
      if (stat !== bar.stat) onPick({ ...bar, stat });
    };
    menu.append(menuItem(name, pick, { checked: bar.stat === stat }));
  }
  popup.open(menu, event);
}
