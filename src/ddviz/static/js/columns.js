// The column list: the server searches the names (`GET /api/columns`) and
// returns the first matches with their count, so a data set of 100,000
// columns never sends them all; how many it returns is `columns.max_listed`
// of config/settings.toml. Each listed column can be dragged to a role.
// Each shows its rows with a value, which the server counts after Load, over
// a bar as long as their share of the rows; until then the list asks again
// every second, and the controls that filter and sort by the share wait.
// "Sort by" opens a menu of Name (natural order) and Count (most values
// first); the order in use is checked, and picking it again goes back to the
// file order.
// An answer that lists the same columns as shown (of the same types and
// transformations) updates their shares in place: a replaced item under the
// pointer between its mouse down and its `dragstart` makes Chrome drop the
// drag.
// The search box keeps a history of keywords (`searchhistory.js`); placing a
// listed column on a role or the filter pane puts the keyword in it.
// A right click on a listed column's row opens its menu (`onMenu`,
// columnmenu.js), which places it without dragging; a search that no longer
// lists the column closes the menu.
// While the maximized table can jump to a column (`setJumpable`), a left
// click on a listed column jumps the table to it (`onJump`, Issue #509); the
// items then have a pointer and a title that says so. A drag or a right
// click gives no click, so neither jumps.
import { beginDrag } from "./builder.js";
import { closeColumnMenuIfGone } from "./columnmenu.js";
import { flagTitle } from "./flagtexts.js";

import { counted } from "./plural.js";
import { Popup } from "./popup.js";
import { attachSearchHistory } from "./searchhistory.js";

const SEARCH_DELAY_MS = 150;
const PENDING_RETRY_MS = 1000;

// The flag icon, a one-colored outline in `currentColor`: the tab of the
// added columns and the mark of a flag column (Issue #676).
export const FLAG_ICON =
  '<svg viewBox="0 0 16 16" aria-hidden="true"><path d="M3.5 1.5v13M3.5 2.5h8.5l-2 3 2 3h-8.5" fill="none" stroke="currentColor" stroke-width="1.3" stroke-linejoin="round" stroke-linecap="round"/></svg>';

