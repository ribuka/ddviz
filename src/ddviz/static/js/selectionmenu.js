// The ⋮ menu of the table's bar (Issue #662): what the selected rows can
// do, the flag of the selected rows (docs/spec/flags.md, "範囲選択のフラグ") and
// the selected rows left out of the automatic ranges or put back
// (docs/spec/axes.md, "自動範囲から除外する行"). It opens under its button, looks as
// the plot's menu does (`popup.js`), and turns an item that cannot be
// pressed off, with its reason as its title, asked as the menu opens.
import { menuItem, Popup } from "./popup.js";
import { EXCLUDE_ITEM, INCLUDE_ITEM } from "./rangeexclude.js";

export const SELECTION_FLAG_ITEM = "Create flag from selection…";

// The menu. A press on its button does not close it: the button's click
// opens it again (`Popup.openUnder` closes it first).
const popup = new Popup();

// Opens the menu under `anchor` (the bar's ⋮ button). `selectionFlag` opens
// the dialog of a flag of the selected rows (`open`) unless `blocked()`
// tells why not; `exclusion` leaves the selected rows out of the automatic
// ranges (`paint(false)`) or puts them back (`paint(true)`) unless
// `blocked(include)` tells why not.
export function openSelectionMenu(anchor, selectionFlag, exclusion) {
  const menu = document.createElement("div");
  menu.className = "scale-menu selection-menu";
  menu.setAttribute("role", "menu");
  const item = (text, reason, action) => {
    const pick = () => {
      popup.close();
      action();
    };
    const row = menuItem(text, pick, { disabled: reason !== "" });
    row.setAttribute("role", "menuitem");
    row.title = reason;
    menu.append(row);
  };
  item(SELECTION_FLAG_ITEM, selectionFlag.blocked(), () => selectionFlag.open());
  for (const [text, include] of [
    [EXCLUDE_ITEM, false],
    [INCLUDE_ITEM, true],
  ]) {
    item(text, exclusion.blocked(include), () => exclusion.paint(include));
  }
  popup.openUnder(menu, anchor, { gap: 4 });
}
