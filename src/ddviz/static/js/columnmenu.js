// The menu of a listed column (a right click on its row in the column list):
// add the column to the filter pane or to a role of the graph builder,
// without dragging it there. Ten items, always in this order; one that
// cannot be done stays in its place, disabled, with the reason as its tip.
// Below a separator, three more of the flag columns (flagdialog.js), always
// shown as well: `Create flag…` and `Flag duplicates…` of a column that is
// no flag, and `Delete flag` of a flag column; then two of the columns
// transformed (docs/spec/flags.md, "列の置き換え"): `Transform column…` of a
// column that is no flag, and `Restore column` of a column transformed.
// Overwrite on X or Y replaces the axis there when there is one; with two
// or more, it opens a submenu of the axes in their order (`1. name`), and
// the one picked is replaced in its place. Append puts the column after the
// last axis (first on an empty one). The other roles hold one column, which
// is replaced without asking. On the window's Table tab, whose graph is
// covered by the table, the roles' items are disabled. The builder checks the placement again when
// an item is picked (`Builder.menuPlace`). A click outside, Escape, or an
// item picked closes the menu; so does a search that no longer lists the
// column (`closeColumnMenuIfGone`).
import { menuItem, menuSeparator, Popup } from "./popup.js";

const ITEMS = [
  ["filter", null, "Add to Local filter"],
  ["x", "overwrite", "Add to Xaxis (Overwrite)"],
  ["x", "append", "Add to Xaxis (Append)"],
  ["y", "overwrite", "Add to Yaxis (Overwrite)"],
  ["y", "append", "Add to Yaxis (Append)"],
  ["symbol", "set", "Add to Symbol"],
  ["color", "set", "Add to Color"],
  ["col", "set", "Add to Facet column"],
  ["row", "set", "Add to Facet row"],
  ["wrap", "set", "Add to Wrap"],
];
const PLACED = "Already placed";
const FLAG = "Not for flag columns";
const NOT_FLAG = "Flag columns only";
const NOT_TRANSFORMED = "Transformed columns only";
const PLOTTING = "Plotting";
const CONVERTING = "Converting";
// Why the roles' items are off on the window's Table tab.
export const TABLE_TAB = "Not on the Table tab";
// The narrowest a submenu of long names is cut to beside the menu; with
// less room on both sides, it takes the window's width over the menu.
const SUBMENU_MIN_WIDTH = 120;

// The submenu of the open menu, and the name of its column; null when closed.
let sub = null;
let target = null;

function closeSub() {
  sub?.remove();
  sub = null;
}

const popup = new Popup({
  onClose: () => {
    closeSub();
    target = null;
  },
  inside: () => [sub],
});

export function closeColumnMenu() {
  popup.close();
}

// Closes the menu when its column is not among `names` (the columns listed).
export function closeColumnMenuIfGone(names) {
  if (target !== null && !names.includes(target)) closeColumnMenu();
}

// Returns the reasons `Create flag…`, `Flag duplicates…`, `Delete flag`,
// `Transform column…` and `Restore column` cannot be done for `column`
// (`{numeric, temporal, flag, transformed}`) while `busy` (`{plotting,
// converting}`): `{create, duplicate, remove, transform, restore}`, each
// empty when it can. A removal and a restore change the columns a plot may
// be reading.
export function flagRefusals(column, busy) {
  const create = [];
  if (column.flag) create.push(FLAG);
  if (busy.converting) create.push(CONVERTING);
  const changing = [...(busy.plotting ? [PLOTTING] : []), ...(busy.converting ? [CONVERTING] : [])];
  const remove = [...(column.flag ? [] : [NOT_FLAG]), ...changing];
  const restore = [...(column.transformed ? [] : [NOT_TRANSFORMED]), ...changing];
  return { create, duplicate: [...create], remove, transform: [...create], restore };
}

// Returns the item `text` of the menu, which calls `pick` after the menu
// closed; disabled with `reasons` as its tip when there are some.
function flagItem(text, reasons, pick) {
  const row = menuItem(
    text,
    () => {
      closeColumnMenu();
      pick();
    },
    { disabled: reasons.length > 0 },
  );
  row.title = reasons.join(", ");
  row.addEventListener("pointerenter", closeSub);
  return row;
}