// `onMenu(event, column)` opens the menu of a listed column (`{name,
// numeric, temporal, flag, transformed, placed}`) at a right click on its row. It returns
// `loaded`, the first search, and `refresh`, which searches again with the
// keyword, kind, filters and order shown (after `columns.max_listed` was
// saved, or after a join) and rejects when the server refuses. A column
// transformed (`transformed`) has the mark `T`, whose title tells the
// expression of its last transformation, from the answer's `transforms`
// (docs/spec/flags.md, "列の置き換え"). A column a
// join added (`joined`) has a mark right of its name, whose title names the
// joined table, `joinLabel()` (docs/spec/join.md, "横の結合"). A flag column
// (`flag`) has the flag icon as its mark, whose title tells its condition, from the
// answer's `flags` (`flagTitle`), which `flags()` returns as last answered.
// `onJump(name)` jumps the table to a column clicked while `setJumpable(true)`
// holds; `setJumpable(on)` turns the clicks and their hints on or off.
export function attachColumnList(root, onMenu, joinLabel = () => "", onJump = () => {}) {
  const input = root.querySelector(".column-search");
  const kinds = root.querySelectorAll("[data-kind]");
  const hideEmpty = root.querySelector(".column-hide-empty");
  const orderButton = root.querySelector(".column-order");
  const count = root.querySelector(".column-count");
  const list = root.querySelector(".column-list");
  let kind = null;
  // "file", "name" or "count" (`ddviz.server.columns.ORDERS`).
  let order = "file";
  let sharesDone = false;
  let timer = null;
  // Generation of the latest search, so that an older answer is dropped.
  let generation = 0;
  // The flag columns' definitions of the last answer, by name.
  let flags = {};
  // Whether a click on an item jumps the table to it (`setJumpable`).
  let jumpable = false;
  list.addEventListener("click", (event) => {
    const item = event.target.closest(".column");
    if (jumpable && item && list.contains(item)) onJump(item.dataset.name);
  });

  // The count keeps to one line, cut with an ellipsis (app.css): its title
  // holds the whole text.
  function showCount(text) {
    count.textContent = text;
    count.title = text;
  }

  async function search() { // noqa: C901
    clearTimeout(timer);
    const mine = ++generation;
    const query = new URLSearchParams({ q: input.value });
    if (kind) query.set("kind", kind);
    if (hideEmpty.checked) query.set("min_share", 0);
    if (order !== "file") query.set("order", order);
    const response = await fetch(`/api/columns?${query}`);
    if (mine !== generation) return true;
    // A newer search may start while the body is read: check again.
    if (!response.ok) {
      const error = await response.text();
      if (mine !== generation) return true;
      showCount(`Error: ${error}`);
      return false;
    }
    const found = await response.json();
    if (mine !== generation) return true;
    flags = found.flags ?? {};
    const shown = found.matched > found.columns.length ? `, showing the first ${found.columns.length}` : "";
    const shares = { pending: " (counting non-null rows)", failed: " (could not count non-null rows)" }[found.shares] ?? "";
    showCount(`${found.matched.toLocaleString("en-US")} of ${counted(found.total, "column")}${shown}${shares}`);
    sharesDone = found.shares === "done";
    hideEmpty.disabled = !sharesDone;
    const countItem = sortMenu.element?.querySelector('[data-order="count"]');
    if (countItem) countItem.disabled = !sharesDone;
    showColumns(list, found, remember, onMenu, joinLabel());
    showJumpable(list, jumpable);
    closeColumnMenuIfGone(found.columns.map((column) => column.name));
    if (found.shares === "pending") timer = setTimeout(search, PENDING_RETRY_MS);
    return true;
  }

  function searchSoon() {
    clearTimeout(timer);
    timer = setTimeout(search, SEARCH_DELAY_MS);
  }

  input.addEventListener("input", searchSoon);
  const remember = attachSearchHistory(input, search);
  hideEmpty.addEventListener("change", search);
  orderButton.addEventListener("click", () => {
    if (closeSortMenu()) return;
    openSortMenu(orderButton, order, sharesDone, (picked) => {
      order = picked === order ? "file" : picked;
      orderButton.classList.toggle("on", order !== "file");
      search();
    });
  });
  root.querySelector('[data-kind="added"]').innerHTML = FLAG_ICON;
  for (const button of kinds) {
    button.addEventListener("click", () => {
      kind = button.dataset.kind || null;
      for (const other of kinds) other.classList.toggle("on", other === button);
      search();
    });
  }
  return {
    loaded: search(),
    async refresh() {
      if (!(await search())) throw new Error("Could not get the list of columns");
    },
    flags: () => flags,
    setJumpable(on) {
      jumpable = on;
      showJumpable(list, on);
    },
  };
}

const JUMP_HINT = "Click to go to this column in the table";

// Marks the list and its items' titles as jumping on a click, or not.
function showJumpable(list, on) {
  list.classList.toggle("jumpable", on);
  for (const item of list.children) {
    // `showShare` keeps the title without the hint.
    const title = item.dataset.title;
    item.title = on ? `${title}\n${JUMP_HINT}` : title;
  }
}

// The "Sort by" menu. A press on its button does not close it: the
// button's click does.
const sortMenu = new Popup();

// Closes the "Sort by" menu; tells whether it was open.
function closeSortMenu() {
  const wasOpen = sortMenu.element !== null;
  sortMenu.close();
  return wasOpen;
}

// Opens the "Sort by" menu under `button`. Count waits for the non-null
// values, as the share filters do; `pick` gets "name" or "count".
function openSortMenu(button, order, sharesDone, pick) {
  const menu = document.createElement("div");
  menu.className = "scale-menu sort-menu";
  for (const [key, text, title] of [
    ["name", "Name", "By column name (numbers by value)"],
    ["count", "Count", "Most non-null rows first"],
  ]) {
    const row = document.createElement("button");
    row.type = "button";
    row.className = "scale-menu-item";
    row.dataset.order = key;
    row.classList.toggle("checked", order === key);
    row.textContent = text;
    row.title = order === key ? `${title} (click again for the original order)` : title;
    row.disabled = key === "count" && !sharesDone;
    row.addEventListener("click", () => {
      closeSortMenu();
      pick(key);
    });
    menu.append(row);
  }
  sortMenu.openUnder(menu, button, { align: "left", gap: 2 });
}

