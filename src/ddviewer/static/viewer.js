/*
 * The Viewer's page: mounts the large table and its column index, the
 * Transform menu with its dialogs (which make the table again after a
 * transform; its Join… is off while a join is in the list; its Save as…
 * writes the table to a file) and the message shown once above the table, and sends the toolbar's buttons and its menu to the window
 * (pywebview's JS API, which only the window has; they show only there).
 */
import { mountColumnIndex } from "/large/column_index.js";
import { mountLargeTable } from "/large/large_table.js";
import { AddedColumnsDialog } from "/static/added_columns_dialog.js";
import { mountAssociationMenu } from "/static/association_menu.js";
import { DuplicateDialog, noticeText } from "/static/duplicate_dialog.js";
import { ExpressionDialog } from "/static/expression_dialog.js";
import { JoinDialog, joinNoticeText, joinOff } from "/static/join_dialog.js";
import { SaveDialog, savedText } from "/static/save_dialog.js";
import { mountTransformMenu } from "/static/transform_menu.js";
import { mountTransformNotice } from "/static/transform_notice.js";
import { send } from "/static/transform_send.js";

// What each toolbar button calls on the window's API (ddviewer.desktop.window._Api).
const ACTIONS = {
  "open-file": (api) => api.open_new("file"),
  "open-folder": (api) => api.open_new("folder"),
  "open-in-ddviz": (api) => api.open_in_ddviz(),
};

// Mounts the table and its index; returns their handles.
function mountTable() {
  const table = mountLargeTable(document.getElementById("table"), {
    infoUrl: "/api/table/info",
    readUrl: "/api/table/read",
    statsUrl: "/api/table/stats",
    cancelUrl: "/api/table/cancel",
  });
  // The table always fills its area, so the index always jumps (docs/viewer-spec.md).
  const index = mountColumnIndex(document.getElementById("index"), table, { jumpable: true });
  return { table, index };
}

let shown = mountTable();

// Makes the table and its index again, as the transforms changed its
// columns: its sort, filters and scroll start over. Returns the new table.
function remount() {
  shown.index.destroy();
  shown.table.destroy();
  shown = mountTable();
  return shown.table;
}

// Makes the table again and moves to the first of the `columns` added,
// marking its header; returns nothing.
async function showAdded(columns) {
  const table = remount();
  const info = await table.ready;
  const position = info.columns.map((column) => column.name).lastIndexOf(columns[0]);
  if (position >= 0) {
    table.scrollToColumn(position, { highlight: true });
  }
}

const menu = mountTransformMenu(document.getElementById("transform"), [
  { name: "expression", text: "Add column by expression…", open: () => expressionDialog.open() },
  { name: "duplicate", text: "Flag duplicates…", open: () => duplicateDialog.open() },
  { name: "join", text: "Join…", open: () => joinDialog.open() },
  "separator",
  { name: "save", text: "Save as…", open: () => saveDialog.open() },
  { name: "added", text: "Added columns…", open: () => addedDialog.open() },
]);
// The message shown once: the next transform, or a removal, clears it.
const notice = mountTransformNotice(document.getElementById("notice"));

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
    refreshJoin();
  },
  running,
});
const saveDialog = new SaveDialog({
  saved: (written) => notice.show(savedText(written)),
  running,
});
const addedDialog = new AddedColumnsDialog({
  changed: () => {
    notice.clear();
    remount();
    refreshJoin();
  },
});

// Turns Join… off while the list has a join (one at a time), as the
// server lists the transforms; returns nothing.
async function refreshJoin() {
  try {
    const answer = await send("GET", "/api/transforms");
    if (answer.status === 200) {
      menu.setOff("join", joinOff(answer.data.transforms));
    }
  } catch {
    // The join's refusal tells it.
  }
}

refreshJoin();

for (const button of document.querySelectorAll(".viewer-toolbar [data-action]")) {
  button.addEventListener("click", () => {
    const api = window.pywebview?.api;
    if (api) {
      ACTIONS[button.dataset.action](api);
    }
  });
}

// The menu at the toolbar's right end (the .parquet association).
mountAssociationMenu(document.getElementById("menu"));
