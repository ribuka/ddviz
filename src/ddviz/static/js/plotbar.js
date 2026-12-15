// The plot bar at the top of the right column (`#side`), in place of
// plotly's mode bar: Zoom, Pan and Box Select, the drag modes of the plot,
// then Reset axes and the button that saves the plot's data (`datamenu.js`):
// the statistics of its box plots and bar charts when it draws either, or
// the selected rows while there is a selection (Issue #662).
// The drag mode in use shows as its button pressed, whatever set it (a
// button, the plot's menu, a new draw), so that it is always in sight. The
// bar shows only while there is a figure. The icons are plotly's own
// (`Plotly.Icons`), as its mode bar drew them.

// The drag modes (`layout.dragmode`), their names and icons.
const MODES = [
  ["zoom", "Zoom", "zoombox"],
  ["pan", "Pan", "pan"],
  ["select", "Box Select", "selectbox"],
];
export const DRAG_MODES = MODES.map(([mode, name]) => [mode, name]);
// The save button's title by what it saves: the plot's rows, the statistics
// of its box plots and bar charts, or the selected rows.
const SAVE_TITLES = {
  plot: "Save data (CSV / Parquet)",
  statistics: "Save statistics (CSV / Parquet)",
  selection: "Save selected rows (CSV / Parquet)",
};
const SVG = "http://www.w3.org/2000/svg";

// Returns the SVG of a plotly icon (`{width, height | ascent, descent, path,
// transform}`), as plotly's mode bar draws it.
function iconSvg(icon) {
  const svg = document.createElementNS(SVG, "svg");
  const height = icon.height ?? icon.ascent - icon.descent;
  svg.setAttribute("viewBox", `0 0 ${icon.width} ${height}`);
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(SVG, "path");
  path.setAttribute("d", icon.path);
  path.setAttribute("transform", icon.transform ?? `matrix(1 0 0 -1 0 ${icon.ascent})`);
  svg.append(path);
  return svg;
}

export class PlotBar {
  // `root` holds the bar; `gd` is the plot. `resetAxes()` goes back to the
  // whole view; `openData(button)` opens the menu of the data's save under
  // the button.
  constructor(root, gd, { resetAxes, openData }) {
    this.root = root;
    this.gd = gd;
    this.modes = new Map();
    const button = (title, icon, click) => {
      const b = document.createElement("button");
      b.type = "button";
      b.className = "plot-bar-button";
      b.title = title;
      b.setAttribute("aria-label", title);
      b.append(iconSvg(Plotly.Icons[icon]));
      b.addEventListener("click", () => click(b));
      return b;
    };
    for (const [mode, name, icon] of MODES) {
      const b = button(name, icon, () => this.setDragMode(mode));
      b.dataset.mode = mode;
      b.setAttribute("aria-pressed", "false");
      this.modes.set(mode, b);
    }
    const separator = document.createElement("span");
    separator.className = "plot-bar-separator";
    this.save = button(SAVE_TITLES.plot, "disk", (b) => openData(b));
    root.append(...this.modes.values(), separator, button("Reset axes", "home", () => resetAxes()), this.save);
    this.sync();
  }

  // Titles the save button by what it saves (`datamenu.js`): the selected
  // rows while there is a selection (`selected`), the statistics of a plot
  // that draws box plots or bar charts (`statistics`), the plot's rows
  // otherwise.
  showSave(selected, statistics) {
    const title = SAVE_TITLES[selected ? "selection" : statistics ? "statistics" : "plot"];
    this.save.title = title;
    this.save.setAttribute("aria-label", title);
  }

  // Sets the drag mode of the plot, as plotly's mode bar did.
  setDragMode(mode) {
    if (!this.gd._fullLayout) return;
    Plotly.relayout(this.gd, { dragmode: mode });
  }

  // Shows the bar while there is a figure, with the button of its drag mode
  // pressed. Called on every draw and relayout of the figure, and as it is
  // removed.
  sync() {
    const full = this.gd._fullLayout;
    this.root.hidden = !full;
    for (const [mode, b] of this.modes) b.setAttribute("aria-pressed", String(mode === full?.dragmode));
  }
}
