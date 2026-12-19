// Buttons above the column list, a segmented control as wide as the left pane,
// that choose the elements of the graph
// (`ddviz.server.encoding.ELEMENTS`): points, lines joining them, box plots,
// smoothing lines, the histograms behind the points and bar charts.
// Each icon toggles its element, and several are drawn one over another.
// An element that cannot be drawn yet shows its icon, which cannot be
// pressed; nor can the last element that can be drawn be turned off. Box
// plots need a categorical X column and a numeric Y column, or numeric Y
// columns alone (`ddviz.server.plan.has_box_pair`), smoothing lines a
// numeric X column (a date or a datetime too) and a numeric Y column
// (`ddviz.server.plan.has_smooth_pair`), and the lines joining the points
// any X column and a numeric Y column (`ddviz.server.plan.has_line_pair`),
// the histograms an X column of any kind
// (`ddviz.server.plan.has_hist_pair`), and bar charts what box plots need,
// a Y column of numbers or durations on a linear axis
// (`ddviz.server.plan.has_bar_pair`): without them, their icon cannot be
// pressed either. A figure of X alone (`histOnly`,
// `ddviz.server.plan.hist_only`) draws only the histograms: no icon can be
// pressed, the histograms' shows pressed, and the elements chosen are kept
// for the graph a Y column makes again. A right click on the smoothing lines' icon opens their menu
// (smoothmenu.js), one on the histograms' icon theirs (histmenu.js), one on
// the bar charts' icon theirs (barmenu.js) while they can be pressed, one on the points'
// icon the menu of the size of the markers (shapemenu.js) while a scatter
// plot is drawn, and one on the lines' icon the menu of their width and of
// how they treat the rows of one X (shapemenu.js) while lines are drawn;
// otherwise, nothing opens. Turned off (`setOff`: the window's Table tab,
// without drawing settings), no icon can be pressed.
import { errorName, positionName, statName } from "./barmenu.js";
import { histogramText } from "./histmenu.js";

// What the points' icon tells in a figure of X alone, where it cannot be
// pressed.
const POINTS_NEEDS = "Place a column on Y to draw";

export const ELEMENTS = [
  {
    name: "points",
    label: "Points",
    drawn: true,
    svg: '<circle cx="5" cy="12" r="2"/><circle cx="10" cy="6" r="2"/><circle cx="14" cy="13" r="2"/><circle cx="18" cy="5" r="2"/>',
  },
  {
    name: "line",
    label: "Line",
    drawn: true,
    needs: "Place a numeric, date, or datetime column on X and a numeric column on Y to draw",
    svg: '<path d="M2 17L7 9l5 6 4-10 4 6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linejoin="round"/>',
  },
  {
    name: "box",
    label: "Box plot",
    drawn: true,
    needs: "Place a categorical column or nothing on X and a numeric column on Y to draw",
    svg: '<path d="M11 2v4M11 15v5M8 2h6M8 20h6" fill="none" stroke="currentColor" stroke-width="1.5"/><rect x="6" y="6" width="10" height="9" fill="none" stroke="currentColor" stroke-width="1.5"/><path d="M6 10h10" stroke="currentColor" stroke-width="1.5"/>',
  },
  {
    name: "smooth",
    label: "Smoothing line",
    drawn: true,
    needs: "Place numeric columns on X and Y to draw",
    svg: '<path d="M2 17C6 17 7 6 11 6s5 9 9 7" fill="none" stroke="currentColor" stroke-width="1.8"/>',
  },
  {
    name: "hist",
    label: "Histogram",
    drawn: true,
    needs: "Place a column on X to draw",
    svg: '<rect x="2" y="12" width="4" height="8"/><rect x="7" y="5" width="4" height="15"/><rect x="12" y="9" width="4" height="11"/><rect x="17" y="15" width="4" height="5"/>',
  },
  {
    name: "bar",
    label: "Bar chart",
    drawn: true,
    needs: "Place a categorical column or nothing on X and a numeric or duration column on Y, on a linear axis, to draw",
    // Three bars apart, unlike the histograms' four side by side.
    svg: '<rect x="3" y="10" width="4" height="10"/><rect x="10" y="4" width="4" height="16"/><rect x="17" y="13" width="4" height="7"/>',
  },
];

