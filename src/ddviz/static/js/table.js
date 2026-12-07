// Table of the selected rows, in a drawer over the bottom of the plot area.
// The drawer lies over the figure and never changes the plot area's size,
// so opening it or dragging its edge aggregates nothing.
//
// The table is awesome-datatable's large table (`mountLargeTable`, served
// under /static/large): every selected row and every column of the data,
// the plot's columns first, scrolled both ways, with a menu per column (its
// summary over the selected rows, a sort and a filter within the table).
// It reads its columns, cells and summaries from the server
// (`/api/table/*`, `ddviz.server.api_table`), which runs a worker for each
// request. This module keeps the drawer: its bar, its three heights, the
// opener of the folded drawer (Issue #474), the save of the selected rows
// (`datamenu.js`, Issue #328), and the note shown while the plot's data is
// written: the server holds the table's requests until the export ends
// (Issue #194). A new selection mounts a new table; a selection shown while
// the drawer is folded is mounted when it opens, so that nothing is read
// meanwhile.
// Maximized, the table jumps to a column clicked in the column list
// (`jumpTo`, Issue #509): the column list orders the columns otherwise, so
// the server tells the column's position (`GET /api/table/position`), and
// the table scrolls it right of the row numbers and lights its header.
import { mountLargeTable } from "../large/large_table.js";
import { attachDrag } from "./dragresize.js";

const MIN_HEIGHT = 80;
// Heights of the drawer, lowest first: folded (hidden, `opener` shown), the
// height it was given (by dragging its edge), and the whole plot area. ▲
// and ▼ step through them.
const STATES = ["collapsed", "open", "maximized"];
const TITLES = {
  up: { open: "描画領域いっぱいに広げる" },
  down: { open: "表を畳む", maximized: "元の高さに戻す" },
};
// Where a large table reads (`ddviz.server.api_table`). Each table numbers
// its requests from 1, so its reads, summaries and cancels name the table
// (`table`): the cancel of a table destroyed never reaches a request of the
// next one.
function tableUrls(table) {
  const named = `?${new URLSearchParams({ table })}`;
  return {
    infoUrl: "/api/table/info",
    readUrl: `/api/table/read${named}`,
    statsUrl: `/api/table/stats${named}`,
    cancelUrl: `/api/table/cancel${named}`,
  };
}
// Names this page's tables apart from those of a page loaded before.
const PAGE = Math.random().toString(36).slice(2);

const SAVE_TITLE = "選んだ行を保存（CSV / Parquet）";

export class SelectionTable {
  // `opener` is the button that opens the folded drawer (`#table-open`),
  // outside it. `mount` shows the large table in an element
  // (`mountLargeTable`); tests give their own.
  constructor(root, opener, mount = mountLargeTable) {
    this.root = root;
    this.opener = opener;
    this.mount = mount;
    this.title = root.querySelector(".table-title");
    // The element the large table fills.
    this.body = root.querySelector(".table-body");
    this.up = root.querySelector(".table-up");
    this.down = root.querySelector(".table-down");
    // Opens the menu that saves the selected rows; disabled without rows.
    this.save = root.querySelector(".table-save");
    // Opens the menu of the save under the button; set by the app
    // (`datamenu.js`, `openSelectionDataMenu`).
    this.onSave = () => {};
    // Opens the dialog of a flag of the selected rows; set by the app
    // (`selectionflagdialog.js`), which turns it off with its reason.
    this.flag = root.querySelector(".table-flag");
    this.onFlag = () => {};
    // Leaves the selected rows out of the automatic ranges; set by the app
    // (`rangeexclude.js`), which turns it off with its reason.
    this.exclude = root.querySelector(".table-exclude");
    this.onExclude = () => {};
    // Called when the rows shown change (`show`): the app follows them with
    // the flag and exclude buttons.
    this.onRows = () => {};
    // Called when whether the table can jump to a column (`jumpable`) may
    // have changed (`setState`, `show`): the app follows it with the column
    // list's clicks.
    this.onJumpable = () => {};
    // Bumped by every jump, so that only the latest click's answer scrolls.
    this.jumpToken = 0;
    // Shown while the plot's data is written and the table is open: its
    // requests wait for the export meanwhile (`exportChanged`).
    this.wait = root.querySelector(".table-wait");
    // Whether the page's export runs (`Saves.running`); set by the app.
    this.exporting = () => false;
    this.state = "open";
    this.rows = 0;
    // The large table shown (its handle), or null, and the tables mounted.
    this.large = null;
    this.mounted = 0;
    // Bumped by every new selection, so that late answers are dropped.
    this.generation = 0;
    this.up.addEventListener("click", () => this.step(1));
    this.opener.addEventListener("click", () => this.step(1));
    this.down.addEventListener("click", () => this.step(-1));
    this.save.addEventListener("click", () => this.onSave(this.save));
    this.flag.addEventListener("click", () => this.onFlag());
    this.exclude.addEventListener("click", () => this.onExclude());
    this.attachResize(root.querySelector(".table-resize"));
  }

  // Drags the drawer's top edge; the drawer covers more or less of the plot.
  // The large table reads the rows that come into view by itself.
  attachResize(handle) {
    attachDrag(handle, (event) => {
      const startY = event.clientY;
      const startHeight = this.root.offsetHeight;
      // Dragging the edge of a maximized table sizes it from there.
      this.root.style.height = `${startHeight}px`;
      this.setState("open");
      const limit = this.root.parentElement.clientHeight;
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
  }

  // Shows the large table of the selection in the drawer, unless it is
  // shown already, or the drawer is hidden or folded.
  mountShown() {
    if (this.large !== null || this.root.hidden || this.state === "collapsed") return;
    this.large = this.mount(this.body, tableUrls(`${PAGE}-${++this.mounted}`));
  }

  // Removes the large table, cancelling what it reads.
  unmount() {
    this.large?.destroy();
    this.large = null;
  }

  // Tells whether a click in the column list jumps to its column: only on
  // a shown table that covers the whole plot area.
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
    const token = ++this.jumpToken;
    const generation = this.generation;
    const current = () => token === this.jumpToken && generation === this.generation && this.jumpable();
    let body;
    try {
      const response = await fetch(`/api/table/position?${new URLSearchParams({ column: name })}`);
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

  // Shows a new selection of `rows` rows from the top; null hides the table.
  show(rows) {
    this.generation++;
    this.unmount();
    if (rows === null) {
      this.root.hidden = true;
    } else {
      this.rows = rows;
      this.root.hidden = false;
      this.updateTitle();
      this.mountShown();
    }
    this.showOpener();
    this.exportChanged();
    this.onRows();
    this.onJumpable();
  }

  // The opener stands in for the folded drawer of a selection only.
  showOpener() {
    this.opener.hidden = this.root.hidden || this.state !== "collapsed";
    const label = `選んだ ${this.rows.toLocaleString()} 行の表を開く`;
    this.opener.title = label;
    this.opener.setAttribute("aria-label", label);
  }

  updateTitle() {
    this.title.textContent = `選んだ行：${this.rows.toLocaleString()} 行`;
    // No rows to save, as when a filter has hidden the box's panel.
    this.save.disabled = this.rows === 0;
    this.save.title = this.rows ? SAVE_TITLE : "選んだ行がありません";
  }

  // An export of the plot's data has started or ended: the note says the
  // table waits for it while the table is shown and open.
  exportChanged() {
    this.wait.hidden = !(this.exporting() && !this.root.hidden && this.state !== "collapsed");
  }
}
