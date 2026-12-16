// The graph tab the page's requests of results are for (docs/spec/ui-state.md,
// "グラフのタブ"): the server keeps the results of each tab apart
// (`ddviz.server.results.TabResults`), and every request that reads or
// replaces them names the tab shown: in the header `TAB_HEADER`, or, for the
// table's requests, whose large table sends no header of the page's, in the
// URL's query (`?tab=<id>`). The browser's page has no tabs: its requests
// name none, which the server takes as the tab "".

// The header naming the tab (`ddviz.server.models.TAB_HEADER`).
export const TAB_HEADER = "X-Ddviz-Tab";

let shown = "";

// Sets the tab the requests made from now on are for: its id, or null for none.
export function setRequestTab(id) {
  shown = id === null ? "" : String(id);
}

// Returns `headers` with the header that names the tab shown, if any.
export function tabHeaders(headers = {}) {
  return shown ? { ...headers, [TAB_HEADER]: shown } : headers;
}

// Returns the query parameters that name the tab shown: `{tab}`, or none.
export function tabParams() {
  return shown ? { tab: shown } : {};
}

// Returns `path` with the tab shown in its query (`tabParams`).
export function tabUrl(path) {
  if (!shown) return path;
  const query = new URLSearchParams(tabParams()).toString();
  return `${path}${path.includes("?") ? "&" : "?"}${query}`;
}
