// After Load, tells once which columns the files of a folder hold with
// different types, and the type all are read as (`GET /api/source`). The
// join dialog (joindialog.js) shows the same of the table to join.
import { counted } from "./plural.js";

// The sentence over the list of `casts` of `files` files.
export function castsText(files, casts) {
  return `${counted(casts.length, "column")} ${casts.length === 1 ? "has" : "have"} different types across ${counted(files, "file")}; each is read as one common type.`;
}

// The rows of the list: the column, its types in the files and the type read.
export function castRows(casts) {
  return casts.map((cast) => {
    const row = document.createElement("tr");
    for (const text of [cast.name, cast.dtypes.join(", "), cast.dtype]) {
      const cell = document.createElement("td");
      cell.textContent = text;
      row.append(cell);
    }
    return row;
  });
}

// Opens `dialog` with the columns cast of `found`, the answer of
// `GET /api/source`; nothing when none were.
export function showCasts(dialog, found) {
  if (!found.casts.length) return;
  dialog.querySelector(".casts-text").textContent = castsText(found.files, found.casts);
  dialog.querySelector("tbody").replaceChildren(...castRows(found.casts));
  dialog.showModal();
}
