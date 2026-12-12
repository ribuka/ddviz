// The look of the drop zones that show an icon in place of their name
// (docs/spec/ui.md, "D&D の画面の配置"): the icons of Color, Symbol, Facet
// column, Facet row and Wrap, and the ¬ of Wrap: a band above the figure
// and a leg down over Facet row, outlined by an SVG path (a `clip-path`
// would cut the dashes off its edges). The zones' behavior is builder.js's.

const SVG = 'viewBox="0 0 16 16" width="16" height="16" aria-hidden="true"';
const STROKE = 'fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round"';

// The icon of each role that shows one, as SVG markup.
export const ZONE_ICONS = {
  // A palette with three dabs of paint.
  color: `<svg ${SVG}><path d="M8 1.6a6.4 6.4 0 1 0 0 12.8c.9 0 1.4-.6 1.4-1.3 0-.9-.8-1.2-.8-2 0-.8.7-1.3 1.5-1.3h1.7a2.6 2.6 0 0 0 2.6-2.6C14.4 4.1 11.5 1.6 8 1.6z" ${STROKE}/><circle cx="4.7" cy="7.6" r="1.1" fill="currentColor"/><circle cx="6.7" cy="4.6" r="1.1" fill="currentColor"/><circle cx="10.2" cy="4.7" r="1.1" fill="currentColor"/></svg>`,
  // A circle, a triangle, a square and a cross.
  symbol: `<svg ${SVG}><circle cx="4.5" cy="4.5" r="2.7" ${STROKE}/><path d="M11.5 1.7 14.3 7H8.7z" ${STROKE}/><rect x="2" y="9.3" width="5" height="5" ${STROKE}/><path d="M11.5 9v5.6M8.7 11.8h5.6" ${STROKE}/></svg>`,
  // A rectangle split into columns.
  col: `<svg ${SVG}><rect x="1.5" y="3" width="13" height="10" rx="1" ${STROKE}/><path d="M5.8 3v10M10.2 3v10" ${STROKE}/></svg>`,
  // A rectangle split into rows.
  row: `<svg ${SVG}><rect x="3" y="1.5" width="10" height="13" rx="1" ${STROKE}/><path d="M3 5.8h10M3 10.2h10" ${STROKE}/></svg>`,
  // A line that runs to the right end and turns back to the next line.
  wrap: `<svg ${SVG}><path d="M2 4h9.5a2.8 2.8 0 0 1 0 5.6H5.5" ${STROKE}/><path d="M7.5 7.6 5.5 9.6l2 2" ${STROKE}/><path d="M2 13h4" ${STROKE}/></svg>`,
};

// Sizes of the ¬ in CSS px, as app.css lays it out: the band's width and
// height, and the leg's width (that of Facet row's column) and length (the
// band's height).
const BAND = 100;
const HEIGHT = 34;
const LEG = 30;

// Returns the parts of the ¬ that Wrap's zone holds besides its icon and
// chip: the outline (an SVG path around the band and the leg, which app.css
// fills and dashes) and the leg (an empty box below the band's right end,
// which takes a drop as the band does).
export function wrapShape() {
  const outline = document.createElementNS("http://www.w3.org/2000/svg", "svg");
  outline.classList.add("wrap-outline");
  const height = HEIGHT * 2;
  for (const [name, value] of Object.entries({ width: BAND, height, viewBox: `0 0 ${BAND} ${height}`, "aria-hidden": "true" })) {
    outline.setAttribute(name, String(value));
  }
  const path = document.createElementNS("http://www.w3.org/2000/svg", "path");
  // Half a pixel in, so that the 1px line falls on whole pixels.
  path.setAttribute("d", `M0.5 0.5H${BAND - 0.5}V${height - 0.5}H${BAND - LEG + 0.5}V${HEIGHT - 0.5}H0.5Z`);
  outline.append(path);
  const leg = document.createElement("div");
  leg.className = "wrap-leg";
  return [outline, leg];
}