// A count of rows in the narrow share column: up to 3 significant digits
// with K, M or B, cut rather than rounded. A count short of the rows that
// still reads as them gets "<", so that only a column of no nulls shows them.
const COMPACT = new Intl.NumberFormat("en", {
  notation: "compact",
  maximumSignificantDigits: 3,
  roundingMode: "trunc",
});

function compactCount(count, rows) {
  const text = COMPACT.format(count);
  return count < rows && text === COMPACT.format(rows) ? `<${text}` : text;
}

// Show the answer's columns, keeping the items when they are the same columns
// in the same order, of the same types and transformations (the answers
// while the shares are counted).
// `placed` is called when one of them is placed (`beginDrag`); `onMenu`
// opens the menu of one at a right click. The mark of a column a join added
// names the joined table, `label`.
function showColumns(list, found, placed, onMenu, label) {
  const items = [...list.children];
  const transforms = found.transforms ?? {};
  const keys = found.columns.map((column) => itemKey(column, transforms[column.name]));
  const same = items.length === keys.length && items.every((item, i) => item.dataset.key === keys[i]);
  if (!same) {
    list.replaceChildren(...found.columns.map((column) => columnItem(column, transforms[column.name], placed, onMenu)));
  }
  for (const mark of list.querySelectorAll(".joined")) mark.title = `Joined: ${label}`;
  for (const mark of list.querySelectorAll(".flag")) {
    const flag = found.flags?.[mark.parentElement.dataset.name];
    if (flag) mark.title = flagTitle(flag);
  }
  for (const mark of list.querySelectorAll(".transformed")) {
    mark.title = `Transform: ${transforms[mark.parentElement.dataset.name]}`;
  }
  found.columns.forEach((column, i) => showShare(list.children[i], column, found.shares, found.rows));
}

// Returns what tells an item of the list apart: the column's name and type,
// and the expression of its last transformation (`undefined` for none).
function itemKey(column, expr) {
  return JSON.stringify([column.name, column.dtype, column.numeric, column.temporal, expr ?? null]);
}

// Returns the item of `column`, transformed last by `expr` (`undefined` for
// a column not transformed).
function columnItem(column, expr, placed, onMenu) {
  const item = document.createElement("div");
  item.className = "column";
  item.draggable = true;
  item.dataset.name = column.name;
  item.dataset.key = itemKey(column, expr);
  const transformed = expr !== undefined;
  const type = document.createElement("span");
  type.className = `column-type ${column.numeric ? "numeric" : "categorical"}`;
  // A temporal column is numeric (`ddviz.compute.temporal`), marked apart.
  type.textContent = column.temporal ? "◷" : column.numeric ? "#" : "A";
  const name = document.createElement("span");
  name.className = "column-name";
  name.textContent = column.name;
  const share = document.createElement("span");
  share.className = "column-share";
  item.append(type, name);
  if (column.joined) item.append(Object.assign(document.createElement("span"), { className: "joined", textContent: "J" }));
  if (column.flag) item.append(Object.assign(document.createElement("span"), { className: "flag", innerHTML: FLAG_ICON }));
  if (transformed) item.append(Object.assign(document.createElement("span"), { className: "transformed", textContent: "T" }));
  item.append(share);
  item.addEventListener("dragstart", (event) => {
    beginDrag({ name: column.name, numeric: column.numeric, temporal: column.temporal, placed });
    event.dataTransfer.setData("text/plain", column.name);
    event.dataTransfer.effectAllowed = "copyMove";
  });
  item.addEventListener("contextmenu", (event) => {
    event.preventDefault();
    const { name, numeric, temporal, flag } = column;
    onMenu(event, { name, numeric, temporal, flag, transformed, placed });
  });
  return item;
}

function showShare(item, column, sharesState, rows) {
  const share = item.querySelector(".column-share");
  if (column.nonnull === null) {
    share.classList.add("unknown");
    share.textContent = sharesState === "pending" ? "…" : "?";
    share.style.removeProperty("--share");
    item.dataset.title = `${column.name} (${column.dtype})`;
  } else {
    share.classList.remove("unknown");
    share.textContent = compactCount(column.nonnull, rows);
    share.style.setProperty("--share", `${column.share * 100}%`);
    item.dataset.title = `${column.name} (${column.dtype}, ${counted(column.nonnull, "non-null row")})`;
  }
  item.title = item.dataset.title;
}
