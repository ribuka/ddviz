// Table of the selected rows, or of every row, in a drawer over the bottom
// of the plot area. The drawer lies over the figure and never changes the
// plot area's size, so opening it or dragging its edge aggregates nothing.
//
// The table is awesome-datatable's large table (`mountLargeTable`, served
// under /static/large): every selected row and every column of the data,
// the plot's columns first, scrolled both ways, with a menu per column (its
// summary over the rows shown, a sort and a filter within the table).
// Without a selection, the activity bar's table button shows every row that
// passes the page's local filter instead (`showAll`, Issue #545), its
// columns in the input's order, in the same drawer: the server registers
// the filter and numbers it (`POST /api/table/all`), and the table's URLs
// carry that number, so that the server refuses the requests of an older
// one. A selection shows its rows instead; the bar's ⋮ menu acts on the
// selected rows only (`selectionmenu.js`), so its items are off there.
// It reads its columns, cells and summaries from the server
// (`/api/table/*`, `ddviz.server.api_table`), which runs a task for each
// request; its worker of the reads stays to answer the next read fast, and
// the drawer tells the server once it is hidden (`POST /api/table/hide`),
// so that the worker stops and gives its memory back (Issue #630). This
// module keeps the drawer: its bar (the ⋮ button, the title, ▲ and ▼;
// Issue #662), its three heights, the opener of the folded drawer
// (Issue #474), and the note shown while the plot's data is
// written: the server holds the table's requests until the export ends
// (Issue #194). A new selection mounts a new table; a selection shown while
// the drawer is folded is mounted when it opens, so that nothing is read
// meanwhile.
// Maximized, the drawer covers the whole builder, not the plot area only
// (Issue #629): the zones, the corner buttons and the right column too.
// Load opens the table of every row so (`startAll`) in a browser; the
// window's Table tab shows it so, its height fixed (`setFixed`).
// Maximized, the table jumps to a column clicked in the column list
// (`jumpTo`, Issue #509): the column list orders the columns otherwise, so
// the server tells the column's position (`GET /api/table/position`), and
// the table scrolls it right of the row numbers and lights its header.
import { mountLargeTable } from "../large/large_table.js";
import { attachDrag } from "./dragresize.js";
import { counted } from "./plural.js";
import { tabHeaders, tabParams } from "./tabrequest.js";

const MIN_HEIGHT = 80;
// Heights of the drawer, lowest first: folded (hidden, `opener` shown), the
// height it was given (by dragging its edge), and the whole builder. ▲ and
// ▼ step through them.
const STATES = ["collapsed", "open", "maximized"];
const TITLES = {
  up: { open: "Fill the plot area" },
  down: { open: "Fold the table", maximized: "Back to the previous height" },
};
// Where a large table reads (`ddviz.server.api_table`). Each table numbers
// its requests from 1, so its reads, summaries and cancels name the table
// (`table`): the cancel of a table destroyed never reaches a request of the
// next one. `params` tell the table of every row (`{mode, generation}`),
// none the table of the selected rows.
export function tableUrls(table, params = {}) {
  const query = (more) => {
    const text = new URLSearchParams({ ...more, ...params }).toString();
    return text ? `?${text}` : "";
  };
  return {
    infoUrl: `/api/table/info${query({})}`,
    readUrl: `/api/table/read${query({ table })}`,
    statsUrl: `/api/table/stats${query({ table })}`,
    cancelUrl: `/api/table/cancel${query({ table })}`,
  };
}
// Tells the server that the drawer is hidden: it stops the table's worker
// (`ddviz.server.tableidle`). The answer carries nothing.
function tellHidden() {
  fetch("/api/table/hide", { method: "POST" }).catch((error) => console.error(error));
}

// Returns the JSON of a request's answer; throws for an answer not ok.
async function fetchJson(url, init) {
  const response = await fetch(url, init);
  if (!response.ok) throw new Error(`${response.status} ${await response.text()}`);
  return response.json();
}

// Names this page's tables apart from those of a page loaded before.
const PAGE = Math.random().toString(36).slice(2);

// Why the items of the ⋮ menu are off in the table of every row
// (`selectionFlagBlocked`'s words without a selection).
export const NO_SELECTION = "No selection";

// Returns the bar's title of a table: `kind` "selection" or "all", `rows`
// its rows. The selected rows' count, `n rows selected`; none for every row
// (the footer has the rows of the whole data, the opener those of the
// table).
export function tableTitle(kind, rows) {
  if (kind !== "selection") return "";
  return `${counted(rows, "row")} selected`;
}

