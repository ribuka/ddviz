// Table of the selected rows, in a drawer over the bottom of the plot area.
// The drawer lies over the figure and never changes the plot area's size,
// so opening it or dragging its edge aggregates nothing.
//
// The table has a page of rows (the server's page size) and every column of
// the data: the plot's columns first. Only the columns in view are fetched,
// a chunk at a time: the server reads a page of a chunk's columns in a
// worker (`GET /api/table`), from the column cache or from the source.
// While the plot's data is written in the same pool, the server refuses the
// pages (409 `exporting`): the table says so, and fetches them once the
// export has ended (`exportEnded`, Issue #194). The save button of its bar
// saves every selected row as a file (`datamenu.js`, Issue #328). Folded,
// the drawer hides with its bar, and a button in the corner of the grid,
// outside the plot, opens it again (Issue #474).
// Maximized, the table jumps to a column clicked in the column list
// (`jumpTo`, Issue #509): the column list orders the columns otherwise, and
// the page knows the names of the fetched chunks only, so the server tells
// the column's position (`GET /api/table/position`). The table scrolls it
// right of the row index and flashes its header.
import { attachDrag } from "./dragresize.js";

const COLUMN_WIDTH = 120;
const INDEX_WIDTH = 90;
// Columns fetched together, and kept around the ones in view.
const CHUNK = 50;
const SCROLL_SETTLE_MS = 120;
const MIN_HEIGHT = 80;
// Wait before fetching again a page refused for an export that has ended.
const EXPORT_RETRY_MS = 1000;
// How long the header of the column jumped to is lit.
const FLASH_MS = 1500;
// Heights of the drawer, lowest first: folded (hidden, `opener` shown), the
// height it was given (by dragging its edge), and the whole plot area. ▲
// and ▼ step through them.
const STATES = ["collapsed", "open", "maximized"];
const TITLES = {
  up: { open: "描画領域いっぱいに広げる" },
  down: { open: "表を畳む", maximized: "元の高さに戻す" },
};

const SAVE_TITLE = "選んだ行を保存（CSV / Parquet）";

function formatValue(value) {
  if (value === null || value === undefined) return "";
  if (typeof value === "number" && !Number.isInteger(value)) return String(Number(value.toPrecision(6)));
  return String(value);
}

export class SelectionTable {
  // `opener` is the button that opens the folded drawer (`#table-open`),
  // outside it.
  constructor(root, opener) {
    this.root = root;
    this.opener = opener;
    this.title = root.querySelector(".table-title");
    this.pager = root.querySelector(".table-pager");
    this.scroll = root.querySelector(".table-scroll");
    this.inner = root.querySelector(".table-inner");
    this.grid = root.querySelector(".table-grid");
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
    // The column whose header is lit after a jump, and the timer that ends it.
    this.flash = null;
    this.flashTimer = null;
    // Shown while the server refuses the pages: the plot's data is being
    // written in the table's pool (409 `exporting`), until `exportEnded`.
    this.wait = root.querySelector(".table-wait");
    // Whether the page's export runs (`Saves.running`); set by the app.
    this.exporting = () => false;
    this.state = "open";
    this.rows = 0;
    this.offset = 0;
    this.pageSize = 100;
    this.totalColumns = 0;
    this.plotColumns = 0;
    // Fetched chunks of the current page: chunk index -> response, or a
    // promise while it is fetched.
    this.chunks = new Map();
    // Bumped by every new selection or page, so that late answers are dropped.
    this.generation = 0;
    this.timer = null;
    this.scroll.addEventListener("scroll", () => {
      clearTimeout(this.timer);
      this.render();
      this.timer = setTimeout(() => this.fetchInView(), SCROLL_SETTLE_MS);
    });
    root.querySelector(".table-prev").addEventListener("click", () => this.page(-1));
    root.querySelector(".table-next").addEventListener("click", () => this.page(1));
    this.up.addEventListener("click", () => this.step(1));
    this.opener.addEventListener("click", () => this.step(1));
    this.down.addEventListener("click", () => this.step(-1));
    this.save.addEventListener("click", () => this.onSave(this.save));
    this.flag.addEventListener("click", () => this.onFlag());
    this.exclude.addEventListener("click", () => this.onExclude());
    this.attachResize(root.querySelector(".table-resize"));
  }

