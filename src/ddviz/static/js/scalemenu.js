// The menu of a numeric color column's scale, opened by a right click on its
// color bar or legend title: draw it as a gradient or cut it into intervals
// (by the width of the values or by the number of rows), pick the color set,
// and reverse the scale's direction. It also has the size of the points
// (shapemenu.js): a gradient's legend has no markers, and the markers of the
// intervals open this menu. The number of intervals is typed, an integer from
// 2 to `plot.max_levels`; it is a draft until Enter or the apply button, and
// closing the menu any other way drops it (as wrapmenu.js).
import { COLOR_SETS, scale } from "./colorscale.js";
import { integerForm, menuHeading, menuItem, Popup } from "./popup.js";
import { SIZE_HEADING, SIZES } from "./shapemenu.js";

// The fewest intervals (`ddviz.server.plotoptions.COLOR_BINS_MIN`).
export const COLOR_BINS_MIN = 2;
export const NO_LIMIT_NOTE = "Could not get the most intervals allowed";
export const LOW_LIMIT_NOTE = "Set plot.max_levels to 2 or more to split into intervals";
const BY = [
  ["values", "Equal value widths"],
  ["rows", "Equal row counts"],
];

// How to cut, kept while a gradient is drawn so that a count picked later
// cuts that way.
let preferredBy = "values";

const popup = new Popup();

// The most intervals taken under `maxLevels` (`plot.max_levels`): JavaScript's
// integers are exact up to `Number.MAX_SAFE_INTEGER`.
function topOf(maxLevels) {
  return Math.min(maxLevels, Number.MAX_SAFE_INTEGER);
}

export function colorBinsError(maxLevels) {
  return `Enter an integer from ${COLOR_BINS_MIN} to ${topOf(maxLevels)}`;
}

// The number of intervals of the text, or null when it is not an integer from
// `COLOR_BINS_MIN` to `maxLevels`: ASCII digits only (leading zeros allowed)
// between blanks, so no sign, decimal point or exponent.
export function parseColorBins(text, maxLevels) {
  const digits = text.trim();
  if (!/^[0-9]+$/.test(digits)) return null;
  const n = Number(digits);
  return n >= COLOR_BINS_MIN && n <= topOf(maxLevels) ? n : null;
}

// The form of the number of intervals. `n` is the number applied (null for a
// gradient); `maxLevels` the limit, or null before the page has it (the
// form is then off, as with a limit under 2). `onApply` gets a valid number.
function countForm(n, maxLevels, onApply) {
  return integerForm({
    id: "color-bins-input",
    label: "Intervals",
    value: n,
    parse: (text) => parseColorBins(text, maxLevels),
    error: colorBinsError(maxLevels),
    note: maxLevels === null ? NO_LIMIT_NOTE : maxLevels < COLOR_BINS_MIN ? LOW_LIMIT_NOTE : null,
    onApply,
  });
}

// Opens the menu at a right click; the number of intervals and the way to cut
// are apart, so that the number is typed once. `bins` is the current cutting
// ({n, by}) or null for a gradient. `onBins` gets the cutting picked (null for
// a gradient), only when it changes; `onScale` runs after a new color set or
// direction. `size` is the size of the markers and `onSize` gets the size
// picked. `maxLevels` is `plot.max_levels`, or null while the page does not
// have it.
export function openScaleMenu(event, bins, onBins, onScale, size, onSize, maxLevels) {
  const menu = document.createElement("div");
  menu.className = "scale-menu";
  const item = (text, checked, run) => {
    const pick = () => {
      popup.close();
      run();
    };
    menu.append(menuItem(text, pick, { checked }));
  };
  const heading = (text) => menu.append(menuHeading(text));
  const by = bins?.by ?? preferredBy;
  item("Continuous (gradient)", bins === null, () => bins !== null && onBins(null));
  heading("Split into intervals");
  menu.append(
    countForm(bins?.n ?? null, maxLevels, (n) => {
      popup.close();
      if (n !== bins?.n || by !== bins?.by) onBins({ n, by });
    }),
  );
  heading("Split by");
  for (const [key, text] of BY) {
    item(text, by === key, () => {
      if (by === key) return;
      preferredBy = key;
      // A gradient keeps the choice for a number applied later.
      if (bins) onBins({ n: bins.n, by: key });
    });
  }
  heading("Colors");
  for (const [key, set] of Object.entries(COLOR_SETS)) {
    item(set.label, scale.set === key, () => {
      if (scale.set === key) return;
      scale.set = key;
      onScale();
    });
  }
  item("Reverse", scale.reverse, () => {
    scale.reverse = !scale.reverse;
    onScale();
  });
  heading(SIZE_HEADING);
  for (const pick of SIZES) {
    item(`${pick} px`, pick === size, () => pick !== size && onSize(pick));
  }
  popup.open(menu, event);
}