// Returns the label of the opener of a folded table (`tableTitle`'s
// arguments).
export function openerLabel(kind, rows, filtered) {
  const count = rows === null ? "rows" : counted(rows, "row");
  if (kind === "selection") return `Open the table of the selected ${count}`;
  return filtered ? `Open the table of the filtered ${count}` : "Open the table of all rows";
}

export class SelectionTable {
  // `opener` is the button that opens the folded drawer (`#table-open`),
  // outside it. `area` is the plot area (`#stage`) whose height bounds the
  // drawer at its own height. `mount` shows the large table in an element
  // (`mountLargeTable`); tests give their own.
  constructor(root, opener, area, mount = mountLargeTable) {
    this.root = root;
    this.opener = opener;
    this.area = area;
    this.mount = mount;
    this.title = root.querySelector(".table-title");
    // Opens the menu of what the selected rows can do under the button; set
    // by the app (`selectionmenu.js`), which asks each item's reason as it
    // opens.
    this.menu = root.querySelector(".table-menu");
    this.onMenu = () => {};
    // The element the large table fills.
    this.body = root.querySelector(".table-body");
    this.up = root.querySelector(".table-up");
    this.down = root.querySelector(".table-down");
    // Called when whether the table can jump to a column (`jumpable`) may
    // have changed (`setState`, `show`): the app follows it with the column
    // list's clicks.
    this.onJumpable = () => {};
    // Called when whether the drawer shows, folded or not, may have changed
    // (`setState`, `show`): the activity bar follows it (`opened`).
    this.onState = () => {};
    // Bumped by every jump, so that only the latest click's answer scrolls.
    this.jumpToken = 0;
    // Shown while the plot's data is written and the table is open: its
    // requests wait for the export meanwhile (`exportChanged`).
    this.wait = root.querySelector(".table-wait");
    // Whether the page's export runs (`Saves.running`); set by the app.
    this.exporting = () => false;
    this.state = "open";
    // Whether the drawer's height is fixed (the window's Table tab): ▲, ▼
    // and the top edge are hidden (`setFixed`).
    this.fixed = false;
    // Whether the drawer is still maximized as Load opened it (`startAll`),
    // its height not changed since.
    this.started = false;
    // What the drawer shows: "selection" (the selected rows) or "all"
    // (every row that passes the local filter, `showAll`).
    this.kind = "selection";
    this.rows = 0;
    // The table of every row's local filter, and the URL's parameters of
    // its requests once the server registered it (null before).
    this.allFilters = [];
    this.allParams = null;
    // The large table shown (its handle), or null, and the tables mounted.
    this.large = null;
    // The scroll the next table mounted goes to (`putPlace`), or null.
    this.scroll = null;
    this.mounted = 0;
    // Bumped by every new selection, so that late answers are dropped.
    this.generation = 0;
    this.up.addEventListener("click", () => this.step(1));
    this.opener.addEventListener("click", () => this.step(1));
    this.down.addEventListener("click", () => this.step(-1));
    this.menu.addEventListener("click", () => this.onMenu(this.menu));
    this.attachResize(root.querySelector(".table-resize"));
  }

  // Drags the drawer's top edge; the drawer covers more or less of the plot.
  // The large table reads the rows that come into view by itself.
  attachResize(handle) {
    attachDrag(handle, (event) => {
      const startY = event.clientY;
      const limit = this.area.clientHeight;
      // Dragging the edge of a maximized table, which covers the whole
      // builder, sizes it from the whole plot area.
      const startHeight = Math.min(this.root.offsetHeight, limit);
      this.root.style.height = `${startHeight}px`;
      this.setState("open");
      return {
        move: (e) => {
          const height = Math.min(Math.max(startHeight + startY - e.clientY, MIN_HEIGHT), limit);
          this.root.style.height = `${height}px`;
        },
        // A cancelled drag leaves the size where it was dragged to.
        end: () => {},
      };
    });
  }

  // Raises (1) or lowers (-1) the drawer by one of `STATES`.
  // The focus on the button pressed follows to the button that undoes it
  // when the press hides that button (folding, or opening from the opener).
  step(by) {
    const i = STATES.indexOf(this.state) + by;
    if (i < 0 || i >= STATES.length) return;
    const focused = document.activeElement;
    this.setState(STATES[i]);
    if (this.state === "collapsed" && this.root.contains(focused)) this.opener.focus();
    else if (focused === this.opener) this.down.focus();
  }

  // The drawer covers more or less of the plot area, which keeps its size,
  // so nothing is aggregated again. Folding stops the read on its way (the
  // table stays, and reads its place again when opened); opening mounts the
  // table of a selection shown while folded.
  setState(state) {
    this.state = state;
    this.started = false;
    this.root.classList.toggle("collapsed", state === "collapsed");
    this.root.classList.toggle("maximized", state === "maximized");
    this.up.disabled = state === "maximized";
    this.down.disabled = state === "collapsed";
    this.up.title = TITLES.up[state] ?? "";
    this.down.title = TITLES.down[state] ?? "";
    this.showOpener();
    if (state === "collapsed") this.large?.cancel();
    else this.mountShown();
    this.exportChanged();
    this.onJumpable();
    this.onState();
  }

