/*
 * The Viewer's page: mounts the large table and its column index, the
 * title bar's `…` menu (app_menu.js) with the transforms' dialogs (which
 * make the table again after a transform; its Join… is off while a join is
 * in the list; its Save as… writes the table to a file), the window's
 * commands and the .parquet association (pywebview's JS API, which only the
 * window has; those items show only there), the index's `Added columns
 * only`, the right-click menu of a column (column_menu.js) whose Transform
 * column… replaces its values by an expression and whose Remove removes the
 * transform that added or last replaced a column, the expression filter of
 * the rows (its Filter rows by expression… dialog and the line above the
 * table that tells it; set again on the table made again after a
 * transform, and dropped with a message when the table refuses it), and the
 * message shown once above the table.
 */
import { mountColumnIndex } from "/large/column_index.js";
import { mountLargeTable } from "/large/large_table.js";
import { describeTransform, transformsByColumn } from "/static/added_columns.js";
import { associationItem, mountAppMenu } from "/static/app_menu.js";
import { mountColumnMenu } from "/static/column_menu.js";
import { DuplicateDialog, noticeText } from "/static/duplicate_dialog.js";
import { ExpressionDialog } from "/static/expression_dialog.js";
import { JoinDialog, joinNoticeText, joinOff } from "/static/join_dialog.js";
import { mountRowFilter } from "/static/row_filter.js";
import { SaveDialog, savedText } from "/static/save_dialog.js";
import { mountTransformNotice } from "/static/transform_notice.js";
import { failureText, refusalText, send } from "/static/transform_send.js";

const TRANSFORMS_URL = "/api/transforms";

// Calls `call(api)` on the window's API (ddviewer.desktop.window._Api);
// nothing outside the window. Returns nothing.
function onWindow(call) {
  const api = window.pywebview?.api;
  if (api) {
    call(api);
  }
}

// The transforms listed last (`GET /api/transforms`), and the transform
// that added each column or replaced it last, by its name.
let byColumn = new Map();
// The names of the shown table's columns, in its order, once it has them
// (the right-click menu finds a column's name by its position).
let names = [];
// The `Added columns only` checkbox, above the index.
const addedOnly = document.getElementById("added-only");
// The expression filtering the rows (as the table keeps it: no surrounding
// white space), or null.
let rowFilter = null;

// Mounts the table and its index, the table filtered by `rowFilter`;
// returns their handles. An added column's index item tells, in its title,
// the transform that added it.
function mountTable() {
  const table = mountLargeTable(document.getElementById("table"), {
    infoUrl: "/api/table/info",
    readUrl: "/api/table/read",
    statsUrl: "/api/table/stats",
    cancelUrl: "/api/table/cancel",
    onError: filterRefused,
  });
  if (rowFilter !== null) {
    table.setExpressionFilter(rowFilter);
  }
  // The table always fills its area, so the index always jumps (docs/viewer-spec.md).
  const index = mountColumnIndex(document.getElementById("index"), table, {
    jumpable: true,
    describe: (column) => {
      const transform = byColumn.get(column.name);
      return transform ? describeTransform(transform) : null;
    },
  });
  return { table, index };
}

let shown = mountTable();

// Makes the table and its index again, as the transforms changed its
// columns: its sort, column filters and scroll start over, and the expression
// filter of the rows is set on it again. Returns the new table.
function remount() {
  shown.index.destroy();
  shown.table.destroy();
  names = [];
  shown = mountTable();
  return shown.table;
}

// Returns the names of the shown table's columns, in its order, once it
// has them; keeps them in `names`.
async function columnNames() {
  const { table } = shown;
  const info = await table.ready;
  if (table === shown.table) {
    names = info.columns.map((column) => column.name);
  }
  return info.columns.map((column) => column.name);
}

// Lists the index's columns as the transforms and `Added columns only` say:
// only the added ones while it is checked (off, and unchecked, without
// any); every column else. Draws the items again, their titles too.
// Returns nothing.
async function showIndex() {
  addedOnly.disabled = byColumn.size === 0;
  if (addedOnly.disabled) {
    addedOnly.checked = false;
  }
  const { index } = shown;
  const columns = await columnNames();
  if (!addedOnly.checked) {
    index.setShown(null);
    return;
  }
  index.setShown(columns.flatMap((name, position) => (byColumn.has(name) ? [position] : [])));
}

