// The menu of the histograms behind the points, opened by a right click on
// their element icon (elements.js): in a figure of X alone, the kind drawn
// (the histograms, or their ECDF: ecdf.js) and how the levels' bars are put
// together (`multiple`, hist.js); else the axis counted and what lies in
// front (the points, or the bars over the points: layers.js); the number of
// bins (typed, from `HIST_BINS_MIN` to `HIST_BINS_MAX`, as the number of a
// numeric color's intervals in scalemenu.js) and the height of the bars, the
// share of the rows of the panel and color level or of the panel, or their
// count. The axis, the bins and the kind are counted by the server
// (`ddviz.server.plotoptions.parse_histogram`); the front, the way the bars
// are put together and the height are the page's alone (hist.js).
import { counted } from "./plural.js";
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
// The heights of the bars and their names.
export const STATS = [
  ["ratio", "ratio"],
  ["ratio_panel", "ratio (panel)"],
  ["count", "count"],
];
// The kinds a figure of X alone draws (`ddviz.shared.scatter.HIST_KINDS`)
// and their names.
export const KINDS = [
  ["hist", "Histogram"],
  ["ecdf", "ECDF"],
];
// The ways a figure of X alone puts the levels' bars of a bin together
// (`histBars`, hist.js) and their names.
export const MULTIPLES = [
  ["layer", "Layered"],
  ["stack", "Stacked"],
  ["dodge", "Side by side"],
  ["fill", "Proportion"],
];
// What lies in front, the points or the bars, and their names.
export const FRONTS = [
  ["points", "Points"],
  ["hist", "Histogram"],
];
export const DEFAULT_HISTOGRAM = {
  axis: "x",
  bins: 10,
  stat: "ratio",
  front: "points",
  kind: "hist",
  multiple: "layer",
};
export const BINS_ERROR = `Enter an integer from ${HIST_BINS_MIN} to ${HIST_BINS_MAX}`;

const popup = new Popup();

// Returns the name of `key` in `items` ([key, name] pairs).
function nameOf(items, key) {
  return items.find(([item]) => item === key)[1];
}

// Returns the text of a histogram's settings ({axis, bins, stat, front,
// kind, multiple}), as the icon's title shows them: "X, 10 bins, ratio",
// ending in ", bars in front" with the bars in front. A figure of X alone
// (`histOnly`), which counts X and draws no point whatever is set, shows no
// axis nor front, but the way its bars are put together but layered, and no
// height for bars filled to 100 %: "10 bins, Stacked, ratio (panel)",
// "10 bins, Proportion"; its ECDF shows no bins: "ECDF, count".
export function histogramText(histogram, histOnly = false) {
  const stat = nameOf(STATS, histogram.stat);
  if (!histOnly) {
    const front = histogram.front === "hist" ? ", bars in front" : "";
    return `${nameOf(AXES, histogram.axis)}, ${counted(histogram.bins, "bin")}, ${stat}${front}`;
  }
  if (histogram.kind === "ecdf") return `ECDF, ${stat}`;
  const { multiple } = histogram;
  const parts = [counted(histogram.bins, "bin")];
  if (multiple !== "layer") parts.push(nameOf(MULTIPLES, multiple));
  if (multiple !== "fill") parts.push(stat);
  return parts.join(", ");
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

// Returns the field of the number of bins of `histogram`, which `pick`s
// the number applied.
function binsForm(histogram, pick) {
  return integerForm({
    id: "hist-bins-input",
    label: "Bins",
    value: histogram.bins,
    parse: parseHistBins,
    error: BINS_ERROR,
    note: null,
    onApply: (bins) => pick({ bins }),
  });
}

// Opens the menu at a right click. `histogram` is the current one
// ({axis, bins, stat, front, kind, multiple}); `onPick` gets the histogram
// picked, only when it changes. A figure of X alone (`histOnly`) has no axis
// nor front to pick (it counts X and draws no point) but the kind drawn and
// the way its bars are put together; the ECDF only with a numeric x column
// (`numericX`), drawn as the histograms of a categorical one, whatever is
// set (`ddviz.server.plan.scatter_spec`). An ECDF has no way to put bars
// together nor bins to pick, and bars filled to 100 % no height.
export function openHistMenu(event, histogram, onPick, histOnly = false, numericX = true) {
  const menu = document.createElement("div");
  menu.className = "scale-menu";
  const pick = (changes) => {
    popup.close();
    const next = { ...histogram, ...changes };
    if (Object.keys(changes).some((key) => next[key] !== histogram[key])) onPick(next);
  };
  const heading = (text) => menu.append(menuHeading(text));
  const items = (text, list, key, disabled = () => false) => {
    heading(text);
    for (const [value, name] of list) {
      const options = { checked: histogram[key] === value, disabled: disabled(value) };
      menu.append(menuItem(name, () => pick({ [key]: value }), options));
    }
  };
  const ecdf = histOnly && numericX && histogram.kind === "ecdf";
  if (histOnly) {
    items("Plot kind", KINDS, "kind", (kind) => kind === "ecdf" && !numericX);
    if (!ecdf) items("Bars of the levels", MULTIPLES, "multiple");
  } else {
    items("Histogram axis", AXES, "axis");
    items("In front", FRONTS, "front");
  }
  if (!ecdf) {
    heading("Number of bins");
    menu.append(binsForm(histogram, pick));
  }
  if (ecdf || !histOnly || histogram.multiple !== "fill") items("Height", STATS, "stat");
  popup.open(menu, event);
}
