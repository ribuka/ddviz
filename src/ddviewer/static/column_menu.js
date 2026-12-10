/*
 * The menu of a column (docs/viewer-spec.md, "画面"): a right-click on a
 * header cell of the table or on an item of the column index opens it for
 * that column (their `data-column`, the column's position), in place of the
 * browser's own menu. Its one item, `Remove`, removes the transform that
 * added the column (all of a join's columns with it); it is off for the
 * columns of the dataset.
 */
import { PopupMenu } from "/static/app_menu.js";

// The tooltip of `Remove` on a column that no transform added.
export const REMOVE_OFF = "Only added columns can be removed.";
// The elements a right-click opens the menu of: a header cell, an index item.
const COLUMN = ".dt-large-colhead[data-column], .dt-large-index-item[data-column]";

// Returns the items of the menu of a column added by `transform` (its
// listing of `GET /api/transforms`; null for a column of the dataset):
// `Remove`, which calls `remove(transform)`, off without a transform.
export function columnEntries(transform, remove) {
  const off = transform === null;
  return [{ name: "remove", text: "Remove", off, title: off ? REMOVE_OFF : null, run: () => remove(transform) }];
}

// Opens the menu of a column on a right-click in one of `areas` (the
// table, the index). `transformOf(position)` returns the transform that
// added the column at `position`, or null; `remove(transform)` removes it.
// Returns nothing.
export function mountColumnMenu(areas, { transformOf, remove }) {
  const menu = new PopupMenu("Column");
  for (const area of areas) {
    area.addEventListener("contextmenu", (event) => {
      const column = event.target.closest(COLUMN);
      if (column === null) {
        return;
      }
      event.preventDefault();
      const transform = transformOf(Number(column.dataset.column));
      menu.show(columnEntries(transform, remove), event.clientX, event.clientY);
    });
  }
}