  // Shows the large table in the drawer, unless it is shown already, the
  // drawer is hidden or folded, or the server has not registered the table
  // of every row yet. A scroll kept (`putPlace`) goes on once it is ready.
  mountShown() {
    if (this.large !== null || this.root.hidden || this.state === "collapsed") return;
    const params = this.params();
    if (params === null) return;
    const large = this.mount(this.body, tableUrls(`${PAGE}-${++this.mounted}`, { ...params, ...tabParams() }));
    this.large = large;
    const scroll = this.scroll;
    if (!scroll) return;
    this.scroll = null;
    large.ready
      ?.then(() => {
        const scroller = this.body.querySelector(".dt-large-scroll");
        if (this.large !== large || !scroller) return;
        scroller.scrollTop = scroll.top;
        scroller.scrollLeft = scroll.left;
      })
      .catch(() => {});
  }

  // Fixes the drawer's height, or lets it change again (`fixed`): fixed,
  // ▲, ▼ and the top edge that drags it are hidden.
  setFixed(fixed) {
    this.fixed = fixed;
    this.root.classList.toggle("fixed", fixed);
  }

  // Returns what the drawer shows and how, for a tab left
  // (docs/spec/ui-state.md, "グラフのタブ"): whether it is hidden, of the
  // selected rows or of every row, its state, whether its height is fixed,
  // its height, its scroll, and the table of every row the server
  // registered for the tab (`all`: its filter, the URL's parameters and its
  // rows), or null.
  place() {
    const scroller = this.large ? this.body.querySelector(".dt-large-scroll") : null;
    const registered = this.kind === "all" && this.allParams !== null;
    return {
      hidden: this.root.hidden,
      kind: this.kind,
      state: this.state,
      fixed: this.fixed,
      started: this.started,
      height: this.root.style.height,
      scroll: scroller ? { top: scroller.scrollTop, left: scroller.scrollLeft } : null,
      all: registered ? { filters: this.allFilters, params: this.allParams, rows: this.rows } : null,
    };
  }

  // Puts the drawer back as `place()` had it, once hidden: the table of
  // every row shows again with `filters`, from its registration when it is
  // of those (the server keeps it for the tab), the table of the selected
  // rows waits for its selection (`show`). The scroll goes on with the
  // table mounted next.
  putPlace(place, filters) {
    this.root.style.height = place.height;
    this.scroll = place.scroll;
    this.setFixed(place.fixed);
    this.setState(place.state);
    this.started = place.started;
    if (place.hidden || place.kind !== "all") return;
    if (place.all && JSON.stringify(place.all.filters) === JSON.stringify(filters)) this.showRegistered(place.all);
    else this.showAll(filters);
  }

  // Shows the table of every row the server registered (`place().all`)
  // from the top, at the drawer's height, without registering it again.
  showRegistered({ filters, params, rows }) {
    this.generation++;
    this.unmount();
    this.kind = "all";
    this.allFilters = filters;
    this.allParams = params;
    this.rows = rows;
    this.root.hidden = false;
    this.updateTitle();
    this.shown();
    this.mountShown();
  }

  // The URL's parameters of the table's requests: none for the selected
  // rows, those of the registration for every row (null before it).
  params() {
    return this.kind === "all" ? this.allParams : {};
  }

  // Whether the drawer shows, at its height or maximized: the activity
  // bar's table button is pressed meanwhile.
  opened() {
    return !this.root.hidden && this.state !== "collapsed";
  }

  // Whether the drawer holds the table of every row, folded or not.
  showsAll() {
    return !this.root.hidden && this.kind === "all";
  }

  // The activity bar's table button (Issue #545): an open drawer folds (the
  // selected rows, as ▼ does) or hides (every row); a folded one opens at
  // its height; a hidden one opens at its height on every row passing
  // `filters` unless there is a selection (`selected`), whose table shows
  // once its rows come.
  toggle(selected, filters) {
    if (this.opened()) {
      if (this.kind === "all") this.hide();
      else this.setState("collapsed");
    } else if (!this.root.hidden) {
      this.setState("open");
    } else if (!selected) {
      this.setState("open");
      this.showAll(filters);
    }
  }

  // Load (Issue #629): opens the table of every row passing `filters`
  // maximized, over the whole builder, as the bar's table button pressed
  // then ▲ would. Returns `showAll`'s promise.
  startAll(filters) {
    this.setState("maximized");
    this.started = true;
    return this.showAll(filters);
  }

