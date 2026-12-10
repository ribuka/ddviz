/*
 * The menu of a column (docs/viewer-spec.md, "画面"): a right-click on a
 * header cell of the table or on an item of the column index opens it for
 * that column (their `data-column`, the column's position), in place of the
 * browser's own menu. `Transform column…` opens the dialog that replaces the
 * column's values by an expression; `Remove` removes the transform that
 * added the column, or replaced it last (all of a join's columns with it);
 * it is off for the columns of the dataset not replaced.
 */
import { PopupMenu } from "/static/app_menu.js";

// The tooltip of `Remove` on a column that no transform added or replaced.
export const REMOVE_OFF = "Only added or transformed columns can be removed.";
// The elements a right-click opens the menu of: a header cell, an index item.
const COLUMN = ".dt-large-colhead[data-column], .dt-large-index-item[data-column]";

// Returns the items of the menu of the column `name`, added or replaced
// last by `transform` (its listing of `GET /api/transforms`; null for a
// column of the dataset not replaced): `Transform column…`, which calls
// `transformColumn(name)`, and `Remove`, which calls `remove(transform)`,
// off without a transform.
export function columnEntries(name, transform, { transformColumn, remove }) {
  const off = transform === null;
  // The name is not known until the table told its columns.
  const unnamed = name === undefined || name === null;
  return [
    { name: "transform", text: "Transform column…", off: unnamed, title: null, run: () => transformColumn(name) },
    { name: "remove", text: "Remove", off, title: off ? REMOVE_OFF : null, run: () => remove(transform) },
  ];
}

// Opens the menu of a column on a right-click in one of `areas` (the
// table, the index). `nameOf(position)` returns the name of the column at
// `position`, `transformOf(position)` the transform that added it or
// replaced it last, or null; `transformColumn(name)` opens the dialog that
// replaces it, `remove(transform)` removes the transform. Returns nothing.
export function mountColumnMenu(areas, { nameOf, transformOf, transformColumn, remove }) {
  const menu = new PopupMenu("Column");
  for (const area of areas) {
    area.addEventListener("contextmenu", (event) => {
      const column = event.target.closest(COLUMN);
      if (column === null) {
        return;
      }
      event.preventDefault();
      const position = Number(column.dataset.column);
      const entries = columnEntries(nameOf(position), transformOf(position), { transformColumn, remove });
      menu.show(entries, event.clientX, event.clientY);
    });
  }
}
