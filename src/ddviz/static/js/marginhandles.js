// The edges of the left and bottom margins of the figure, which drag to set
// their size by hand: the room of the y tick labels and of the x tick labels
// (`docs/spec/axes.md`, "目盛りラベルの領域のドラッグ"). A drag shows a guide line
// alone; on release its place is the margin's size by hand, and the page
// aggregates the figure again once if the margin drawn changes. A double
// click on an edge drops its size by hand: the margin is measured again
// (`leftmargin.js`). The sizes stay while the page is open, out of undo,
// favorites and saves. A margin set by hand stays between the least its
// other labels need and the most the area leaves (`leftMarginOf`,
// `bottomMarginOf`), keeping the size set for when the bounds allow it.
import { attachDrag } from "./dragresize.js";
import { fitBottom, fitMargin } from "./leftmargin.js";

// Width in pixels of an edge that drags, centered on the margin's edge.
const HANDLE_PX = 6;

// Returns the left margin of an area `width` pixels wide whose labels other
// than a categorical axis's need `needed` pixels (`neededMargin`), given the
// width set by hand (`byHand`, or null for none): with none, the margin
// measured (`fitMargin`); else that width, at least `needed`, within the
// area's bounds.
export function leftMarginOf(byHand, needed, width) {
  return fitMargin(byHand === null ? needed : Math.max(byHand, needed), width);
}

// Returns the bottom margin of an area `height` pixels high, as
// `leftMarginOf` (`neededBottom`, `fitBottom`).
export function bottomMarginOf(byHand, needed, height) {
  return fitBottom(byHand === null ? needed : Math.max(byHand, needed), height);
}

// Returns the bounds of a drag of the left margin of an area `width` pixels
// wide whose other labels need `needed` pixels, as `{least, most}`.
export function leftLimits(needed, width) {
  return { least: fitMargin(needed, width), most: fitMargin(Infinity, width) };
}

// Returns the bounds of a drag of the bottom margin of an area `height`
// pixels high, as `leftLimits`.
export function bottomLimits(needed, height) {
  return { least: fitBottom(needed, height), most: fitBottom(Infinity, height) };
}

// Returns `value` within `least` and `most`.
export function clamp(value, { least, most }) {
  return Math.min(Math.max(value, least), most);
}

// The two edges and the guide line, over the plot area `stage` (the
// figure drawn in `gd`, scrolling in `scroller`), under its menus and
// notices. `covers` are the notices that stand for no figure (`#empty`,
// `#no-rows`): the edges hide while one is shown. `limits(side)` returns
// the bounds of a drag of the `"left"` or `"bottom"` margin (`leftLimits`,
// `bottomLimits`); `changed()` is called when a size set by hand changes.
export class MarginHandles {
  constructor({ stage, scroller, gd, covers, limits, changed }) {
    this.scroller = scroller;
    this.gd = gd;
    this.covers = covers;
    this.limits = limits;
    this.changed = changed;
    // The sizes set by hand, in pixels, or null.
    this.byHand = { left: null, bottom: null };
    this.edges = {};
    for (const side of ["left", "bottom"]) {
      const edge = document.createElement("div");
      edge.className = `margin-handle ${side}`;
      edge.hidden = true;
      this.attachEdge(edge, side);
      this.edges[side] = edge;
    }
    this.guide = document.createElement("div");
    this.guide.className = "margin-guide";
    this.guide.hidden = true;
    stage.append(this.edges.left, this.edges.bottom, this.guide);
    new ResizeObserver(() => this.place()).observe(scroller);
    const observer = new MutationObserver(() => this.place());
    for (const cover of covers) observer.observe(cover, { attributes: true, attributeFilter: ["hidden"] });
  }

  // Follows every draw and relayout of the figure. Call after each
  // `Plotly.newPlot`, which drops plotly's handlers.
  attach() {
    for (const event of ["plotly_afterplot", "plotly_relayout"]) this.gd.on(event, () => this.place());
    this.place();
  }

  // Puts the edges on the figure's margins in sight: the left one along the
  // plot area from the top margin to the bottom one, the bottom one from
  // the left margin to the right one. They stay where they are when the
  // grid scrolls, as the strips of `sticky.js` do.
  place() {
    const full = this.gd._fullLayout;
    const shown = Boolean(full?.margin) && this.covers.every((cover) => cover.hidden);
    for (const edge of Object.values(this.edges)) edge.hidden = !shown;
    if (!shown) return;
    const { l, r, t, b } = full.margin;
    const width = this.scroller.clientWidth;
    const height = this.scroller.clientHeight;
    const half = HANDLE_PX / 2;
    box(this.edges.left, l - half, t, HANDLE_PX, height - t - b);
    box(this.edges.bottom, l, height - b - half, width - l - r, HANDLE_PX);
  }

  // Drags of `edge`, the edge of the `side` margin, and its double click.
  attachEdge(edge, side) {
    attachDrag(edge, (event) => {
      const full = this.gd._fullLayout;
      const left = side === "left";
      const start = left ? full.margin.l : full.margin.b;
      // The bottom margin grows as the pointer moves up.
      const at = (e) => (left ? e.clientX : -e.clientY);
      const from = at(event);
      const bounds = this.limits(side);
      let size = null;
      return {
        move: (e) => {
          size = Math.round(clamp(start + at(e) - from, bounds));
          this.showGuide(side, size);
        },
        end: () => {
          this.guide.hidden = true;
          // A press and release with no move (a double click's) sets nothing.
          if (size === null) return;
          this.byHand[side] = size;
          this.changed();
        },
      };
    });
    edge.addEventListener("dblclick", (event) => {
      event.preventDefault();
      this.byHand[side] = null;
      this.changed();
    });
    // The edge takes the right click from the axis's menu.
    edge.addEventListener("contextmenu", (event) => event.preventDefault());
  }

  // Shows the guide line where the `side` margin of `size` pixels would end.
  showGuide(side, size) {
    const full = this.gd._fullLayout;
    const { l, r, t, b } = full.margin;
    const width = this.scroller.clientWidth;
    const height = this.scroller.clientHeight;
    this.guide.className = `margin-guide ${side}`;
    if (side === "left") box(this.guide, size, t, 1, height - t - b);
    else box(this.guide, l, height - size, width - l - r, 1);
    this.guide.hidden = false;
  }
}

function box(element, left, top, width, height) {
  Object.assign(element.style, {
    left: `${left}px`,
    top: `${top}px`,
    width: `${Math.max(0, width)}px`,
    height: `${Math.max(0, height)}px`,
  });
}
