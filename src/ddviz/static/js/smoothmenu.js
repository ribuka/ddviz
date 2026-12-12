// The menu of the smoothing lines, opened by a right click on their element
// icon (elements.js): the method (`ddviz.server.plotoptions.SMOOTH_METHODS`) and
// its parameter, csaps' p or lowess' frac, and for a straight line
// (`LINE_METHODS`) its coefficient, its band and the intercept it goes
// through (`ddviz.server.plotoptions.parse_smoothing`). The band is the
// page's alone (smooth.js): it is not sent to the server.
import { readNumber } from "./axisdialog.js";
import { integerForm, menuHeading, menuItem, Popup } from "./popup.js";

export const METHODS = [
  ["gcv", "GCV smoothing spline"],
  ["csaps", "csaps"],
  ["lowess", "lowess"],
  ["ols", "Line (least squares)"],
  ["ols_fixed", "Line (least squares, fixed intercept)"],
  ["tls", "Line (orthogonal regression)"],
];
// The methods of a straight line (`ddviz.shared.scatter.LINE_METHODS`), and
// those of them with bands.
export const LINE_METHODS = ["ols", "ols_fixed", "tls"];
const BAND_METHODS = ["ols", "ols_fixed"];
// The coefficients of a straight line (`ddviz.shared.scatter.COEFS`).
export const COEFS = [
  ["pearson", "Pearson r"],
  ["spearman", "Spearman ρ"],
];
// The bands of a least-squares line (smooth.js).
export const BANDS = [
  ["none", "None"],
  ["prediction", "Prediction band 95%"],
  ["confidence", "Confidence band 95%"],
];
// csaps' p offered, with x scaled to [0, 1] (`ddviz.shared.scatter.Smoothing`);
// null picks it from the data.
const PS = [null, 0.5, 0.9, 0.99, 0.999, 0.9999, 0.99999];
// lowess' frac offered; 2/3 is the default, as statsmodels'.
const FRACS = [0.1, 0.2, 0.3, 0.5, 2 / 3];
// The settings of a straight line stay with every method, so that one
// picked again has its last coefficient, band and intercept.
export const DEFAULT_SMOOTHING = { method: "gcv", intercept: 0, coef: "pearson", band: "none" };
export const INTERCEPT_ERROR = "Enter a number";

// The parameters last picked, kept while another method is drawn.
const picked = { p: null, frac: 2 / 3 };

const popup = new Popup();

const label = (pairs, key) => pairs.find(([k]) => k === key)[1];

// Returns the text of a smoothing ({method, p, frac, intercept, coef,
// band}), as the icon's title shows it: "Line (least squares), Pearson r,
// Prediction band 95%".
export function smoothingText(smoothing) {
  const { method } = smoothing;
  if (method === "csaps") return `csaps, p = ${smoothing.p ?? "auto"}`;
  if (method === "lowess") return `lowess, frac = ${fracText(smoothing.frac)}`;
  if (!LINE_METHODS.includes(method)) return label(METHODS, method);
  const name = method === "ols_fixed" ? `Line (least squares, intercept = ${smoothing.intercept})` : label(METHODS, method);
  const parts = [name, label(COEFS, smoothing.coef)];
  if (BAND_METHODS.includes(method) && smoothing.band !== "none") parts.push(label(BANDS, smoothing.band));
  return parts.join(", ");
}

function fracText(frac) {
  return Math.abs(frac - 2 / 3) < 1e-9 ? "2/3" : String(frac);
}

// Returns the `smooth` of the request body of `POST /api/plot` for a
// smoothing: the method with only its own settings.
export function smoothRequest(smoothing) {
  const { method } = smoothing;
  if (method === "csaps") return { method, p: smoothing.p ?? null };
  if (method === "lowess") return { method, frac: smoothing.frac };
  if (method === "ols_fixed") return { method, intercept: smoothing.intercept, coef: smoothing.coef };
  if (LINE_METHODS.includes(method)) return { method, coef: smoothing.coef };
  return { method };
}

// Returns the intercept of a text, or null for one that is no finite number.
export function parseIntercept(text) {
  const read = readNumber(text);
  return read.error ? null : read.value;
}

// Returns `smoothing` with another method and the parameter last picked for it.
function of(smoothing, method) {
  const { intercept, coef, band } = smoothing;
  const next = { method, intercept, coef, band };
  if (method === "csaps") next.p = picked.p;
  if (method === "lowess") next.frac = picked.frac;
  return next;
}

// Opens the menu at a right click. `smoothing` is the current one;
// `onPick` gets the smoothing picked, only when it changes.
export function openSmoothMenu(event, smoothing, onPick) {
  const menu = document.createElement("div");
  menu.className = "scale-menu";
  const item = (text, checked, run) => {
    const pick = () => {
      popup.close();
      if (!checked) run();
    };
    menu.append(menuItem(text, pick, { checked }));
  };
  const heading = (text) => menu.append(menuHeading(text));
  heading("Smoothing method");
  for (const [method, text] of METHODS) {
    item(text, smoothing.method === method, () => onPick(of(smoothing, method)));
  }
  heading("csaps p (x scaled to 0–1)");
  for (const p of PS) {
    const on = smoothing.method === "csaps" && (smoothing.p ?? null) === p;
    item(p === null ? "Auto" : String(p), on, () => {
      picked.p = p;
      onPick(of(smoothing, "csaps"));
    });
  }
  heading("lowess frac (share of rows used)");
  for (const frac of FRACS) {
    const on = smoothing.method === "lowess" && Math.abs(smoothing.frac - frac) < 1e-9;
    item(fracText(frac), on, () => {
      picked.frac = frac;
      onPick(of(smoothing, "lowess"));
    });
  }
  if (LINE_METHODS.includes(smoothing.method)) lineSections(menu, smoothing, item, heading, onPick);
  popup.open(menu, event);
}

// Adds the sections of a straight line to the menu: its coefficient, the
// band of a least-squares line and the intercept of one through a fixed one.
function lineSections(menu, smoothing, item, heading, onPick) {
  heading("Correlation coefficient");
  for (const [coef, text] of COEFS) {
    item(text, smoothing.coef === coef, () => onPick({ ...smoothing, coef }));
  }
  if (BAND_METHODS.includes(smoothing.method)) {
    heading("Band");
    for (const [band, text] of BANDS) {
      item(text, smoothing.band === band, () => onPick({ ...smoothing, band }));
    }
  }
  if (smoothing.method === "ols_fixed") {
    heading("Intercept");
    menu.append(
      integerForm({
        id: "smooth-intercept-input",
        label: "Intercept",
        value: smoothing.intercept,
        parse: parseIntercept,
        error: INTERCEPT_ERROR,
        note: null,
        inputMode: "decimal",
        onApply: (intercept) => {
          popup.close();
          if (intercept !== smoothing.intercept) onPick({ ...smoothing, intercept });
        },
      }),
    );
  }
}
