// The menu of the plot area, opened by a right click anywhere on the plot
// (panels, axes, facet labels; not the mode bar): the drag modes and Reset
// axes of the mode bar, nearer to the mouse. Each item clicks the mode bar's
// own button, so that it does what that button does; the drag mode in use is
// checked. Then the copy of the graph's image, the flag of the selected
// rows (docs/spec.md, "範囲選択のフラグ"), and the selected rows left out of
// the automatic ranges or put back (docs/spec.md, "自動範囲から除外する行").
import { menuItem, menuSeparator, Popup } from "./popup.js";
import { EXCLUDE_ITEM, INCLUDE_ITEM } from "./rangeexclude.js";

// The mode bar's buttons (`data-attr`, `data-val`), as plotly draws them.
const MODES = [
  ["zoom", "Zoom"],
  ["pan", "Pan"],
  ["select", "Box Select"],
];
const RESET = '.modebar-btn[data-attr="zoom"][data-val="reset"]';
const COPY_IMAGE = "Copy graph image";
const SELECTION_FLAG = "Create flag from selection…";

const popup = new Popup();

// Opens the menu at a right click on `gd`, a plot drawn with the mode bar;
// `imageCopy` is the page's `PlotImageCopy`; `selectionFlag` opens the
// dialog of a flag of the selected rows (`open`) unless `blocked()` tells
// why not, which the item, turned off, shows as its title; `exclusion`
// leaves the selected rows out of the automatic ranges (`paint(false)`) or
// puts them back (`paint(true)`) unless `blocked(include)` tells why not,
// asked as the menu opens.
export function openPlotMenu(event, gd, imageCopy, selectionFlag, exclusion) {
  const menu = document.createElement("div");
  menu.className = "scale-menu plot-menu";
  const item = (text, checked, selector) => {
    const pick = () => {
      popup.close();
      gd.querySelector(selector)?.click();
    };
    menu.append(menuItem(text, pick, { checked }));
  };
  const mode = gd._fullLayout.dragmode;
  for (const [key, text] of MODES) {
    item(text, mode === key, `.modebar-btn[data-attr="dragmode"][data-val="${key}"]`);
  }
  menu.append(menuSeparator());
  item("Reset axes", false, RESET);
  menu.append(menuSeparator());
  const copy = () => {
    popup.close();
    imageCopy.copy();
  };
  menu.append(menuItem(COPY_IMAGE, copy, { disabled: !imageCopy.available() }));
  menu.append(menuSeparator());
  const blocked = selectionFlag.blocked();
  const flag = () => {
    popup.close();
    selectionFlag.open();
  };
  const flagItem = menuItem(SELECTION_FLAG, flag, { disabled: blocked !== "" });
  flagItem.title = blocked;
  menu.append(flagItem);
  for (const [text, include] of [[EXCLUDE_ITEM, false], [INCLUDE_ITEM, true]]) {
    const reason = exclusion.blocked(include);
    const paint = () => {
      popup.close();
      exclusion.paint(include);
    };
    const exclusionItem = menuItem(text, paint, { disabled: reason !== "" });
    exclusionItem.title = reason;
    menu.append(exclusionItem);
  }
  popup.open(menu, event);
}
