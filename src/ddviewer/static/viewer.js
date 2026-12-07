/*
 * The Viewer's page: mounts the large table and its column index, and sends
 * the toolbar's buttons to the window (pywebview's JS API, which only the
 * window has; the buttons show only there).
 */
import { mountColumnIndex } from "/large/column_index.js";
import { mountLargeTable } from "/large/large_table.js";

// What each toolbar button calls on the window's API (ddviewer.desktop.window._Api).
const ACTIONS = {
  "open-file": (api) => api.open_new("file"),
  "open-folder": (api) => api.open_new("folder"),
  "open-in-ddviz": (api) => api.open_in_ddviz(),
};

const table = mountLargeTable(document.getElementById("table"), {
  infoUrl: "/api/table/info",
  readUrl: "/api/table/read",
  statsUrl: "/api/table/stats",
  cancelUrl: "/api/table/cancel",
});
// The table always fills its area, so the index always jumps (docs/viewer-spec.md).
mountColumnIndex(document.getElementById("index"), table, { jumpable: true });

for (const button of document.querySelectorAll("[data-action]")) {
  button.addEventListener("click", () => {
    const api = window.pywebview?.api;
    if (api) {
      ACTIONS[button.dataset.action](api);
    }
  });
}
