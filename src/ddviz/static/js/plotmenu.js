// The menu of the plot area, opened by a right click anywhere on the plot
// (panels, axes, facet labels): the drag modes and Reset axes of the plot
// bar (`plotbar.js`), nearer to the mouse. Each item calls what that button
// does; the drag mode in use is checked. Then the copy of the graph's image.
// What the selected rows can do is in the table's ⋮ menu (`selectionmenu.js`,
// Issue #662).
import { DRAG_MODES } from "./plotbar.js";
import { menuItem, menuSeparator, Popup } from "./popup.js";

const COPY_IMAGE = "Copy graph image";

const popup = new Popup();

// Opens the menu at a right click on `gd`, a plot drawn; `bar` sets its
// drag mode (`setDragMode(mode)`) and resets its axes (`resetAxes()`) as the
// plot's bar does; `imageCopy` is the page's `PlotImageCopy`.
export function openPlotMenu(event, gd, bar, imageCopy) {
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
  popup.open(menu, event);
}