export class ElementBar {
  // `root` takes the icons; `onChange` gets the chosen elements, in the
  // order of `ELEMENTS`, after each toggle; `onSmoothMenu`, `onPointsMenu`,
  // `onLineMenu`, `onHistMenu` and `onBarMenu` the right click's event on
  // the smoothing lines' icon, on the points' icon, on the lines' icon, on
  // the histograms' icon and on the bar charts' icon.
  constructor(root, onChange, onSmoothMenu, onPointsMenu, onLineMenu, onHistMenu, onBarMenu) {
    this.chosen = new Set(["points"]);
    // Elements the graph cannot have now, though they can be drawn.
    this.blocked = new Set(["line", "box", "smooth", "hist", "bar"]);
    // What the bars of the bar charts show and how they are placed ({stat,
    // position}), shown in their icon's title; null for nothing shown.
    this.bar = null;
    // Whether the graph is a figure of X alone, which draws only the
    // histograms, whatever is chosen.
    this.histOnly = false;
    // Width of the lines of the graph drawn, shown in the lines' icon's
    // title; null while no graph with lines is drawn, when the icon has no
    // menu.
    this.lineText = null;
    // How the smoothing lines are fitted, shown in their icon's title.
    this.smoothText = "";
    // How the histograms are drawn ({axis, bins, stat, front, kind,
    // multiple}), shown in their icon's title; null for nothing shown.
    this.histogram = null;
    // Size of the markers of the graph drawn, shown in the points' icon's
    // title; null while none is drawn, when the icon has no menu.
    this.pointsText = null;
    // Whether every icon is off (`setOff`).
    this.off = false;
    this.onChange = onChange;
    this.buttons = ELEMENTS.map((element) => {
      const button = document.createElement("button");
      button.type = "button";
      button.className = "element";
      button.dataset.element = element.name;
      button.innerHTML = `<svg viewBox="0 0 22 22" width="18" height="18" fill="currentColor" aria-hidden="true">${element.svg}</svg>`;
      button.setAttribute("aria-label", element.label);
      button.addEventListener("click", () => this.toggle(element));
      if (["smooth", "hist", "bar"].includes(element.name)) {
        const onMenu = { smooth: onSmoothMenu, hist: onHistMenu, bar: onBarMenu }[element.name];
        button.addEventListener("contextmenu", (event) => {
          event.preventDefault();
          if (this.enabled(element)) onMenu(event);
        });
      }
      if (element.name === "points") {
        button.addEventListener("contextmenu", (event) => {
          event.preventDefault();
          if (this.pointsMenu()) onPointsMenu(event);
        });
      }
      if (element.name === "line") {
        button.addEventListener("contextmenu", (event) => {
          event.preventDefault();
          if (this.lineMenu()) onLineMenu(event);
        });
      }
      root.append(button);
      return button;
    });
    this.render();
  }

  // Whether `element` can be pressed now: none in a figure of X alone.
  usable(element) {
    return element.drawn && !this.blocked.has(element.name) && !this.histOnly;
  }

  // Whether `element`'s icon takes clicks (is not disabled): while it can
  // be pressed, and the histograms' in a figure of X alone, which stays
  // pressed but opens its menu at a right click (the smoothing lines' and
  // the histograms' icons open theirs only then).
  enabled(element) {
    return !this.off && (this.usable(element) || (this.histOnly && element.name === "hist"));
  }

  // Turns every icon off, or back as the graph allows (`off`).
  setOff(off) {
    this.off = off;
    this.render();
  }

  // Returns the elements the graph draws, in the order of `ELEMENTS`: those
  // chosen, or the histograms alone in a figure of X alone.
  elements() {
    if (this.histOnly) return ["hist"];
    return ELEMENTS.map((e) => e.name).filter((name) => this.chosen.has(name));
  }

  // Lets each element of `allowed` (name to whether the graph can have it)
  // be chosen or not; `histOnly` tells whether the graph is a figure of X
  // alone. Elements chosen are turned off when they no longer can be, the
  // points turned on when nothing else is left; a figure of X alone keeps
  // them, for the graph a Y column makes again. Returns whether the
  // elements drawn changed; `onChange` gets them unless `tell` is false
  // (the page then plots them itself).
  allow(allowed, histOnly = false, tell = true) {
    const before = this.elements().join();
    this.histOnly = histOnly;
    let dropped = false;
    for (const [name, ok] of Object.entries(allowed)) {
      if (ok) this.blocked.delete(name);
      else this.blocked.add(name);
      if (!ok && !histOnly && this.chosen.delete(name)) dropped = true;
    }
    if (dropped && !ELEMENTS.some((e) => this.usable(e) && this.chosen.has(e.name))) {
      this.chosen.add("points");
    }
    this.render();
    const changed = this.elements().join() !== before;
    if (changed && tell) this.emit();
    return changed;
  }

  // Returns the chosen and the blocked elements and whether the graph is a
  // figure of X alone, to go back to with `restore`.
  state() {
    return { chosen: [...this.chosen], blocked: [...this.blocked], histOnly: this.histOnly };
  }

  // Returns `state()` with its elements sorted, as JSON values for the
  // drawing settings of undo and redo (`history.js`).
  settings() {
    return { chosen: [...this.chosen].sort(), blocked: [...this.blocked].sort() };
  }

