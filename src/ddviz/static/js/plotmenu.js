// The menu of the plot area, opened by a right click anywhere on the plot
// (panels, axes, facet labels): the drag modes and Reset axes of the plot
// bar (`plotbar.js`), nearer to the mouse. Each item calls what that button
// does; the drag mode in use is checked. Then the copy of the graph's image,
// the flag of the selected rows (docs/spec.md, "範囲選択のフラグ"), and the
// selected rows left out of the automatic ranges or put back (docs/spec.md,
// "自動範囲から除外する行").
import { DRAG_MODES } from "./plotbar.js";
import { menuItem, menuSeparator, Popup } from "./popup.js";
import { EXCLUDE_ITEM, INCLUDE_ITEM } from "./rangeexclude.js";

const COPY_IMAGE = "Copy graph image";
const SELECTION_FLAG = "Create flag from selection…";

const popup = new Popup();

// Opens the menu at a right click on `gd`, a plot drawn; `bar` sets its
// drag mode (`setDragMode(mode)`) and resets its axes (`resetAxes()`) as the
// plot's bar does; `imageCopy` is the page's `PlotImageCopy`; `selectionFlag`
// opens the dialog of a flag of the selected rows (`open`) unless
// `blocked()` tells why not, which the item, turned off, shows as its title;
// `exclusion` leaves the selected rows out of the automatic ranges
// (`paint(false)`) or puts them back (`paint(true)`) unless
// `blocked(include)` tells why not, asked as the menu opens.
export function openPlotMenu(event, gd, bar, imageCopy, selectionFlag, exclusion) {
  const menu = document.createElement("div");
  menu.className = "scale-menu plot-menu";
  const item = (text, checked, action) => {
    const pick = () => {
      popup.close();
      action();
    };
    menu.append(menuItem(text, pick, { checked }));
  };
  const mode = gd._fullLayout.dragmode;
  for (const [key, text] of DRAG_MODES) item(text, mode === key, () => bar.setDragMode(key));
  menu.append(menuSeparator());
  item("Reset axes", false, () => bar.resetAxes());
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