// Reads the transforms again: turns Join… off while the list has a join
// (one at a time) and lists the index as they say. Returns nothing.
async function refreshTransforms() {
  try {
    const answer = await send("GET", TRANSFORMS_URL);
    if (answer.status === 200) {
      const { transforms } = answer.data;
      byColumn = transformsByColumn(transforms);
      menu.setOff("join", joinOff(transforms));
    }
  } catch {
    // The next transform's refusal tells it.
  }
  await showIndex();
}

// Makes the table again and moves to the first of the `columns` added or
// replaced, marking its header; reads the transforms again. Returns nothing.
async function showAdded(columns) {
  const table = remount();
  refreshTransforms();
  const info = await table.ready;
  const position = info.columns.map((column) => column.name).lastIndexOf(columns[0]);
  if (position >= 0) {
    table.scrollToColumn(position, { highlight: true });
  }
}

// Removes `transform` (all the columns it added): makes the table again,
// or tells above the table why it could not. Returns nothing.
async function removeTransform(transform) {
  notice.clear();
  let answer;
  try {
    answer = await send("DELETE", `${TRANSFORMS_URL}/${transform.id}`);
  } catch (error) {
    notice.show(failureText(error));
    return;
  }
  if (answer.status !== 204) {
    notice.show(refusalText(answer));
    return;
  }
  remount();
  await refreshTransforms();
}

const menu = mountAppMenu(document.getElementById("titlebar"), [
  { name: "open-file", text: "Open file…", windowOnly: true, open: () => onWindow((api) => api.open_new("file")) },
  { name: "open-folder", text: "Open folder…", windowOnly: true, open: () => onWindow((api) => api.open_new("folder")) },
  { name: "open-in-ddviz", text: "Open in ddviz", windowOnly: true, open: () => onWindow((api) => api.open_in_ddviz()) },
  "separator",
  { name: "expression", text: "Add column by expression…", runs: true, open: () => expressionDialog.open() },
  { name: "duplicate", text: "Flag duplicates…", runs: true, open: () => duplicateDialog.open() },
  { name: "join", text: "Join…", runs: true, open: () => joinDialog.open() },
  { name: "filter", text: "Filter rows by expression…", open: () => filterDialog.open(rowFilter) },
  "separator",
  { name: "save", text: "Save as…", runs: true, open: () => saveDialog.open() },
  "separator",
  associationItem(),
]);
// The message shown once: the next transform, or a removal, clears it.
const notice = mountTransformNotice(document.getElementById("notice"));
// The line telling the expression filtering the rows, above the message.
const filterLine = mountRowFilter(document.getElementById("row-filter"), {
  edit: () => filterDialog.open(rowFilter),
  clear: () => setRowFilter(null),
});

// Filters the table's rows by the expression `text` (null or a blank text:
// every row) and tells it above the table; returns nothing.
function setRowFilter(text) {
  rowFilter = text === null || text.trim() === "" ? null : text.trim();
  if (rowFilter === null) {
    filterLine.hide();
  } else {
    filterLine.show(rowFilter);
  }
  shown.table.setExpressionFilter(rowFilter);
}

// The table refused the expression filter (it reads a column removed, for
// one) and went back without it: drops it and tells why above the table.
// Returns nothing.
function filterRefused(message) {
  rowFilter = null;
  filterLine.hide();
  notice.show(`The expression filter was cleared: ${message}`);
}

// Turns the menu's items off while a transform runs, and clears the
// message when one starts; returns nothing.
function running(on) {
  menu.setRunning(on);
  if (on) notice.clear();
}

const expressionDialog = new ExpressionDialog({
  created: ({ columns }) => showAdded(columns),
  running,
});
const replaceDialog = new ExpressionDialog({
  created: ({ columns }) => showAdded(columns),
  running,
  mode: "replace",
});
const duplicateDialog = new DuplicateDialog({
  created: ({ columns, duplicated }) => {
    notice.show(noticeText(columns[0], duplicated));
    showAdded(columns);
  },
  running,
});
const joinDialog = new JoinDialog({
  created: (made) => {
    notice.show(joinNoticeText(made));
    showAdded(made.columns);
  },
  running,
});
const filterDialog = new ExpressionDialog({
  mode: "filter",
  applied: setRowFilter,
  cleared: () => setRowFilter(null),
});
const saveDialog = new SaveDialog({
  saved: (written) => notice.show(savedText(written)),
  running,
});

addedOnly.addEventListener("change", showIndex);
mountColumnMenu([document.getElementById("table"), document.getElementById("index")], {
  nameOf: (position) => names[position],
  transformOf: (position) => byColumn.get(names[position]) ?? null,
  transformColumn: (name) => replaceDialog.open(name),
  remove: removeTransform,
});

refreshTransforms();