  // Drags the drawer's top edge; the drawer covers more or less of the plot.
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
          this.render();
        },
        // A cancelled drag leaves the size where it was dragged to.
        end: () => this.fetchInView(),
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
  // so nothing is aggregated again.
  setState(state) {
    this.state = state;
    this.root.classList.toggle("collapsed", state === "collapsed");
    this.root.classList.toggle("maximized", state === "maximized");
    this.up.disabled = state === "maximized";
    this.down.disabled = state === "collapsed";
    this.up.title = TITLES.up[state] ?? "";
    this.down.title = TITLES.down[state] ?? "";
    this.showOpener();
    this.render();
    this.fetchInView();
    this.onJumpable();
  }

  // Tells whether a click in the column list jumps to its column: only on
  // a shown table that covers the whole plot area.
  jumpable() {
    return !this.root.hidden && this.state === "maximized";
  }

  // Scrolls the column `name` right of the row index and lights its header
  // for a moment; does nothing unless `jumpable`. An answer is dropped when
  // a later jump, a new selection or page, or a change of height came
  // first; a name the table lacks (404) or a selection gone (409) does
  // nothing.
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
    } catch (error) {
      if (current()) console.error(error);
      return;
    }
    if (!current()) return;
    // The first chunk may not have come yet (or waits for an export): the
    // inner element takes every column's width (`render`) before the
    // scroll, which the browser would cut to the old width.
    this.totalColumns = body.total_columns;
    this.render();
    this.scroll.scrollLeft = body.position * COLUMN_WIDTH;
    this.lightHeader(body.position);
    // The scroll left may not change, and then no scroll event comes.
    this.render();
    this.fetchInView();
  }

  // Lights the header of column `c` for `FLASH_MS`, or none (null) at once.
  lightHeader(c) {
    clearTimeout(this.flashTimer);
    this.flash = c;
    if (c === null) return;
    this.flashTimer = setTimeout(() => {
      this.flash = null;
      this.render();
    }, FLASH_MS);
  }

  // Shows a new selection of `rows` rows from its first page; null hides the table.
  show(rows) {
    this.generation++;
    this.chunks.clear();
    this.wait.hidden = true;
    // A new selection may order the columns otherwise.
    this.lightHeader(null);
    if (rows === null) {
      this.root.hidden = true;
      this.showOpener();
      this.onRows();
      this.onJumpable();
      return;
    }
    this.rows = rows;
    this.offset = 0;
    this.root.hidden = false;
    this.showOpener();
    this.scroll.scrollLeft = 0;
    this.scroll.scrollTop = 0;
    this.updateTitle();
    this.fetchInView();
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

  page(step) {
    const offset = this.offset + step * this.pageSize;
    if (offset < 0 || offset >= this.rows) return;
    this.generation++;
    this.chunks.clear();
    this.wait.hidden = true;
    this.offset = offset;
    this.scroll.scrollTop = 0;
    this.updateTitle();
    this.fetchInView();
  }

  updateTitle() {
    this.title.textContent = `選んだ行：${this.rows.toLocaleString()} 行`;
    const last = Math.min(this.offset + this.pageSize, this.rows);
    this.pager.textContent = this.rows ? `${(this.offset + 1).toLocaleString()}–${last.toLocaleString()}` : "0";
    this.root.querySelector(".table-prev").disabled = this.offset === 0;
    this.root.querySelector(".table-next").disabled = last >= this.rows;
    // No rows to save, as when a filter has hidden the box's panel.
    this.save.disabled = this.rows === 0;
    this.save.title = this.rows ? SAVE_TITLE : "選んだ行がありません";
  }

  // Returns the chunks of the columns in view.
  chunksInView() {
    const first = Math.max(Math.floor((this.scroll.scrollLeft - INDEX_WIDTH) / COLUMN_WIDTH), 0);
    const count = Math.ceil(this.scroll.clientWidth / COLUMN_WIDTH) + 1;
    const last = this.totalColumns ? Math.min(first + count, this.totalColumns - 1) : first + count;
    const chunks = [];
    for (let c = Math.floor(first / CHUNK); c <= Math.floor(last / CHUNK); c++) chunks.push(c);
    return { first, last, chunks };
  }

  async fetchInView() {
    if (this.root.hidden || this.root.classList.contains("collapsed")) return;
    const { chunks } = this.chunksInView();
    await Promise.all(chunks.map((c) => this.fetchChunk(c)));
  }

  async fetchChunk(chunk) {
    if (this.chunks.has(chunk)) return this.chunks.get(chunk);
    const mine = this.generation;
    const query = new URLSearchParams({ offset: this.offset, col_offset: chunk * CHUNK, col_limit: CHUNK });
    const pending = fetch(`/api/table?${query}`).then(async (response) => {
      if (!response.ok) throw new Error(`${response.status} ${await response.text()}`);
      return response.json();
    });
    this.chunks.set(chunk, pending);
    this.render();
    try {
      const body = await pending;
      if (mine !== this.generation) return null;
      this.wait.hidden = true;
      this.chunks.set(chunk, body);
      this.pageSize = body.page_size;
      this.totalColumns = body.total_columns;
      this.plotColumns = body.plot_columns;
      this.index = body.index;
      this.updateTitle();
      this.render();
      return body;
    } catch (error) {
      if (mine === this.generation) {
        this.chunks.delete(chunk);
        if (String(error).includes('"exporting"')) {
          this.wait.hidden = false;
          // The export may have ended before this answer came, and told
          // so already: fetch again (later, in case another page's export
          // still runs).
          if (!this.exporting()) setTimeout(() => this.exportEnded(), EXPORT_RETRY_MS);
        }
      }
      // A newer page or column chunk killed the worker of this one.
      if (!String(error).startsWith("Error: 409")) console.error(error);
      return null;
    }
  }

  // The export of the plot's data has ended: the pages refused meanwhile
  // are fetched again.
  exportEnded() {
    if (this.wait.hidden) return;
    this.wait.hidden = true;
    this.fetchInView();
  }

  // Draws the columns in view from the fetched chunks; the others are
  // blank. The inner element has the width of every column, so the scroll
  // bar spans the whole table.
  render() {
    const rows = this.index?.length ?? 0;
    this.inner.style.width = `${INDEX_WIDTH + this.totalColumns * COLUMN_WIDTH}px`;
    const { first, last } = this.chunksInView();
    const cells = [];
    // The header and the row index stay in view: they move with the scroll.
    const top = this.scroll.scrollTop;
    const header = [`<div class="tc th ti" style="top:${top}px;left:${this.scroll.scrollLeft}px">行番号</div>`];
    for (let c = first; c <= last && c < this.totalColumns; c++) {
      const chunk = this.chunks.get(Math.floor(c / CHUNK));
      const column = chunk && !(chunk instanceof Promise) ? chunk.columns[c % CHUNK] : null;
      const left = INDEX_WIDTH + c * COLUMN_WIDTH;
      const plot = c < this.plotColumns ? " plot" : "";
      const jump = c === this.flash ? " jump" : "";
      const name = column ? column.name : "…";
      const title = column ? `${column.name}（${column.dtype}）` : "";
      header.push(`<div class="tc th${plot}${jump}" style="top:${top}px;left:${left}px" title="${escapeHtml(title)}">${escapeHtml(name)}</div>`);
      if (!column) continue;
      column.values.forEach((value, r) => {
        const text = formatValue(value);
        const numeric = typeof value === "number" ? " num" : "";
        cells.push(`<div class="tc${numeric}${plot}" style="left:${left}px;top:${(r + 1) * 24}px" title="${escapeHtml(text)}">${escapeHtml(text)}</div>`);
      });
    }
    const index = (this.index ?? []).map(
      (i, r) => `<div class="tc ti" style="left:${this.scroll.scrollLeft}px;top:${(r + 1) * 24}px">${i}</div>`,
    );
    this.inner.style.height = `${(rows + 1) * 24}px`;
    this.grid.innerHTML = cells.join("") + index.join("") + header.join("");
  }
}

function escapeHtml(text) {
  return String(text).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" })[c]);
}