  // Goes back to a `state`, without telling `onChange`; a state without
  // `histOnly` (the drawing settings') is of a graph that is not a figure of
  // X alone.
  restore({ chosen, blocked, histOnly = false }) {
    this.chosen = new Set(chosen);
    this.blocked = new Set(blocked);
    this.histOnly = histOnly;
    this.render();
  }

  // Whether the points' icon opens the menu of the markers' size: while a
  // scatter plot (a graph with the points element) is drawn.
  pointsMenu() {
    return this.pointsText !== null && this.chosen.has("points");
  }

  // Whether the lines' icon opens the menu of their width: while a graph
  // with the lines is drawn.
  lineMenu() {
    return this.lineText !== null && this.chosen.has("line") && !this.blocked.has("line");
  }

  // Shows the width of the lines drawn in the lines' icon's title, or null
  // when no graph with lines is drawn.
  setLineText(text) {
    this.lineText = text;
    this.render();
  }

  // Shows the size of the markers drawn in the points' icon's title, or
  // null when no graph is drawn.
  setPointsText(text) {
    this.pointsText = text;
    this.render();
  }

  // Shows how the smoothing lines are fitted in their icon's title.
  setSmoothText(text) {
    this.smoothText = text;
    this.render();
  }

  // Shows how the histograms are drawn ({axis, bins, stat, front, kind,
  // multiple}) in their icon's title.
  setHistogram(histogram) {
    this.histogram = histogram;
    this.render();
  }

  // Shows what the bars of the bar charts show, how they are placed and
  // their error bars ({stat, position, error}) in their icon's title.
  setBar(bar) {
    this.bar = bar;
    this.render();
  }

  emit() {
    this.onChange(this.elements());
  }

  toggle(element) {
    if (!this.usable(element)) return;
    if (this.chosen.has(element.name)) {
      if (!this.othersDrawn(element)) return;
      this.chosen.delete(element.name);
    } else {
      this.chosen.add(element.name);
    }
    this.render();
    this.emit();
  }

  // Whether an element other than `element` that can be drawn is chosen.
  othersDrawn(element) {
    return ELEMENTS.some((e) => e !== element && this.usable(e) && this.chosen.has(e.name));
  }

  // Returns what the title of `element`'s icon tells of its menu: the
  // settings drawn (`text`, or "" for none) and how to open the menu
  // (`menu`, or "" while it has none).
  menuTitle(element) {
    if (element.name === "smooth") return { text: this.smoothText, menu: ". Right-click to choose the method" };
    if (element.name === "hist") {
      const text = this.histogram ? histogramText(this.histogram, this.histOnly) : "";
      return { text, menu: this.histOnly ? ". Right-click to choose the type, stacking, and height" : ". Right-click to choose the axis and bins" };
    }
    if (element.name === "bar") {
      return { text: this.bar ? barText(this.bar) : "", menu: ". Right-click to choose the statistic, the bars of the series, and the error bars" };
    }
    if (element.name === "points" && this.pointsMenu()) {
      return { text: this.pointsText, menu: ". Right-click to change the size" };
    }
    if (element.name === "line" && this.lineMenu()) return { text: this.lineText, menu: ". Right-click to change the width" };
    return { text: "", menu: "" };
  }

  render() {
    ELEMENTS.forEach((element, i) => {
      const button = this.buttons[i];
      const on = this.elements().includes(element.name);
      button.classList.toggle("on", on);
      button.setAttribute("aria-pressed", String(on));
      button.disabled = !this.enabled(element);
      button.title = this.title(element, on);
    });
  }

  // Returns the title of `element`'s icon, shown pressed or not (`on`).
  title(element, on) {
    const { text, menu } = this.menuTitle(element);
    const label = text ? `${element.label} (${text})` : element.label;
    if (!element.drawn) return `${label} (cannot draw yet)`;
    if (this.histOnly) {
      if (element.name === "hist") return `${label} (cannot remove: nothing else to draw)${menu}`;
      return `${label} (${element.needs ?? POINTS_NEEDS})`;
    }
    if (this.blocked.has(element.name)) return `${label} (${element.needs})`;
    if (on && !this.othersDrawn(element)) return `${label} (cannot remove: nothing else to draw)${menu}`;
    return `${label}: click to ${on ? "remove" : "add"}${menu}`;
  }
}

// Returns what the bar charts' icon tells of their setting `bar` ({stat,
// position}): the statistic, and the placement unless side by side ("Sum,
// Stacked").
function barText(bar) {
  const parts = [statName(bar.stat)];
  if (bar.position !== "dodge") parts.push(positionName(bar.position));
  if (bar.error !== "none") parts.push(errorName(bar.error));
  return parts.join(", ");
}
