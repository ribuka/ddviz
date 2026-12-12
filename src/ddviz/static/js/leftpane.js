// The left pane (the column list and the filter pane): it folds away to the
// left and opens again (the activity bar's buttons, activitybar.js); its
// right edge drags to change its width. Either changes the plot area's size,
// which app.js aggregates again once it settles.
import { attachDrag } from "./dragresize.js";

// The narrowest width (CSS, without the right border) the open pane drags
// to: the column-kind buttons (All, Numeric, Categorical and the flag icon)
// take 209px in one row with their margins in Chrome (Segoe UI 13px, Issue
// #676); a font that sets them wider raises it to fit them.
const MIN_WIDTH = 216;
const MAX_WIDTH = 600;

export class LeftPane {
  constructor(root) {
    this.root = root;
    this.attachResize(root.querySelector(".left-resize"));
  }

  // Whether the pane is folded away.
  collapsed() {
    return this.root.classList.contains("collapsed");
  }

  setCollapsed(collapsed) {
    this.root.classList.toggle("collapsed", collapsed);
  }

  // The pane's width that holds the column-kind buttons in one row, with the
  // row's right padding. The buttons do not shrink, so the last one's right
  // edge is the same at any width.
  kindsWidth() {
    const row = this.root.querySelector(".column-kinds");
    const right = row.lastElementChild.getBoundingClientRect().right;
    return Math.ceil(right - this.root.getBoundingClientRect().left + parseFloat(getComputedStyle(row).paddingRight));
  }

  attachResize(handle) {
    attachDrag(handle, (event) => {
      const startX = event.clientX;
      // The width as CSS sets it, without the right border.
      const startWidth = parseFloat(getComputedStyle(this.root).width);
      const minWidth = Math.max(MIN_WIDTH, this.kindsWidth());
      return {
        move: (e) => {
          const width = Math.min(Math.max(startWidth + e.clientX - startX, minWidth), MAX_WIDTH);
          this.root.style.width = `${width}px`;
        },
        end: () => {},
      };
    });
  }
}