// Opens the menu of `column` (`{name, numeric, temporal, flag, placed}`,
// where `placed()` is called when it is placed) at the pointer of `event`.
// `builder` is the graph builder, `filters` the filter pane, `flags` the
// actions of the flag columns and of the columns transformed: `busy()`
// (`{plotting, converting}`), `create(column)`, `duplicate(column)`,
// `remove(name)`, `transform(column)` and `restore(name)`. `noRoles` is why
// no role takes a column now (`TABLE_TAB`), or null.
export function openColumnMenu(event, column, builder, filters, flags, noRoles = null) {
  const menu = document.createElement("div");
  menu.className = "scale-menu column-menu";
  for (const [role, mode, text] of ITEMS) {
    const filter = role === "filter";
    let reasons;
    if (filter) reasons = filters.has(column.name) ? [PLACED] : [];
    else reasons = noRoles === null ? builder.menuRefusals(role, mode, column.name) : [noRoles];
    const axes = !filter && reasons.length === 0 && mode === "overwrite" ? builder.placed(role) : [];
    // On hover, the item closes the submenu, or opens its own.
    let hover = closeSub;
    let pick;
    if (filter) {
      pick = () => {
        closeColumnMenu();
        if (filters.has(column.name)) return;
        filters.add(column);
        column.placed?.();
      };
    } else if (axes.length > 1) {
      hover = () => {
        if (sub?.dataset.role === role) return;
        closeSub();
        sub = axisMenu(row, role, axes, (index) => {
          closeColumnMenu();
          builder.menuPlace(role, mode, column, index);
        });
      };
      pick = hover;
    } else {
      pick = () => {
        closeColumnMenu();
        builder.menuPlace(role, mode, column, 0);
      };
    }
    // An item that cannot be done is disabled, with the reasons as its tip.
    const row = menuItem(text, pick, { disabled: reasons.length > 0 });
    row.title = reasons.join(", ");
    row.dataset.role = role;
    if (mode) row.dataset.mode = mode;
    if (axes.length > 1) row.classList.add("has-sub");
    row.addEventListener("pointerenter", hover);
    menu.append(row);
  }
  const refusals = flagRefusals(column, flags.busy());
  menu.append(
    menuSeparator(),
    flagItem("Create flag…", refusals.create, () => flags.create(column)),
    flagItem("Flag duplicates…", refusals.duplicate, () => flags.duplicate(column)),
    flagItem("Delete flag", refusals.remove, () => flags.remove(column.name)),
    flagItem("Transform column…", refusals.transform, () => flags.transform(column)),
    flagItem("Restore column", refusals.restore, () => flags.restore(column.name)),
  );
  popup.open(menu, event);

  target = column.name;
}

// Opens the submenu of `role`'s axes (`names`, in their order) beside
// `row`; `pick` gets the index of the axis picked.
function axisMenu(row, role, names, pick) {
  const menu = document.createElement("div");
  menu.className = "scale-menu column-submenu";
  menu.dataset.role = role;
  names.forEach((name, index) => {
    menu.append(menuItem(`${index + 1}. ${name}`, () => pick(index)));
  });
  document.body.append(menu);
  const box = row.getBoundingClientRect();
  const { innerWidth, innerHeight } = window;
  const width = menu.getBoundingClientRect().width;
  // The room beside the menu on the right and on the left.
  const right = innerWidth - box.right - 4;
  const leftRoom = box.left - 4;
  let left;
  if (width <= right) {
    left = box.right;
  } else if (width <= leftRoom) {
    left = box.left - width;
  } else {
    // Long names: the submenu takes the wider side and wraps them; with
    // little room on both sides, the window's width, over the menu.
    const room = Math.max(right, leftRoom);
    const cap = room >= SUBMENU_MIN_WIDTH ? room : innerWidth - 8;
    menu.style.maxWidth = `${cap}px`;
    menu.style.minWidth = `${Math.min(cap, SUBMENU_MIN_WIDTH)}px`;
    const capped = menu.getBoundingClientRect().width;
    left = room < SUBMENU_MIN_WIDTH ? 4 : right >= leftRoom ? box.right : box.left - capped;
  }
  const height = menu.getBoundingClientRect().height;
  menu.style.left = `${Math.max(4, left)}px`;
  menu.style.top = `${Math.max(4, Math.min(box.top - 4, innerHeight - height - 4))}px`;
  return menu;
}
