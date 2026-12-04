// The menu of the histograms behind the points, opened by a right click on
// their element icon (elements.js): the axis counted, what lies in front
// (the points, or the bars over the points: layers.js), the number of bins
// (typed, from `HIST_BINS_MIN` to `HIST_BINS_MAX`, as the number of a numeric
// color's intervals in scalemenu.js) and the height of the bars, the share of
// the rows of the panel and color level or their count. The axis and the bins
// are counted by the server (`ddviz.server.plotoptions.parse_histogram`); the
// front and the height are the page's alone (hist.js).
import { integerForm, menuHeading, menuItem, Popup } from "./popup.js";

// The fewest and the most bins (`ddviz.shared.scatter.HIST_BINS_MIN`,
// `HIST_BINS_MAX`).
export const HIST_BINS_MIN = 2;
export const HIST_BINS_MAX = 1000;
// The axes counted (`ddviz.shared.scatter.HIST_AXES`) and their names.
export const AXES = [
  ["x", "X"],
  ["y", "Y"],
];
// The heights of the bars.
export const STATS = ["ratio", "count"];
// What lies in front, the points or the bars, and their names.
export const FRONTS = [
  ["points", "点"],
  ["hist", "ヒストグラム"],
];
export const DEFAULT_HISTOGRAM = { axis: "x", bins: 10, stat: "ratio", front: "points" };
export const BINS_ERROR = `${HIST_BINS_MIN} 以上 ${HIST_BINS_MAX} 以下の整数を入力してください`;

const popup = new Popup();

// Returns the text of a histogram's settings ({axis, bins, stat, front}), as
// the icon's title shows them: "X、10 ビン、ratio", ending in "、前面" with
// the bars in front; without the axis and the front in a figure of X alone
// (`histOnly`), which counts X and draws no point whatever is set:
// "10 ビン、ratio".
export function histogramText(histogram, histOnly = false) {
  const rest = `${histogram.bins} ビン、${histogram.stat}`;
  if (histOnly) return rest;
  const axis = AXES.find(([key]) => key === histogram.axis)[1];
  const front = histogram.front === "hist" ? "、前面" : "";
  return `${axis}、${rest}${front}`;
}

// Returns the number of bins of a text, or null when it is not an integer
// from `HIST_BINS_MIN` to `HIST_BINS_MAX`: ASCII digits only (leading zeros
// allowed) between blanks, so no sign, decimal point or exponent.
export function parseHistBins(text) {
  const digits = text.trim();
  if (!/^[0-9]+$/.test(digits)) return null;
  const n = Number(digits);
  return n >= HIST_BINS_MIN && n <= HIST_BINS_MAX ? n : null;
}

// Opens the menu at a right click. `histogram` is the current one
// ({axis, bins, stat, front}); `onPick` gets the histogram picked, only when
// it changes. A figure of X alone (`histOnly`) has no axis nor front to pick:
// it counts X and draws no point.
export function openHistMenu(event, histogram, onPick, histOnly = false) {
  const menu = document.createElement("div");
  menu.className = "scale-menu";
  const pick = (changes) => {
    popup.close();
    const next = { ...histogram, ...changes };
    if (Object.keys(changes).some((key) => next[key] !== histogram[key])) onPick(next);
  };
  const heading = (text) => menu.append(menuHeading(text));
  if (!histOnly) {
    heading("ヒストグラムの軸");
    for (const [axis, text] of AXES) {
      menu.append(menuItem(text, () => pick({ axis }), { checked: histogram.axis === axis }));
    }
    heading("前面");
    for (const [front, text] of FRONTS) {
      menu.append(menuItem(text, () => pick({ front }), { checked: histogram.front === front }));
    }
  }
  heading("ビンの数");
  menu.append(
    integerForm({
      id: "hist-bins-input",
      label: "ビン",
      value: histogram.bins,
      parse: parseHistBins,
      error: BINS_ERROR,
      note: null,
      onApply: (bins) => pick({ bins }),
    }),
  );
  heading("高さ");
  for (const stat of STATS) {
    menu.append(menuItem(stat, () => pick({ stat }), { checked: histogram.stat === stat }));
  }
  popup.open(menu, event);
}