  // Removes the large table, cancelling what it reads.
  unmount() {
    this.large?.destroy();
    this.large = null;
  }

  // Tells whether a click in the column list jumps to its column: only on
  // a shown table that covers the whole builder.
  jumpable() {
    return !this.root.hidden && this.state === "maximized";
  }

  // Scrolls the column `name` right of the row numbers and lights its
  // header for a moment; does nothing unless `jumpable`. An answer is
  // dropped when a later jump, a new selection, or a change of height came
  // first; a name the table lacks (404) or a selection gone (409) does
  // nothing. The table scrolls once it has its columns.
  async jumpTo(name) {
    if (!this.jumpable()) return;
    const params = this.params();
    if (params === null) return;
    const token = ++this.jumpToken;
    const generation = this.generation;
    const current = () => token === this.jumpToken && generation === this.generation && this.jumpable();
    let body;
    try {
      const response = await fetch(`/api/table/position?${new URLSearchParams({ column: name, ...params })}`, {
        headers: tabHeaders(),
      });
      if (response.status === 404 || response.status === 409) return;
      if (!response.ok) throw new Error(`${response.status} ${await response.text()}`);
      body = await response.json();
      await this.large?.ready;
    } catch (error) {
      if (current()) console.error(error);
      return;
    }
    if (!current()) return;
    this.large?.scrollToColumn(body.position, { highlight: true });
  }

  // Reads the rows shown again, after the values of a column changed
  // (docs/spec/flags.md, "列の置き換え"): every row registered again with its
  // filter, or the selection's rows mounted again; nothing while hidden.
  reload() {
    if (this.root.hidden) return;
    if (this.kind === "all") {
      this.showAll(this.allFilters);
      return;
    }
    this.generation++;
    this.unmount();
    this.mountShown();
  }

  // Shows a new selection of `rows` rows from the top; null hides the table.
  show(rows) {
    this.generation++;
    this.unmount();
    this.kind = "selection";
    if (rows === null) {
      if (!this.root.hidden) tellHidden();
      this.root.hidden = true;
    } else {
      this.rows = rows;
      this.root.hidden = false;
      this.updateTitle();
      this.mountShown();
    }
    this.shown();
  }

  // Hides the drawer of every row. Still maximized as Load opened it, the
  // drawer goes back to its height: the next table, of a selection made on
  // the graph, opens there as before Issue #629, not over the whole builder.
  hide() {
    const started = this.started;
    this.show(null);
    if (started) this.setState("open");
  }

  // Shows every row that passes the local filter `filters` from the top,
  // at the drawer's height (folded, it stays so): registers them with the
  // server, then reads the table's rows, then mounts the table. A selection
  // or another table shown before the answers drops them.
  async showAll(filters) {
    const generation = ++this.generation;
    this.unmount();
    this.kind = "all";
    this.allFilters = filters;
    this.allParams = null;
    this.rows = null;
    this.root.hidden = false;
    this.updateTitle();
    this.shown();
    const current = () => generation === this.generation;
    let params;
    let rows;
    try {
      const registered = await fetchJson("/api/table/all", {
        method: "POST",
        headers: tabHeaders({ "Content-Type": "application/json" }),
        body: JSON.stringify({ filters }),
      });
      if (!current()) return;
      params = { mode: "all", generation: String(registered.generation) };
      rows = (await fetchJson(`/api/table/info?${new URLSearchParams(params)}`, { headers: tabHeaders() })).total_rows;
    } catch (error) {
      if (current()) console.error(error);
      return;
    }
    if (!current()) return;
    this.allParams = params;
    this.rows = rows;
    this.updateTitle();
    this.showOpener();
    this.mountShown();
  }

  // Follows what the drawer shows with the opener, the note of the export,
  // and the app's column list and activity bar.
  shown() {
    this.showOpener();
    this.exportChanged();
    this.onJumpable();
    this.onState();
  }

  // Whether a condition of the local filter picks the rows of every row.
  filtered() {
    return this.kind === "all" && this.allFilters.length > 0;
  }

  // The opener stands in for the folded drawer.
  showOpener() {
    this.opener.hidden = this.root.hidden || this.state !== "collapsed";
    const label = openerLabel(this.kind, this.rows, this.filtered());
    this.opener.title = label;
    this.opener.setAttribute("aria-label", label);
  }

  // The bar's title.
  updateTitle() {
    this.title.textContent = tableTitle(this.kind, this.rows);
  }

  // An export of the plot's data has started or ended: the note says the
  // table waits for it while the table is shown and open.
  exportChanged() {
    this.wait.hidden = !(this.exporting() && !this.root.hidden && this.state !== "collapsed");
  }
}
