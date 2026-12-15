// The tooltip of a categorical axis's tick label cut with "…": under the
// pointer, it shows the level's whole text (`docs/spec/ui.md`, "最悪のデータでの表示").
// plotly's labels of a grid that fits lie under its drag areas, and the
// strips of a grid that scrolls let the pointer through (`sticky.js`), so a
// label takes no `title`: the tooltip finds the label under the pointer by
// its box, as the axes' menu does (`axishit.js`).
import { axisKey } from "./axiskey.js";
import { axisLevels, plotlyText } from "./bandticks.js";
import { levelText } from "./names.js";
import { inArea, panelArea } from "./panelarea.js";

// Gap in pixels from the cursor to the tooltip, right of it and below it
// (or left of it and above it at the stage's right and bottom edges).
const GAP_X = 12;
const GAP_Y = 16;

// Returns the whole text of level `value` of `levels` (as shown,
// `levelText`) when the tick label `text` (plotly's text, its markup
// escaped as `bandTicks` makes it) is cut, else null.
export function wholeText(text, value, levels) {
  if (!Number.isInteger(value) || value < 0 || value >= levels.length) return null;
  const whole = levelText(levels[value]);
  return text === plotlyText(whole) ? null : whole;
}

// Returns the tick label plotly drew for a categorical axis of a grid that
// fits whose box holds a point (client coordinates), as `{axis, panel,
// value}` (as `StickyLabels.tickAt`), or null. A point in a panel's plot
// area is the panel's (`labelAt` in `axishit.js`). plotly draws the labels
// of the outer panels' axes only (`ddviz.server.figure`): the x axis of the
// bottom panel of each panel column, the y axis of each panel of the left
// column. Only those are looked in, as each look walks the figure's DOM.
function plotTickAt(clientX, clientY, gd, meta) {
  const full = gd._fullLayout;
  const origin = gd.getBoundingClientRect();
  const areas = meta.panels.map((panel) => panelArea(full, panel)).filter(Boolean);
  const onPage = (area) => ({
    left: origin.left + area.left,
    top: origin.top + area.top,
    right: origin.left + area.right,
    bottom: origin.top + area.bottom,
  });
  if (areas.some((area) => inArea(onPage(area), clientX, clientY))) return null;
  const { ncol } = meta;
  const count = meta.panels.length;
  for (const [p, panel] of meta.panels.entries()) {
    for (const [axis, id, outer] of [
      ["x", panel.xaxis, p + ncol >= count],
      ["y", panel.yaxis, p % ncol === 0],
    ]) {
      if (!outer || !axisLevels(meta, axis, panel[axis])) continue;
      for (const text of gd.querySelectorAll(`.${id}tick text`)) {
        if (!inArea(text.getBoundingClientRect(), clientX, clientY)) continue;
        // plotly binds each label to its tick ({x, text}).
        const tick = text.__data__ ?? text.parentNode.__data__;
        return tick ? { axis, panel, value: tick.x } : null;
      }
    }
  }
  return null;
}

// Returns the text of the tick at `value` of a laid out axis (plotly's full
// layout's), or null.
function tickText(axis, value) {
  const i = axis?.tickvals?.indexOf(value) ?? -1;
  return i >= 0 ? (axis.ticktext?.[i] ?? null) : null;
}

export class TickTip {
  // `stage` holds the tooltip, over the plot `gd` and the strips `sticky`
  // (a `StickyLabels`); `getMeta()` returns the meta of the result drawn.
  constructor(stage, gd, sticky, getMeta) {
    this.stage = stage;
    this.gd = gd;
    this.sticky = sticky;
    this.getMeta = getMeta;
    this.tip = document.createElement("div");
    this.tip.id = "tick-tip";
    this.tip.hidden = true;
    stage.append(this.tip);
    gd.addEventListener("pointermove", (event) => this.move(event));
    gd.addEventListener("pointerleave", () => this.hide());
    // Before plotly's handlers, which may stop a press.
    gd.addEventListener("pointerdown", () => this.hide(), { capture: true });
    gd.addEventListener("wheel", () => this.hide(), { capture: true, passive: true });
    sticky.scroller.addEventListener("scroll", () => this.hide(), { passive: true });
  }

  // Hides the tooltip now and on every later draw of the figure. Call after
  // each `Plotly.newPlot`, which drops plotly's handlers: the draw it made
  // came before them, and the tooltip, outside `gd`, outlives it.
  attach() {
    this.hide();
    for (const event of ["plotly_afterplot", "plotly_relayout"]) this.gd.on(event, () => this.hide());
  }

  hide() {
    this.tip.hidden = true;
  }

  // Shows the whole text of the cut label under a pointer event at once, or
  // hides the tooltip. A move with a button pressed (a drag) shows none.
  move(event) {
    const text = event.buttons ? null : this.textAt(event.clientX, event.clientY);
    if (text === null) {
      this.hide();
      return;
    }
    // The level is the data's: text, not markup.
    if (this.tip.textContent !== text) this.tip.textContent = text;
    this.tip.hidden = false;
    this.place(event.clientX, event.clientY);
  }

  // Returns the whole text of the cut tick label of a categorical axis at a
  // point (client coordinates), or null.
  textAt(clientX, clientY) {
    const meta = this.getMeta();
    const full = this.gd._fullLayout;
    if (!meta || !full) return null;
    const hit = this.sticky.shown ? this.sticky.tickAt(clientX, clientY) : plotTickAt(clientX, clientY, this.gd, meta);
    if (!hit?.panel) return null;
    const levels = axisLevels(meta, hit.axis, hit.panel[hit.axis]);
    if (!levels) return null;
    const id = hit.axis === "x" ? hit.panel.xaxis : hit.panel.yaxis;
    const text = tickText(full[axisKey(id)], hit.value);
    return text === null ? null : wholeText(text, hit.value, levels);
  }

  // Puts the tooltip right of and below a point (client coordinates), or
  // left of it and above it where it would cross the stage's right or
  // bottom edge, and never past the stage's left and top edges.
  place(clientX, clientY) {
    const box = this.stage.getBoundingClientRect();
    const x = clientX - box.left;
    const y = clientY - box.top;
    const width = this.tip.offsetWidth;
    const height = this.tip.offsetHeight;
    const left = x + GAP_X + width > this.stage.clientWidth ? x - GAP_X - width : x + GAP_X;
    const top = y + GAP_Y + height > this.stage.clientHeight ? y - GAP_Y - height : y + GAP_Y;
    this.tip.style.left = `${Math.max(0, left)}px`;
    this.tip.style.top = `${Math.max(0, top)}px`;
  }
}
