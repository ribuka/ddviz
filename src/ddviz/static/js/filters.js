// The local filter pane, below the column list. A
// column dragged onto it gets a card: a numeric column a range (a slider with
// two thumbs and two boxes), a categorical column its levels with their counts
// to tick, or, with too many levels to list (an ID), a box of text the kept
// values contain. The server summarizes a column over every row, once
// (`GET /api/summary`); the cards of drawing settings ask for theirs in one
// request (`POST /api/summaries`). A row is drawn when it meets every card's condition
// (`ddviz.compute.rowfilter`); a card that keeps every row has no condition.
//
// A condition goes to the plot when a slider is let go, a box (or the text
// box) is left or Enter is pressed in it, or 0.4s after the last tick, so that a few ticks in
// a row aggregate once.
//
// The "…" button of every card opens its menu (Issue #679). A card with its
// levels listed, and the "Select levels" mode of a card of candidates, have
// "Sort by" there: Name keeps the order of the summary (natural), Count puts
// the most rows first. The order belongs to the card and only moves the rows
// of the list. Under a separator on such a card comes "Create flag…", which
// opens the dialog of a flag column of the card's condition as it shows
// now (filterflagdialog.js; Issue #680), off with its reason as its title
// when the card cannot make one. Last comes "Stash": a
// stashed card stays with its state as it is, but its condition is left out
// of the plot (`conditions`) until "Stash" is picked again. Any change of the
// card's condition (a tick, a range, a text, a mode, an expression) takes
// the stash off, so the change shows in the plot (`unstash`); a search, an
// order, the list's height and the cards' order only show and keep it.
//
// A card with its levels listed has a search box too, which narrows the list
// in the page at each keystroke (keywords.js, the rule of
// `ddviz.shared.keywords`; Issue #677): the ticked levels it hides show
// apart, under "Selected". Its words only show, as the order does: they set
// no condition and send nothing.
//
// A card that ticks levels has one button for them all: "Clear all" while any
// level or the (null) row is ticked, else "Select all", which ticks the levels
// it lists and the (null) row and sends the conditions at once (Issue #678).
// A right-click on a level's row (or the (null) row) of such a card ticks
// that level alone, or unticks them all when it is the only one ticked
// already, as on a legend's item (Issue #752).
//
// A column with too many levels to list but few enough to search (the server
// says, `GET /api/filter-levels`) gets a card of candidates: a search of its
// levels, the first 100 of which it lists by Name or Count to tick, and the
// ticked ones the list does not show, apart. The card switches to the text box
// (`Contains`); only the mode shown sets its condition. A search or an order
// only fetches the candidates: the plot is not aggregated again.
//
// `Add expression filter…` in the ⋮ menu of the pane's head opens the dialog
// of an expression (flagexpressiondialog.js, `FILTER`; Issue #633): the card it
// makes keeps the rows for which the expression gives true. Its ✎ button
// or a right click on it edits the expression. It always sets its
// condition, and has no summary.
import { draggedColumn, showDropReason } from "./builder.js";
import { keywords, matches } from "./keywords.js";
import { attachDrag } from "./dragresize.js";
import { plainEnter } from "./keys.js";
import { levelText, MISSING } from "./names.js";
import { errorText } from "./notice.js";
import { counted } from "./plural.js";
import { menuItem, menuSeparator, Popup } from "./popup.js";
import { RangeSlider } from "./rangeslider.js";
import { formatTemporal, isDateKind, parseTemporal } from "./temporal.js";
import { checkedItem, STASH_TEXT } from "./zonemenu.js";

const TICK_SETTLE_MS = 400;
const SUMMARY_RETRY_MS = 300;
// Most candidates a search lists (`ddviz.compute.levelindex.LISTED`).
export const LISTED = 100;
// Heights of the pane, lowest first: its head only, below the column list (55% of the left pane at most, or the height
// it was dragged to), and the whole left pane, the column list hidden. ▲ and
// ▼ step through them, as the table of the selected rows does.
const STATES = ["collapsed", "open", "maximized"];
const TITLES = {
  up: { collapsed: "Open the filter pane", open: "Fill the left pane" },
  down: { open: "Fold the filter pane", maximized: "Back to the previous height" },
};
// Bounds of a dragged height: the pane's own, and what it leaves the column list.
const MIN_HEIGHT = 80;
const MIN_COLUMNS_HEIGHT = 160;
// The lowest height a card's list is dragged to (Issue #210).
const MIN_LIST_HEIGHT = 40;
// A card moves once the pointer is this far from where its head was pressed.
const REORDER_START = 5;
// While a card moves, the pane scrolls this fast with the pointer this near
// its top or bottom edge (half its height at most).
const EDGE = 32;
const EDGE_SPEED = 480;

// Returns where a card moved to `y` goes among the other cards, from their
// `{ top, height }` on the page in their order: before the first one whose
// middle is below `y`; after the last when there is none (0 with no other).
export function insertionIndex(rects, y) {
  const i = rects.findIndex((r) => y < r.top + r.height / 2);
  return i === -1 ? rects.length : i;
}

// Returns how fast (CSS px a second; up negative) the pane between `top`
// and `bottom` scrolls with the pointer at `y` while a card moves: within
// `EDGE` of an edge (half the height at most), else 0.
export function edgeSpeed(top, bottom, y) {
  const edge = Math.min(EDGE, (bottom - top) / 2);
  if (y < top || y > bottom) return 0;
  if (y < top + edge) return -EDGE_SPEED;
  if (y > bottom - edge) return EDGE_SPEED;
  return 0;
}

// Orders of the levels a card lists, by the "Sort by" menu.
const LEVEL_ORDERS = [
  ["name", "Name", "By level name (numbers by value)"],
  ["count", "Count", "Most rows first (ties by name)"],
];

// Returns the `[level, count]` pairs of a summary in `order`: "name" keeps
// them as given (the summary's natural order), "count" puts the larger
// counts first, keeping that order among equal counts.
export function sortLevels(levels, order) {
  const sorted = [...levels];
  if (order === "count") sorted.sort((a, b) => b[1] - a[1]);
  return sorted;
}

// The "…" menu of a card. A press outside it closes it, except on the
// button that opened it, whose click closes it; another card's button
// switches to its own menu.
const cardMenu = new Popup();

// Closes the "…" menu of a card; returns the button that opened it, or null.
function closeCardMenu() {
  const button = cardMenu.anchor;
  cardMenu.close();
  return button;
}

// Opens the "…" menu of a card under `button`, or above it when the window
// has no room below: "Sort by" when `sort` is `{ order, pick }` (`pick`
// gets the key), then "Create flag…" when `flag` is `{ reason, open }`
// (off with `reason` as its title unless it is ""), then "Stash", checked
// while `stashed`, which calls `stash`.
function openCardMenu(button, sort, flag, stashed, stash) {
  const menu = document.createElement("div");
  menu.className = "scale-menu filter-card-actions";
  menu.setAttribute("role", "menu");
  if (sort) {
    const heading = document.createElement("div");
    heading.className = "scale-menu-heading";
    heading.textContent = "Sort by";
    menu.append(heading);
    for (const [key, text, title] of LEVEL_ORDERS) {
      const row = document.createElement("button");
      row.type = "button";
      row.className = "scale-menu-item";
      row.dataset.order = key;
      row.classList.toggle("checked", sort.order === key);
      row.textContent = text;
      row.title = title;
      row.addEventListener("click", () => {
        closeCardMenu();
        sort.pick(key);
      });
      menu.append(row);
    }
    menu.append(menuSeparator());
  }
  if (flag) {
    const item = menuItem(
      "Create flag…",
      () => {
        closeCardMenu();
        flag.open();
      },
      { disabled: flag.reason !== "" },
    );
    item.dataset.item = "create-flag";
    item.title = flag.reason;
    menu.append(item);
  }
  menu.append(checkedItem("stash", STASH_TEXT, stashed, stash, closeCardMenu));
  cardMenu.openUnder(menu, button, { align: "left", gap: 2 });
}

// The ⋮ menu of the pane's head: a second click on ⋮ closes it.
const filterMenu = new Popup();

// Closes the ⋮ menu of the pane's head; returns whether it was open.
function closeFilterMenu() {
  const open = filterMenu.anchor !== null;
  filterMenu.close();
  return open;
}

// Opens the ⋮ menu of the pane's head under `button`, its right edge on the
// button's; `addExpression` makes a card of an expression. `tabsAction`
// (`FilterPane.tabsAction`), when given, adds `Apply filters to all tabs`.
function openFilterMenu(button, addExpression, tabsAction) {
  const menu = document.createElement("div");
  menu.className = "scale-menu filter-actions";
  menu.setAttribute("role", "menu");
  const item = menuItem("Add expression filter…", () => {
    closeFilterMenu();
    addExpression();
  });
  item.setAttribute("role", "menuitem");
  item.title = "Add a card that filters rows by an expression";
  menu.append(item);
  if (tabsAction) {
    const all = menuItem(
      "Apply filters to all tabs",
      () => {
        closeFilterMenu();
        tabsAction.apply();
      },
      { disabled: !tabsAction.enabled() },
    );
    all.setAttribute("role", "menuitem");
    all.title = "Replace the filters of every other tab with these";
    menu.append(all);
  }
  filterMenu.openUnder(menu, button, { align: "right", gap: 2 });
}

// Returns the row of a level to tick: its box, its name and its rows (none
// when `count` is null); `toggle` gets whether it is ticked. `missing` tells
// that the card has the row of the missing values (`MISSING`), for a real
// "(null)" text to be marked as text (`levelText`).
function levelRow(level, count, checked, toggle, missing = false) {
  const label = document.createElement("label");
  label.className = "filter-level";
  const box = document.createElement("input");
  box.type = "checkbox";
  box.checked = checked;
  box.addEventListener("change", () => toggle(box.checked));
  const text = document.createElement("span");
  text.className = "filter-level-name";
  const name = levelText(level, missing ? [MISSING] : []);
  text.textContent = name;
  text.title = name;
  label.append(box, text);
  if (count !== null) {
    const num = document.createElement("span");
    num.className = "filter-level-count";
    num.textContent = count.toLocaleString();
    label.append(num);
  }
  return label;
}

// Makes a right-click on a row of a level (or the (null) row) call `isolate`
// in place of the browser's menu (Issue #752).
function onRightClick(row, isolate) {
  row.addEventListener("contextmenu", (event) => {
    event.preventDefault();
    isolate();
  });
}

// Returns a number short enough for the pane.
export function formatNumber(value) {
  if (!Number.isFinite(value)) return String(value);
  // An integer of 16 digits or more (1e300 too) takes 4 significant digits,
  // as the others: with every digit it ran out of the card.
  if (Math.abs(value) >= 1e15) return value.toPrecision(4);
  if (Number.isInteger(value)) return value.toLocaleString();
  return String(Number(value.toPrecision(4)));
}

// Returns a bound of a numeric card: a datetime, date or time column's as
// such (`temporal.js`), else as `formatNumber`.
function formatBound(card, value) {
  return formatTemporal(card.summary?.temporal, value) ?? formatNumber(value);
}

// Returns conditions in the order of their columns, then those by
// expressions in the order of their texts (JavaScript's comparison of
// strings, apart from the locale): the order of the cards only shows.
function byColumn(list) {
  const key = (f) => (f.expr === undefined ? `0${f.column}` : `1${f.expr}`);
  return [...list].sort((a, b) => (key(a) < key(b) ? -1 : key(a) > key(b) ? 1 : 0));
}

// Returns a key of conditions of the local filter
// (`ddviz.server.plan.parse_filters`), from the page's or from a result's
// meta; conditions in another order have the same key.
export function filtersKey(list) {
  return JSON.stringify(
    byColumn(list).map((f) =>
      f.expr !== undefined ? [f.expr] : [f.column, f.range ?? null, f.levels ?? null, f.contains ?? null, f.nulls ?? false],
    ),
  );
}

// Returns whether a card (or a card of the drawing settings,
// `filterSettings`) is of a filter by an expression.
function isExpression(card) {
  return card.expr !== undefined;
}

// Returns what tells a card (or a card of the drawing settings) from the
// others: its column, or the id of a card of an expression.
function keyOf(card) {
  return isExpression(card) ? `expr:${card.id}` : `column:${card.name}`;
}

// Returns an expression on one line, its white space runs made one space.
function oneLine(expr) {
  return expr.trim().replace(/\s+/g, " ");
}

// Returns how a card sets its condition: "range" for a numeric column,
// "pick" for the candidates ticked (a card of candidates in its "pick"
// mode), "contains" for the text its values contain, "listed" for the
// levels it lists; null before its summary comes.
export function cardKind(card) {
  if (isExpression(card)) return "expression";
  if (!card.summary) return null;
  if (card.numeric) return "range";
  if (card.candidates && card.mode === "pick") return "pick";
  if (card.summary.levels === null) return "contains";
  return "listed";
}

// Returns whether a card shows the row of its column's missing values
// (`(null)`): the column has some (null, or NaN in a float column).
function hasNulls(card) {
  return (card.summary?.nulls ?? 0) >= 1;
}

// Returns whether a card's `(null)` row is ticked in the way it sets its
// condition (`cardKind`): its missing rows are kept besides the rows its
// values keep. False for a column without missing values.
function keepsNulls(card) {
  const kind = cardKind(card);
  return kind !== null && hasNulls(card) && card.nulls[kind];
}

// Returns whether a numeric card's range is narrower than the column's.
function narrowed(card) {
  return card.range !== null && (card.range[0] > card.summary.min || card.range[1] < card.summary.max);
}

// Returns a card's state that sets its condition, as `FilterPane.snapshot`
// keeps it.
function cardState(card) {
  if (isExpression(card)) return { card, expr: card.expr, columns: [...card.columns], stashed: card.stashed };
  return {
    card,
    stashed: card.stashed,
    range: card.range && [...card.range],
    levels: new Set(card.levels),
    contains: card.contains,
    nulls: { ...card.nulls },
    mode: card.mode,
    query: card.query,
    order: card.order,
  };
}

// Returns the count of a card's ticked levels: `picked` of `total` and the
// missing rows (`nulls`), or `idle` with nothing ticked.
function pickedText(picked, total, nulls, idle) {
  if (picked) return `${picked.toLocaleString("en-US")} of ${counted(total, "level")}${nulls ? " and null" : ""} selected`;
  return nulls ? "null selected" : idle;
}

// Returns the row of a card's count of ticked levels and its one button that
// unticks them all ("Clear all", titled `clearTitle`) while any level or the
// (null) row is ticked, and ticks all the card lists ("Select all") while none
// is (Issue #678). `show(ticked, select)` sets the button for whether any is
// ticked and, for "Select all", `select`: `{ title }`, or `{ reason }` that
// disables it.
function toggleBar(clearTitle) {
  const bar = document.createElement("div");
  bar.className = "filter-note";
  const counter = document.createElement("span");
  const toggle = document.createElement("button");
  toggle.type = "button";
  toggle.className = "filter-reset";
  bar.append(counter, toggle);
  const show = (ticked, select) => {
    toggle.textContent = ticked ? "Clear all" : "Select all";
    toggle.title = ticked ? clearTitle : (select.reason ?? select.title);
    toggle.disabled = !ticked && select.reason !== undefined;
  };
  return { bar, counter, toggle, show };
}

// Returns the title of a card's "Select all": the levels it lists (`listed`,
// such as "levels"), and null when the column has missing values.
function selectTitle(listed, nulls) {
  return { title: `Select all ${listed}${nulls ? " and null" : ""}` };
}

// "Select all" of a card with nothing to select.
const NOTHING_TO_SELECT = { reason: "No levels to select" };

// Returns the search box of a card's levels: `{ search, input }`, the input
// holding `value`.
function searchBox(value, placeholder, title) {
  const search = document.createElement("div");
  search.className = "filter-search";
  const input = document.createElement("input");
  input.type = "text";
  input.value = value;
  input.placeholder = placeholder;
  input.title = title;
  search.append(input);
  return { search, input };
}

// Returns the line under a card's search box that tells how the search went,
// hidden while it tells nothing.
function searchStatus() {
  const status = document.createElement("div");
  status.className = "filter-candidates-status";
  status.hidden = true;
  return status;
}

// Returns the part of a card that lists, under "Selected", the ticked levels
// its search does not show: `{ picked, pickedList }`, the rows going into
// `pickedList`.
function pickedPart() {
  const picked = document.createElement("div");
  picked.className = "filter-picked";
  const head = document.createElement("div");
  head.className = "filter-note";
  head.textContent = "Selected";
  const pickedList = document.createElement("div");
  pickedList.className = "filter-levels";
  picked.append(head, pickedList);
  return { picked, pickedList };
}

// Hides a card's list of levels without a row, unless it was dragged to a
// height (`listHeight`), which it keeps.
function hideEmptyList(card, list) {
  list.hidden = !list.hasChildNodes() && card.listHeight === null;
}

// Returns a new card of the column `name`, before its summary comes.
function newCard(name, numeric) {
  return {
    name,
    numeric,
    summary: null,
    range: null,
    levels: new Set(),
    contains: "",
    // The tick of the `(null)` row in each way the card sets its
    // condition (`cardKind`): a card of candidates keeps one per mode.
    nulls: { range: true, pick: false, contains: false, listed: false },
    order: "name",
    levelQuery: "",
    element: null,
    listHeight: null,
    candidates: null,
    mode: "pick",
    query: "",
    draft: "",
    shown: null,
    seq: 0,
    loading: false,
    failure: null,
    // Whether its condition is left out of the plot (the "Stash" of its
    // menu), the card staying as it is.
    stashed: false,
  };
}

// Gives a card its summary, and a numeric column's card the whole range of
// its values.
function takeSummary(card, summary) {
  card.summary = summary;
  if (summary.numeric && summary.min !== null) card.range = [summary.min, summary.max];
}

// Returns the answer of `POST /api/summaries` for each of `cards`: its
// `summary`, or its `error` with the `status` and the `text` that
// `GET /api/summary` would have answered. A request that failed as a whole
// fails every card with its answer.
async function summaryAnswers(response, cards) {
  if (!response.ok) {
    const error = { status: response.status, text: await response.text() };
    return new Map(cards.map((card) => [card, { error }]));
  }
  const { summaries, errors } = await response.json();
  return new Map(
    cards.map((card) => {
      if (!Object.hasOwn(errors, card.name)) return [card, { summary: summaries[card.name] }];
      const error = errors[card.name];
      return [card, { error: { status: error.status, text: JSON.stringify({ detail: error.detail }) } }];
    }),
  );
}

// Returns a new random id of a card of an expression (`crypto.randomUUID`
// is only in a secure context, which a browser away from the server is not).
function newId() {
  return [...crypto.getRandomValues(new Uint32Array(4))].map((n) => n.toString(36)).join("-");
}

// Returns a new card of a filter by an expression: `id` tells it in the
// drawing settings, `expr` is its text and `columns` those it reads.
function newExpressionCard(id, expr, columns) {
  return { id, expr, columns: [...columns], stashed: false, element: null };
}

// Returns the card of an expression of `FilterPane.snapshot()` put back
// with its expression and its stash (`FilterPane.restore`).
function restoredExpression({ card, expr, columns, stashed }) {
  card.expr = expr;
  card.columns = [...columns];
  card.stashed = stashed;
  return card;
}

// Returns the state of the pane `snapshot` (`FilterPane.snapshot`) as JSON
// values, for the drawing settings of undo and redo (`history.js`): each
// card by its column, its ticked levels sorted, and its range null when it
// is the column's whole range (or not known yet), as it sets no condition.
// A card of an expression is `{id, expr, columns, stashed}`.
export function filterSettings(snapshot) {
  return snapshot.map(({ card, range, levels, contains, nulls, mode, query, order, expr, columns, stashed }) => {
    if (isExpression(card)) return { id: card.id, expr, columns: [...columns], stashed };
    const whole = card.summary?.numeric && range && range[0] <= card.summary.min && range[1] >= card.summary.max;
    return {
      name: card.name,
      numeric: card.numeric,
      range: range && !whole ? [...range] : null,
      levels: [...levels].sort((a, b) => {
        const x = JSON.stringify(a);
        const y = JSON.stringify(b);
        return x < y ? -1 : x > y ? 1 : 0;
      }),
      contains,
      nulls: { ...nulls },
      mode,
      query,
      order,
      stashed,
    };
  });
}

export class FilterPane {
  // `root` is the pane (`#filters`); `onChange` gets the conditions after each
  // committed change. `root` gets the event
  // `statechange` after each change of the pane's state (`setState`).
  // `onCards(edit)` is called after a card is added, removed or moved: a
  // change of the cards themselves, which the drawing settings keep;
  // `edit(entries)` returns the cards of the drawing settings `entries`
  // (`filterSettings`) with that change alone. `openExpression(card)` opens
  // the dialog of a card of an expression (null for a new one), which gives
  // what it made to `takeExpression`. `cardFlag`, when given, puts "Create
  // flag…" in each card's menu (Issue #680): `cardFlag.blocked({expression,
  // columns, active})` returns why the card cannot make a flag column now
  // ("" when it can), `columns` those it reads and `active` whether it has
  // a condition; `cardFlag.open(condition, temporal)` opens the dialog of
  // the card's condition (`cardCondition`) on a column of the temporal kind
  // `temporal` (null for another).
  constructor(root, onChange, onCards = () => {}, openExpression = () => {}, cardFlag = null) {
    this.root = root;
    this.list = root.querySelector(".filter-list");
    // What scrolls the cards (the list itself in a page without it).
    this.body = root.querySelector(".filter-body") ?? this.list;
    // The dashed "Drop a column to filter": shown only while no card is
    // there (render). The whole pane takes a drop either way (acceptDrop).
    this.drop = root.querySelector(".filter-drop");
    this.up = root.querySelector(".filter-up");
    this.down = root.querySelector(".filter-down");
    this.state = "open";
    this.onChange = onChange;
    this.onCards = onCards;
    this.openExpression = openExpression;
    this.cardFlag = cardFlag;
    // `Apply filters to all tabs` of the ⋮ menu, set by the window's page
    // (docs/spec/ui-state.md, "グラフのタブ"): `{enabled(), apply()}`, or null.
    this.tabsAction = null;
    // One card per column, in the order shown (added last at the end, moved
    // by its head): `{name, numeric, summary,
    // range, levels, contains, stashed, element}`; `range` is [lo, hi], `levels` the
    // ticked set, `contains` the text of a column with too many levels. A
    // card with its levels listed shows them in its `order` and narrows them
    // by the words of its search box, `levelQuery`; both only show and stay
    // until the card is removed. A card of candidates also has `candidates`
    // (`null` until the first answer, `false` for a column with too many levels to search, else the
    // answer), its `mode` ("pick" or "contains"), the `query` sent last, the
    // `draft` in its search box, `shown` (the query and order of the
    // candidates listed), `seq` (the number of its request sent last, for
    // dropping older answers), `loading` and `failure`. `listHeight` is the
    // height its list of levels (or of candidates) was dragged to, null
    // before: it only shows, and stays until the card is removed. A card of
    // an expression is `{id, expr, columns, stashed, element}`
    // (`newExpressionCard`). A stashed card's condition is not sent.
    this.cards = [];
    // The card being moved by its head (`attachReorder`), as `{ cancel }`.
    this.reorder = null;
    this.committed = "[]";
    // The state of the conditions sent last (`commit`).
    this.sent = [];
    // The card of each column added while the page is open, removed or not,
    // and of each expression, by `keyOf`: the drawing settings
    // (`applySettings`) bring it back, a column's with its summary.
    this.known = new Map();
    // The cards of drawing settings whose summaries load before they are
    // applied (`prepare`): not in the pane yet, their answers are kept.
    this.preparing = new Set();
    this.timer = null;
    this.up.addEventListener("click", () => this.step(1));
    this.down.addEventListener("click", () => this.step(-1));
    // A double click on the head steps once: up from folded, else down. A
    // button's own double click has already stepped by its two clicks.
    root.querySelector(".filter-head").addEventListener("dblclick", (event) => {
      if (event.target.closest("button")) return;
      this.step(this.state === "collapsed" ? 1 : -1);
    });
    this.attachResize(root.querySelector(".filter-resize"));
    this.acceptDrop(root);
    const menuButton = root.querySelector(".filter-menu");
    menuButton?.addEventListener("click", () => {
      if (closeFilterMenu()) return;
      openFilterMenu(menuButton, () => this.openExpression(null), this.tabsAction);
    });
    // A drag ended over the pane (Escape) leaves no reason behind.
    document.addEventListener("dragend", () => showDropReason(null));
    this.setState("open");
    this.render();
  }

  // Raises (1) or lowers (-1) the pane by one of `STATES`.
  step(by) {
    const i = STATES.indexOf(this.state) + by;
    if (i >= 0 && i < STATES.length) this.setState(STATES[i]);
  }

  // Only the pane's height changes: the cards, the conditions, the column
  // list and the plot area stay as they are, so nothing is sent or drawn again.
  setState(state) {
    if (state === "collapsed") this.cancelReorder();
    this.state = state;
    this.root.classList.toggle("collapsed", state === "collapsed");
    this.root.classList.toggle("maximized", state === "maximized");
    this.up.disabled = state === "maximized";
    this.down.disabled = state === "collapsed";
    this.up.title = TITLES.up[state] ?? "";
    this.down.title = TITLES.down[state] ?? "";
    this.root.dispatchEvent(new Event("statechange"));
  }

  // Drags the pane's top edge: up makes it taller, down lower, leaving the
  // column list `MIN_COLUMNS_HEIGHT`. The height dragged to is kept apart from
  // the state (`--filter-height` with the class `sized`), for going back to
  // it from either end; CSS fits it into a shorter left pane. A drag down from
  // the maximized pane brings it back to open; a click alone changes nothing.
  attachResize(handle) {
    attachDrag(handle, (event) => {
      const startY = event.clientY;
      const startHeight = this.root.offsetHeight;
      // The head and the handle always fit.
      const floor = this.root.querySelector(".filter-head").offsetHeight + handle.offsetHeight;
      const limit = Math.max(this.root.parentElement.clientHeight - MIN_COLUMNS_HEIGHT, floor);
      const lowest = Math.min(MIN_HEIGHT, limit);
      this.root.style.setProperty("--filter-floor", `${floor}px`);
      return {
        move: (e) => {
          if (this.state === "maximized") {
            if (e.clientY <= startY) return;
            this.setState("open");
          }
          const height = Math.min(Math.max(startHeight + startY - e.clientY, lowest), limit);
          this.root.style.setProperty("--filter-height", `${height}px`);
          this.root.classList.add("sized");
        },
        end: () => {},
      };
    });
  }

  // A column from the list, or a placed one (a chip, which stays placed),
  // dropped on `target` (the pane, or another element that adds to it) gets
  // a card. One that has a card already is refused, and the status bar says
  // so while it is over `target`; `target` has the class `over` while it
  // would take the drop.
  acceptDrop(target) {
    target.addEventListener("dragover", (event) => {
      const column = draggedColumn();
      if (!column) return;
      event.preventDefault();
      event.stopPropagation();
      const known = this.cards.some((c) => c.name === column.name);
      event.dataTransfer.dropEffect = known ? "none" : "copy";
      target.classList.toggle("over", !known);
      showDropReason(known ? `${column.name} is already a filter` : null);
    });
    target.addEventListener("dragleave", (event) => {
      if (target.contains(event.relatedTarget)) return;
      target.classList.remove("over");
      showDropReason(null);
    });
    target.addEventListener("drop", (event) => {
      const column = draggedColumn();
      if (!column) return;
      event.preventDefault();
      event.stopPropagation();
      target.classList.remove("over");
      showDropReason(null);
      document.dispatchEvent(new Event("dragend"));
      if (this.cards.some((c) => c.name === column.name)) return;
      this.add(column);
      column.placed?.();
    });
  }

  // Forgets the card of the column `name` added before (`known`): a column
  // removed (a flag column, flagdialog.js) gets a new card, with its
  // summary, if a column of its name comes again.
  forget(name) {
    this.known.delete(keyOf({ name }));
  }

  // Loads again the summary of the card of the column `name`, whose values
  // changed (a flag of the selected rows painted over, a column transformed);
  // nothing without one. A numeric card takes the whole range of the new
  // values (`loadSummary`), and so does its state sent: a range of the values
  // before is neither kept in the settings (`filterSettings`) nor sent when
  // the conditions stay the same. Resolves once it is loaded.
  async reloadSummary(name) {
    this.forget(name);
    const card = this.cards.find((c) => c.name === name);
    if (!card) return;
    card.summary = null;
    card.error = null;
    this.render();
    await this.loadSummary(card);
    if (this.cards.includes(card)) this.sent = this.sent.map((s) => (s.card === card ? cardState(card) : s));
  }

  // Whether the pane has a card of the column `name`.
  has(name) {

    return this.cards.some((c) => c.name === name);
  }

  add({ name, numeric }) {
    if (this.cards.some((c) => c.name === name)) return;
    this.cancelReorder();
    const card = newCard(name, numeric);
    this.known.set(keyOf(card), card);
    this.cards.push(card);
    // A new card sets no condition: the state sent has it, so that a request
    // sent now goes back to it (`RestorePoint`).
    this.sent = [...this.sent, cardState(card)];
    // A folded pane opens to show the card; a maximized one stays so.
    if (this.state === "collapsed") this.setState("open");
    this.render();
    this.loadSummary(card);
    const entry = filterSettings([cardState(newCard(name, numeric))])[0];
    this.onCards((entries) => (entries.some((e) => keyOf(e) === keyOf(card)) ? entries : [...entries, entry]));
  }

  // Takes what the dialog of an expression made (`openExpression`): the card
  // `card` gets the expression `expr`, which reads `columns`, and its stash
  // comes off, or without one a new card of it is added last. Its condition
  // is sent at once (`commit`), as a tick's; a card removed while the dialog
  // was open stays removed.
  takeExpression({ card, expr, columns }) {
    if (card === null) {
      const added = newExpressionCard(newId(), expr, columns);
      this.known.set(keyOf(added), added);
      this.cards.push(added);
      if (this.state === "collapsed") this.setState("open");
      this.render();
    } else {
      if (!this.cards.includes(card)) return;
      card.expr = expr;
      card.columns = [...columns];
      card.stashed = false;
      this.renderCard(card);
    }
    this.commit();
  }

  remove(card) {
    this.cancelReorder();
    this.cards = this.cards.filter((c) => c !== card);
    // An answer to its request on the way is dropped.
    card.seq++;
    // Gone from the state sent too, even when its conditions stay the same
    // (a card without a condition) and nothing is sent.
    this.sent = this.sent.filter((s) => s.card !== card);
    this.render();
    this.commit();
    // A card that sets a condition there stays: its removal is a new
    // condition, committed when its result is drawn.
    this.onCards((entries) => entries.filter((e) => keyOf(e) !== keyOf(card) || this.hasCondition(e)));
  }

  // Whether the answers to a card's requests are kept: it is in the pane, or
  // its drawing settings are being prepared (`prepare`).
  holds(card) {
    return this.cards.includes(card) || this.preparing.has(card);
  }

  // Loads a card's summary, then the first candidates of a card that searches
  // them (`searches`).
  async loadSummary(card) {
    for (;;) {
      const response = await fetch(`/api/summary?${new URLSearchParams({ column: card.name })}`);
      if (!this.holds(card)) return;
      if (response.status === 409) {
        await new Promise((resolve) => setTimeout(resolve, SUMMARY_RETRY_MS));
        continue;
      }
      if (!response.ok) card.error = await response.text();
      else takeSummary(card, await response.json());
      this.render();
      if (this.searches(card)) await this.loadCandidates(card);
      return;
    }
  }

  // Loads the summaries of cards in one request (`POST /api/summaries`), so
  // that the server summarizes them in one task, then the first candidates
  // of each card that searches them (`searches`). The columns a newer task
  // cancelled (409) are asked for again, together.
  async loadSummaries(cards) {
    const candidates = [];
    let asked = cards;
    for (;;) {
      const response = await fetch("/api/summaries", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ columns: asked.map((card) => card.name) }),
      });
      const answers = await summaryAnswers(response, asked);
      const again = [];
      for (const card of asked) {
        const { summary, error } = answers.get(card);
        if (!this.holds(card)) continue;
        if (error?.status === 409) again.push(card);
        else if (error) card.error = error.text;
        else takeSummary(card, summary);
        if (this.searches(card)) candidates.push(this.loadCandidates(card));
      }
      this.render();
      if (again.length === 0) break;
      await new Promise((resolve) => setTimeout(resolve, SUMMARY_RETRY_MS));
      asked = again;
    }
    await Promise.all(candidates);
  }

  // Whether a card searches the candidates of its levels: a categorical
  // column with too many levels to list, unless the server found too many
  // to search.
  searches(card) {
    return !card.numeric && card.summary?.levels === null && card.candidates !== false;
  }

  // Whether a card's condition is its ticked candidates.
  picks(card) {
    return cardKind(card) === "pick";
  }

  // Fetches the candidates of a card for its `query` and `order`. An answer
  // to a card removed since, or to an older request of the card, is dropped.
  async loadCandidates(card) {
    const seq = ++card.seq;
    const asked = { query: card.query, order: card.order };
    card.loading = true;
    card.failure = null;
    this.showCandidates(card);
    let found = null;
    let failure = null;
    try {
      const params = new URLSearchParams({ column: card.name, q: asked.query, order: asked.order });
      const response = await fetch(`/api/filter-levels?${params}`);
      if (response.ok) found = await response.json();
      else failure = errorText(await response.text(), response.status);
    } catch (error) {
      failure = String(error);
    }
    if (!this.holds(card) || seq !== card.seq) return;
    card.loading = false;
    if (failure !== null) {
      card.failure = failure;
      this.showCandidates(card);
      return;
    }
    const first = card.candidates === null;
    if (found.levels === null) {
      // Too many to search: the card filters by the text its values contain.
      card.candidates = false;
      card.mode = "contains";
      card.summary = { ...card.summary, n_levels: found.n_levels };
      card.levels.clear();
      this.renderCard(card);
      return;
    }
    card.candidates = found;
    card.shown = asked;
    if (first) this.renderCard(card);
    else this.showCandidates(card);
  }

  // Shows the candidates of a card, its fetching or its failure. A card in
  // the text box mode shows them when it switches back, so that the box
  // being typed in stays.
  showCandidates(card) {
    if (card.refresh) card.refresh();
    else if (!(card.candidates && card.mode === "contains")) this.renderCard(card);
  }

  // Draws one card again, keeping the others (and their boxes' focus).
  renderCard(card) {
    if (card.element?.isConnected) {
      this.cancelReorder();
      card.element.replaceWith(this.cardElement(card));
    }
  }

  // Returns the conditions of the cards that leave rows out, for the server
  // (`ddviz.server.plan.parse_filters`); a stashed card's is left out.
  conditions() {
    const out = [];
    for (const card of this.cards) {
      const condition = card.stashed ? null : this.cardCondition(card);
      if (condition) out.push(condition);
    }
    return byColumn(out);
  }

  // Returns the condition of one card as it shows now, for the server
  // (`conditions`), stashed or not; null for a card that leaves no row out.
  cardCondition(card) {
    if (!this.isActive(card)) return null;
    const kind = cardKind(card);
    const also = keepsNulls(card) ? { nulls: true } : {};
    if (kind === "expression") return { expr: card.expr };
    if (kind === "range") {
      return narrowed(card) ? { column: card.name, range: [...card.range], ...also } : { column: card.name, nulls: false };
    }
    if (kind === "contains" ? card.contains === "" : card.levels.size === 0) return { column: card.name, nulls: true };
    if (kind === "contains") return { column: card.name, contains: card.contains, ...also };
    return { column: card.name, levels: [...card.levels].sort(), ...also };
  }

  // Returns "Create flag…" of a card's menu (`openCardMenu`), `{ reason,
  // open }`, asked as the menu opens; null without `cardFlag`.
  flagItem(card) {
    if (!this.cardFlag) return null;
    const expression = isExpression(card);
    const condition = this.cardCondition(card);
    const reason = this.cardFlag.blocked({
      expression,
      columns: expression ? [...card.columns] : [card.name],
      active: condition !== null,
    });
    const temporal = expression ? null : (card.summary?.temporal ?? null);
    return { reason, open: () => this.cardFlag.open(condition, temporal) };
  }

  isActive(card) {
    const kind = cardKind(card);
    if (kind === null) return false;
    if (kind === "expression") return true;
    if (kind === "range") return narrowed(card) || (hasNulls(card) && !card.nulls.range);
    if (kind === "contains") return card.contains !== "" || keepsNulls(card);
    return card.levels.size > 0 || keepsNulls(card);
  }

  // Sends the conditions now, unless they are the ones sent last, and
  // returns whether it sent them. The state they come from is kept as
  // `sent` (`snapshot`), for a failed request to go back to (`RestorePoint`).
  // A stash changed without them is committed apart (`keepStashes`).
  commit() {
    clearTimeout(this.timer);
    const conditions = this.conditions();
    const key = JSON.stringify(conditions);
    if (key === this.committed) {
      this.keepStashes();
      return false;
    }
    this.committed = key;
    this.sent = this.snapshot();
    this.onChange(conditions);
    return true;
  }

  // Takes into the state sent and the drawing settings each card whose stash
  // changed while the conditions stayed the same (a card without a
  // condition stashed, or a stashed card whose condition a change cleared):
  // nothing is sent or drawn, so the change is committed at once (`onCards`),
  // as a card added is, with the card as it is now. The states of `sent` are
  // changed in place: a request waiting for its result keeps them
  // (`RestorePoint.propose`), and commits them and goes back to them as they
  // are now.
  keepStashes() {
    const changed = this.cards.filter((card) => {
      const state = this.sent.find((s) => s.card === card);
      return state !== undefined && state.stashed !== card.stashed;
    });
    if (changed.length === 0) return;
    for (const state of this.sent) {
      if (changed.includes(state.card)) Object.assign(state, cardState(state.card));
    }
    const now = new Map(filterSettings(changed.map(cardState)).map((entry) => [keyOf(entry), entry]));
    this.onCards((entries) => entries.map((entry) => now.get(keyOf(entry)) ?? entry));
  }

  // Returns the state of the pane that sets the conditions: its cards in
  // their order, and each one's range, ticked levels, text and stash; a card of
  // candidates' mode, and the query and order of its candidates. What only
  // shows (the order of a listed card's levels) is not part of it.
  snapshot() {
    return this.cards.map(cardState);
  }

  // Puts the cards back as `snapshot()` had them: a card removed since comes
  // back as it was before, with what it showed, and one added since goes; a
  // card kept keeps what it shows. Ticks waiting to be sent are dropped and
  // nothing is sent (`onChange` is not called); the summary follows.
  //
  // A card of candidates gets back its mode and the query and order of its
  // candidates, fetched again when they differ from those listed or when the
  // card was removed while they loaded. A card of an expression gets back its
  // expression. Every card gets back its stash.
  restore(snapshot) {
    clearTimeout(this.timer);
    this.timer = null;
    const refetch = [];
    this.cards = snapshot.map((state) => (isExpression(state.card) ? restoredExpression(state) : this.restoredColumn(state, refetch)));
    this.committed = JSON.stringify(this.conditions());
    this.sent = snapshot;
    this.render();
    // A card removed while its summary loaded stopped loading it.
    for (const card of this.cards) {
      if (!isExpression(card) && !card.summary && !card.error) this.loadSummary(card);
    }
    for (const card of refetch) this.loadCandidates(card);
  }

  // Returns the card of a column of `snapshot()` put back (`restore`); one
  // whose candidates are fetched again goes into `refetch`.
  restoredColumn({ card, range, levels, contains, nulls, mode, query, order, stashed }, refetch) {
    // A card whose summary came after the snapshot has its whole range.
    const whole = card.summary?.numeric && card.summary.min !== null ? [card.summary.min, card.summary.max] : null;
    card.range = range ? [...range] : whole;
    card.levels = new Set(levels);
    card.contains = contains;
    card.nulls = { ...nulls };
    card.stashed = stashed;
    if (this.searches(card)) {
      card.mode = mode;
      card.query = query;
      card.draft = query;
      card.order = order;
      const listed = card.shown && card.shown.query === query && card.shown.order === order;
      if (card.summary && (card.loading || (card.candidates && !listed))) refetch.push(card);
    }
    return card;
  }

  // Puts the cards back as the drawing settings `settings` (`filterSettings`)
  // had them, as `restore` does: nothing is sent. A card of a column added
  // before is that card again, with its summary; another one is new, and
  // loads its summary. So is a card of an expression, by its id.
  applySettings(settings) {
    const snapshot = settings.map((entry) => {
      if (isExpression(entry)) {
        const card = this.known.get(keyOf(entry)) ?? this.knownCard(entry);
        return { card, expr: entry.expr, columns: [...entry.columns], stashed: entry.stashed };
      }
      const { range, levels, contains, nulls, mode, query, order, stashed } = entry;
      const card = this.known.get(keyOf(entry)) ?? this.knownCard(entry);
      return { card, range, levels: new Set(levels), contains, nulls, mode, query, order, stashed };
    });
    this.restore(snapshot);
  }

  // Returns a new card of the drawing settings' card `entry`, known from now
  // on (`known`): a column's with its mode and the query and order of its
  // candidates, or an expression's.
  knownCard(entry) {
    let card;
    if (isExpression(entry)) {
      card = newExpressionCard(entry.id, entry.expr, entry.columns);
    } else {
      const { name, numeric, mode, query, order } = entry;
      card = Object.assign(newCard(name, numeric), { mode, query, draft: query, order });
    }
    this.known.set(keyOf(card), card);
    return card;
  }

  // Loads what the cards of the drawing settings `settings` (`filterSettings`)
  // need to set their conditions before they are applied (`applySettings`):
  // the summary of each column without a card yet, and the first candidates
  // of the query and order of a card that searches them. A card without its
  // summary sets no condition (`cardKind`), nor one of candidates without
  // them, so the conditions taken right after the settings are applied
  // (`conditions`) would lack theirs (Issue #342). Throws when one of them
  // cannot be loaded: the settings would be drawn without its condition. A
  // card of an expression needs nothing.
  async prepare(settings) {
    const cards = settings.filter((e) => !isExpression(e) && !this.known.has(keyOf(e))).map((entry) => this.knownCard(entry));
    for (const card of cards) this.preparing.add(card);
    try {
      if (cards.length > 0) await this.loadSummaries(cards);
    } finally {
      for (const card of cards) this.preparing.delete(card);
    }
    for (const card of cards) {
      if (card.summary === null) throw new Error(`Could not read the summary of the filter column ${card.name}: ${errorText(card.error ?? "")}`);
      if (card.failure !== null) throw new Error(`Could not read the candidates of the filter column ${card.name}: ${card.failure}`);
    }
  }

  // Returns whether the card of the drawing settings `entry` (`filterSettings`)
  // sets a condition, with the summary of its column's card; a card of an
  // expression always does, unless stashed, which none does.
  hasCondition(entry) {
    if (entry.stashed) return false;
    if (isExpression(entry)) return true;
    const card = this.known.get(keyOf(entry));
    if (!card?.summary) return false;
    const whole = card.summary.numeric && card.summary.min !== null ? [card.summary.min, card.summary.max] : null;
    return this.isActive({
      ...card,
      range: entry.range ?? whole,
      levels: new Set(entry.levels),
      contains: entry.contains,
      nulls: { ...entry.nulls },
      mode: entry.mode,
    });
  }

  // Returns the cards of the drawing settings `entries` (`filterSettings`)
  // as the pane has them now, in its order: a card of `entries` as it is
  // there, a card of a column added since without a condition, and a card
  // of `entries` removed since only when it sets a condition there (its
  // removal is a new condition, committed when its result is drawn). The
  // conditions are those of `entries`: none of the pane's not drawn yet, so
  // a card of an expression added since is not there, and one edited since
  // has its expression of `entries`.
  withCards(entries) {
    const byKey = new Map(entries.map((entry) => [keyOf(entry), entry]));
    const out = this.cards.flatMap((card) => {
      const entry = byKey.get(keyOf(card));
      if (entry) return [entry];
      return isExpression(card) ? [] : filterSettings([cardState(newCard(card.name, card.numeric))]);
    });
    entries.forEach((entry, i) => {
      if (!this.cards.some((card) => keyOf(card) === keyOf(entry)) && this.hasCondition(entry)) {
        out.splice(Math.min(i, out.length), 0, entry);
      }
    });
    return structuredClone(out);
  }

  // Sends the conditions once the ticks have stopped for a moment.
  commitSoon() {
    clearTimeout(this.timer);
    this.timer = setTimeout(() => this.commit(), TICK_SETTLE_MS);
  }

  render() {
    this.cancelReorder();
    this.list.replaceChildren(...this.cards.map((card) => this.cardElement(card)));
    if (this.drop) this.drop.hidden = this.cards.length > 0;
  }

  cardElement(card) {
    if (isExpression(card)) return this.expressionElement(card);
    const element = document.createElement("div");
    element.className = "filter-card";
    card.element = element;
    const head = document.createElement("div");
    head.className = "filter-card-head";
    const type = document.createElement("span");
    type.className = `column-type ${card.numeric ? "numeric" : "categorical"}`;
    type.textContent = card.numeric ? "#" : "A";
    const name = document.createElement("span");
    name.className = "filter-card-name";
    name.textContent = card.name;
    head.append(type, name, this.menuButton(card), this.removeButton(card));
    head.title = "Drag to reorder the cards";
    this.attachReorder(card, head);
    element.append(head);
    this.showStash(card);
    const body = document.createElement("div");
    body.className = "filter-card-body";
    element.append(body);
    card.levelList = null;
    if (card.error) {
      body.textContent = `Error: ${card.error}`;
    } else if (!card.summary) {
      body.textContent = "Counting…";
    } else if (card.numeric) {
      this.numericBody(card, body);
    } else {
      this.levelBody(card, body);
    }
    if (card.levelList) element.append(this.listHandle(card));
    return element;
  }

  // Returns the "…" button of a card, which opens its menu (`openCardMenu`):
  // "Sort by" on a card that lists its levels or ticks its candidates, and
  // "Create flag…" (with `cardFlag`) and "Stash" on every card.
  menuButton(card) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "filter-card-menu";
    button.textContent = "…";
    button.title = "Card actions";
    button.setAttribute("aria-label", "Card actions");
    button.setAttribute("aria-haspopup", "menu");
    button.addEventListener("click", () => {
      if (closeCardMenu() === button) return;
      const sorts = !isExpression(card) && !card.numeric && card.summary && (card.summary.levels !== null || this.picks(card));
      const sort = sorts ? { order: card.order, pick: (picked) => this.sortBy(card, picked) } : null;
      openCardMenu(button, sort, this.flagItem(card), card.stashed, () => this.toggleStash(card));
    });
    return button;
  }

  // Puts the levels a card lists, or the candidates it fetches, in the order
  // `picked` ("name" or "count"): it only shows, so nothing is sent.
  sortBy(card, picked) {
    if (this.picks(card)) {
      // The candidates of the query sent last, in the new order.
      if (picked === card.order && !card.failure) return;
      card.order = picked;
      this.loadCandidates(card);
      return;
    }
    card.order = picked;
    card.arrange?.();
  }

  // Stashes a card, or takes its stash off ("Stash" of its menu), and sends
  // the conditions at once: none when they stay the same (a card without a
  // condition), the stash then committed alone (`keepStashes`).
  toggleStash(card) {
    card.stashed = !card.stashed;
    this.showStash(card);
    this.commit();
  }

  // Takes a card's stash off before a change of its condition, so that the
  // change shows in the plot; the caller sends the conditions as it does.
  unstash(card) {
    if (!card.stashed) return;
    card.stashed = false;
    this.showStash(card);
  }

  // Shows whether a card is stashed: the class `stashed` (its name struck
  // through, its body faint) and the title of its name.
  showStash(card) {
    const element = card.element;
    if (!element) return;
    element.classList.toggle("stashed", card.stashed);
    const name = element.querySelector(".filter-card-name");
    const text = isExpression(card) ? card.expr : card.name;
    name.title = card.stashed ? `${text} (stashed: its condition is left out. … > Stash to bring it back)` : text;
  }

  // Returns the × button of a card, which removes it.
  removeButton(card) {
    const close = document.createElement("button");
    close.type = "button";
    close.className = "filter-card-remove";
    close.textContent = "×";
    close.title = "Remove this filter";
    close.addEventListener("click", () => this.remove(card));
    return close;
  }

  // Returns the element of a card of an expression: its head (`ƒ`, the
  // expression on one line, "…" of its menu, ✎ that edits it and ×), which moves the card as
  // a column's does, and the expression as written. A right click on the
  // card edits it too (`openExpression`).
  expressionElement(card) {
    const make = (tag, className, text = "") => Object.assign(document.createElement(tag), { className, textContent: text });
    const element = make("div", "filter-card filter-expression-card");
    card.element = element;
    const head = make("div", "filter-card-head");
    const name = make("span", "filter-card-name", oneLine(card.expr));
    const edit = make("button", "filter-card-edit", "✎");
    edit.type = "button";
    edit.title = "Edit the expression";
    edit.setAttribute("aria-label", "Edit expression");
    edit.addEventListener("click", () => this.openExpression(card));
    head.append(make("span", "column-type expression", "ƒ"), name, this.menuButton(card), edit, this.removeButton(card));
    head.title = "Drag to reorder the cards";
    this.attachReorder(card, head);
    const body = make("div", "filter-card-body");
    body.append(make("pre", "filter-expression", card.expr));
    element.append(head, body);
    element.addEventListener("contextmenu", (event) => {
      event.preventDefault();
      this.openExpression(card);
    });
    this.showStash(card);
    return element;
  }

  // Shows a card's list of levels (`levelList`) at the height it was dragged
  // to; before a drag, as high as its rows, 180px at most (CSS).
  fitList(card) {
    const list = card.levelList;
    const sized = card.listHeight !== null;
    list.classList.toggle("sized", sized);
    list.style.height = sized ? `${card.listHeight}px` : "";
  }

  // The bottom edge of a card that lists levels to tick: dragging it down
  // makes the list taller, up lower, `MIN_LIST_HEIGHT` at least and with no
  // upper bound (the pane scrolls). It starts from the height the list
  // shows; a click alone changes nothing. Only the list changes: nothing is
  // sent.
  listHandle(card) {
    const handle = document.createElement("div");
    handle.className = "filter-list-resize";
    handle.title = "Drag to resize the list";
    attachDrag(handle, (event) => {
      const list = card.levelList;
      const startY = event.clientY;
      const startHeight = list.hidden ? 0 : list.getBoundingClientRect().height;
      return {
        move: (e) => {
          // The card was drawn again or removed since: the drag is over.
          if (!list.isConnected || card.levelList !== list) return;
          if (card.listHeight === null && e.clientY === startY) return;
          card.listHeight = Math.max(MIN_LIST_HEIGHT, startHeight + e.clientY - startY);
          list.hidden = false;
          this.fitList(card);
        },
        end: () => {},
      };
    });
    return handle;
  }

  // Ends the move of a card, if one moves, leaving the cards in their order.
  cancelReorder() {
    this.reorder?.cancel();
  }

  // Moves a card by its head, apart from its buttons: a press of the primary
  // button and a move of `REORDER_START` px start it. A copy of the card
  // follows the pointer and a line shows where it goes (`insertionIndex`
  // among the other cards); letting go within the pane puts it there.
  // Letting go outside the pane, Escape or pointercancel leave the order as
  // it was, as do a card added, removed or drawn again and the pane folded
  // meanwhile (`cancelReorder`). With the pointer near the pane's top or
  // bottom edge the pane scrolls (`edgeSpeed`). Only the order of the cards
  // and of the summary changes: their elements move as they are, nothing is
  // sent and no answer waited for is dropped.
  attachReorder(card, head) {
    head.addEventListener("pointerdown", (event) => {
      if (event.button !== 0 || event.target.closest("button") || this.reorder) return;
      const startX = event.clientX;
      const startY = event.clientY;
      const pointerId = event.pointerId;
      head.setPointerCapture(pointerId);
      let x = startX;
      let y = startY;
      let moving = false;
      let preview = null;
      let line = null;
      let frame = 0;
      let last = null;
      // The cards but the one moved, and where it goes among them.
      const others = () => this.cards.filter((c) => c !== card);
      let index = this.cards.indexOf(card);
      const rect = card.element.getBoundingClientRect();
      const place = () => {
        const rest = others();
        const rects = rest.map((c) => c.element.getBoundingClientRect());
        index = insertionIndex(rects, y);
        const box = this.list.getBoundingClientRect();
        const at =
          index < rects.length
            ? rects[index].top - 3
            : rects.length
              ? rects[rects.length - 1].bottom + 3
              : card.element.getBoundingClientRect().top;
        line.style.cssText = `left: ${box.left + 8}px; width: ${Math.max(box.width - 16, 0)}px; top: ${at - 1}px`;
        preview.style.top = `${rect.top + y - startY}px`;
      };
      const scroll = (time) => {
        frame = 0;
        const box = this.body.getBoundingClientRect();
        const inside = x >= box.left && x <= box.right;
        const speed = inside ? edgeSpeed(box.top, box.bottom, y) : 0;
        if (speed === 0) {
          last = null;
          return;
        }
        if (last !== null) {
          const most = this.body.scrollHeight - this.body.clientHeight;
          const to = Math.min(Math.max(this.body.scrollTop + (speed * (time - last)) / 1000, 0), most);
          this.body.scrollTop = to;
          place();
        }
        last = time;
        frame = requestAnimationFrame(scroll);
      };
      const follow = () => {
        if (!frame) frame = requestAnimationFrame(scroll);
      };
      const begin = () => {
        moving = true;
        closeCardMenu();
        preview = card.element.cloneNode(true);
        preview.classList.add("filter-card-preview");
        preview.style.left = `${rect.left}px`;
        preview.style.width = `${rect.width}px`;
        line = document.createElement("div");
        line.className = "filter-card-line";
        document.body.append(preview, line);
        document.body.classList.add("filter-reordering");
        card.element.classList.add("moving");
        place();
      };
      const finish = (put) => {
        this.reorder = null;
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", up);
        window.removeEventListener("pointercancel", cancel);
        window.removeEventListener("keydown", key, true);
        if (head.hasPointerCapture?.(pointerId)) head.releasePointerCapture(pointerId);
        cancelAnimationFrame(frame);
        frame = 0;
        if (!moving) return;
        preview.remove();
        line.remove();
        document.body.classList.remove("filter-reordering");
        card.element.classList.remove("moving");
        if (put) this.moveCard(card, index);
      };
      const move = (e) => {
        if (e.pointerId !== pointerId) return;
        x = e.clientX;
        y = e.clientY;
        if (!moving) {
          if (Math.hypot(x - startX, y - startY) < REORDER_START) return;
          begin();
        }
        place();
        follow();
      };
      const up = (e) => {
        if (e.pointerId !== pointerId) return;
        const box = this.body.getBoundingClientRect();
        const within = e.clientX >= box.left && e.clientX <= box.right && e.clientY >= box.top && e.clientY <= box.bottom;
        finish(within);
      };
      const cancel = (e) => {
        if (e.pointerId === pointerId) finish(false);
      };
      const key = (e) => {
        if (e.key === "Escape") finish(false);
      };
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", up);
      window.addEventListener("pointercancel", cancel);
      window.addEventListener("keydown", key, true);
      this.reorder = { cancel: () => finish(false) };
    });
  }

  // Puts a card at `index` among the other cards, moving its element as it
  // is; the summary follows the new order. The same place changes nothing.
  moveCard(card, index) {
    if (this.cards.indexOf(card) === index) return;
    const rest = this.cards.filter((c) => c !== card);
    rest.splice(index, 0, card);
    this.cards = rest;
    // An element put elsewhere loses the scroll of its lists (and its focus,
    // unless `moveBefore` keeps them): the lists get theirs back.
    const lists = [...card.element.querySelectorAll(".filter-levels")].map((e) => [e, e.scrollTop]);
    const next = rest[index + 1]?.element ?? null;
    if (this.list.moveBefore) this.list.moveBefore(card.element, next);
    else this.list.insertBefore(card.element, next);
    for (const [e, top] of lists) e.scrollTop = top;
    // In `entries`, the card goes before the card now after it, or last.
    const after = rest[index + 1] ? keyOf(rest[index + 1]) : null;
    this.onCards((entries) => {
      const entry = entries.find((e) => keyOf(e) === keyOf(card));
      if (!entry) return entries;
      const out = entries.filter((e) => e !== entry);
      const at = out.findIndex((e) => keyOf(e) === after);
      out.splice(at < 0 ? out.length : at, 0, entry);
      return out;
    });
  }

  numericBody(card, body) {
    const { min, max, integer, temporal } = card.summary;
    // A datetime, date or time column's bounds are typed as text; its
    // values are milliseconds (`ddviz.compute.temporal`).
    const dates = isDateKind(temporal);
    const toText = (v) => (dates ? formatTemporal(temporal, v) : String(v));
    const fromText = (text) => (dates ? parseTemporal(temporal, text) : text === "" ? null : Number(text));
    const note = document.createElement("div");
    note.className = "filter-note";
    note.textContent = `Min ${formatBound(card, min)}  Max ${formatBound(card, max)}`;
    body.append(note);
    if (min === null) {
      note.textContent = "No finite values";
      if (hasNulls(card)) body.append(this.nullRow(card, () => {}));
      return;
    }
    // Dragging moves the bounds; letting go sends them.
    const slider = new RangeSlider(card.summary, card.range, {
      input: (values) => {
        this.unstash(card);
        card.range = values;
        show();
      },
      change: () => this.commit(),
    });
    const boxes = document.createElement("div");
    boxes.className = "filter-range";
    // A datetime's bounds are too long to sit side by side.
    boxes.classList.toggle("dates", dates);
    const inputs = [0, 1].map((i) => {
      const input = document.createElement("input");
      if (dates) {
        input.type = "text";
        input.classList.add("filter-date");
        input.placeholder = formatTemporal(temporal, i === 0 ? min : max);
      } else {
        input.type = "number";
        input.step = integer ? 1 : "any";
      }
      input.value = toText(card.range[i]);
      return input;
    });
    boxes.append(inputs[0], "–", inputs[1]);
    const show = () => {
      slider.set(card.range);
      for (const i of [0, 1]) {
        if (document.activeElement !== inputs[i]) inputs[i].value = toText(card.range[i]);
      }
    };
    inputs.forEach((input, i) => {
      input.addEventListener("change", () => {
        let value = fromText(input.value);
        if (value === null || !Number.isFinite(value)) value = i === 0 ? min : max;
        value = Math.min(Math.max(value, min), max);
        this.unstash(card);
        card.range[i] = i === 0 ? Math.min(value, card.range[1]) : Math.max(value, card.range[0]);
        input.value = toText(card.range[i]);
        show();
        this.commit();
      });
      input.addEventListener("keydown", (event) => {
        if (plainEnter(event)) input.blur();
      });
    });
    const reset = document.createElement("button");
    reset.type = "button";
    reset.className = "filter-reset";
    reset.textContent = "Full range";
    reset.title = "Reset the range to min – max (no filtering)";
    reset.addEventListener("click", () => {
      this.unstash(card);
      card.range = [min, max];
      show();
      this.commit();
    });
    boxes.append(reset);
    body.append(slider.element, boxes);
    if (hasNulls(card)) body.append(this.nullRow(card, () => {}));
    show();
  }

  // Returns the `(null)` row of a card, ticked as the card keeps the missing
  // rows in the way it now sets its condition; a tick takes the card's stash
  // off, calls `after` (which shows the count again) and sends the
  // conditions soon, as a level's.
  nullRow(card, after) {
    const kind = cardKind(card);
    const row = levelRow(MISSING, card.summary.nulls, card.nulls[kind], (checked) => {
      this.unstash(card);
      card.nulls[kind] = checked;
      after();
      this.commitSoon();
    });
    row.classList.add("filter-null");
    return row;
  }

  // The right-click on a level's row of a card that ticks levels (`level`
  // null for the (null) row), as on a legend's item: it ticks that level
  // alone, unticking every other (those the search or the candidates hide
  // too), or, when it is already the only one ticked, unticks them all, as
  // "Clear all". It takes the card's stash off, calls `after` (which shows
  // the ticks, the rows and the count again) and sends the conditions at
  // once, as "Select all" and "Clear all".
  isolate(card, level, after) {
    this.unstash(card);
    const kind = cardKind(card);
    const alone =
      level === null
        ? card.levels.size === 0 && card.nulls[kind]
        : card.levels.size === 1 && card.levels.has(level) && !card.nulls[kind];
    card.levels.clear();
    card.nulls[kind] = !alone && level === null;
    if (!alone && level !== null) card.levels.add(level);
    after();
    this.commit();
  }

  levelBody(card, body) {
    const { levels } = card.summary;
    card.refresh = null;
    if (levels === null) {
      if (card.candidates === false) this.containsBody(card, body);
      else this.candidateBody(card, body);
      return;
    }
    const { bar, counter, toggle, show } = toggleBar("Clear the selected levels (no filtering)");
    const { search, input } = searchBox(
      card.levelQuery,
      "Search levels",
      "Show only the levels that contain every word separated by spaces (in any order, ignoring case; all when empty)",
    );
    const status = searchStatus();
    status.textContent = "No matching levels";
    const list = document.createElement("div");
    list.className = "filter-levels";
    const { picked, pickedList } = pickedPart();
    const labels = new Map();
    for (const [level, n] of levels) {
      const label = levelRow(
        level,
        n,
        card.levels.has(level),
        (checked) =>
          this.tickLevel(card, level, checked, () => {
            // Unticked under "Selected", it leaves.
            if (label.parentElement === pickedList) card.arrange();
            update();
          }),
        hasNulls(card),
      );
      onRightClick(label, () => this.isolate(card, level, redraw));
      labels.set(level, label);
    }
    // The missing rows' row, the last in either order and whatever the search.
    const nullRow = hasNulls(card) ? this.nullRow(card, () => update()) : null;
    if (nullRow) onRightClick(nullRow, () => this.isolate(card, null, redraw));
    // The levels the search matches, which "Select all" ticks.
    let matched = levels;
    // Puts the rows of the levels the search matches in the card's order,
    // and the ticked ones it does not match under "Selected"; the ticks stay
    // as they are.
    card.arrange = () => {
      const words = keywords(card.levelQuery);
      matched = levels.filter(([level]) => matches(level, words));
      const shown = [];
      const apart = [];
      for (const [level] of sortLevels(levels, card.order)) {
        if (matches(level, words)) shown.push(labels.get(level));
        else if (card.levels.has(level)) apart.push(labels.get(level));
      }
      list.replaceChildren(...shown, ...(nullRow ? [nullRow] : []));
      status.hidden = shown.length > 0;
      hideEmptyList(card, list);
      pickedList.replaceChildren(...apart);
      picked.hidden = apart.length === 0;
    };
    // Each keystroke narrows the list, also within an IME conversion.
    input.addEventListener("input", () => {
      card.levelQuery = input.value;
      card.arrange();
      update();
    });
    card.arrange();
    // "Select all" ticks the levels the search lists (all with no words)
    // and the (null) row.
    const selectable = () => {
      if (matched.length === 0 && !nullRow) return NOTHING_TO_SELECT;
      const words = keywords(card.levelQuery).length > 0;
      return selectTitle(words ? "the listed levels" : "levels", nullRow !== null);
    };
    const update = () => {
      const size = card.levels.size;
      const nulls = keepsNulls(card);
      counter.textContent = pickedText(size, levels.length, nulls, `${counted(levels.length, "level")} (select to filter)`);
      show(size > 0 || nulls, selectable());
    };
    // Shows the card's ticks again after a change of many at once: the
    // boxes, the rows under "Selected" and the count.
    const redraw = () => {
      for (const [level, label] of labels) label.querySelector("input").checked = card.levels.has(level);
      if (nullRow) nullRow.querySelector("input").checked = card.nulls.listed;
      card.arrange();
      update();
    };
    toggle.addEventListener("click", () => {
      this.unstash(card);
      const ticked = card.levels.size > 0 || keepsNulls(card);
      if (ticked) card.levels.clear();
      else for (const [level] of matched) card.levels.add(level);
      card.nulls.listed = !ticked && nullRow !== null;
      redraw();
      this.commit();
    });
    update();
    body.append(bar, search, status, list, picked);
    card.levelList = list;
    this.fitList(card);
  }

  // A card of candidates: "Counting candidates…" until the first answer (or its
  // failure), then the switch of its modes over either the search of the
  // candidates or the text box.
  candidateBody(card, body) {
    if (card.candidates === null) {
      if (card.failure) body.append(this.failureLine(card));
      else body.textContent = "Counting candidates…";
      return;
    }
    body.append(this.modeSwitch(card));
    if (card.mode === "contains") {
      this.containsBody(card, body);
      return;
    }
    const { bar, counter, toggle, show } = toggleBar(
      "Clear the selected levels, also those not in the candidates (no filtering)",
    );
    const { search, input } = searchBox(
      card.draft,
      "Search candidates",
      "Find the levels that contain every word separated by spaces (in any order, ignoring case; all when empty). Press Enter or Search",
    );
    const go = document.createElement("button");
    go.type = "button";
    go.className = "filter-reset filter-search-go";
    go.textContent = "Search";
    search.append(go);
    const status = searchStatus();
    const list = document.createElement("div");
    list.className = "filter-levels";
    const more = document.createElement("div");
    more.className = "filter-note filter-truncated";
    more.textContent = `Showing the first ${LISTED}. Narrow the search`;
    const { picked, pickedList } = pickedPart();

    const send = () => {
      card.query = input.value;
      card.draft = input.value;
      this.loadCandidates(card);
    };
    input.addEventListener("input", () => (card.draft = input.value));
    input.addEventListener("keydown", (event) => {
      // The Enter that commits an IME conversion keeps editing.
      if (!plainEnter(event)) return;
      event.preventDefault();
      send();
    });
    go.addEventListener("click", send);

    // "Select all" ticks the candidates the list shows and the (null) row,
    // never those past the first 100.
    const selectable = () => {
      const { levels, truncated } = card.candidates;
      if (card.loading) return { reason: "Loading candidates" };
      if (card.failure) return { reason: "The candidates could not be loaded" };
      if (truncated) return { reason: `More than ${LISTED} candidates match, so none can be selected. Narrow the search` };
      if (levels.length === 0 && !hasNulls(card)) return NOTHING_TO_SELECT;
      return selectTitle("the listed candidates", hasNulls(card));
    };
    const count = () => {
      const size = card.levels.size;
      const nulls = keepsNulls(card);
      const total = card.candidates.n_levels;
      counter.textContent = pickedText(size, total, nulls, `${counted(total, "level")} (search to filter)`);
      show(size > 0 || nulls, selectable());
    };
    // Returns a row of the level `level` (null for the (null) row) that a
    // right-click ticks alone (`isolate`), building the rows again.
    const isolating = (row, level) => {
      onRightClick(row, () => this.isolate(card, level, () => card.refresh()));
      return row;
    };
    // A ticked level the candidates do not list, to untick.
    const showPicked = () => {
      const listed = new Set(card.candidates.levels.map(([level]) => level));
      const outside = [...card.levels].filter((level) => !listed.has(level));
      pickedList.replaceChildren(
        ...outside.map((level) =>
          isolating(
            levelRow(
              level,
              null,
              true,
              () => {
                this.unstash(card);
                card.levels.delete(level);
                showPicked();
                count();
                this.commitSoon();
              },
              hasNulls(card),
            ),
            level,
          ),
        ),
      );
      picked.hidden = outside.length === 0;
    };
    card.refresh = () => {
      const { levels, truncated } = card.candidates;
      status.replaceChildren();
      if (card.loading) status.textContent = "Loading candidates…";
      else if (card.failure) status.append(this.failureLine(card));
      else if (levels.length === 0) status.textContent = "No matching candidates";
      status.hidden = !status.hasChildNodes();
      list.classList.toggle("loading", card.loading);
      // The missing rows' row comes last whatever the search, past the
      // candidates it does not count.
      const missing = hasNulls(card);
      list.replaceChildren(
        ...levels.map(([level, n]) =>
          isolating(
            levelRow(level, n, card.levels.has(level), (checked) => this.tickLevel(card, level, checked, count), missing),
            level,
          ),
        ),
        ...(missing ? [isolating(this.nullRow(card, count), null)] : []),
      );
      hideEmptyList(card, list);
      more.hidden = !truncated;
      showPicked();
      count();
    };
    toggle.addEventListener("click", () => {
      this.unstash(card);
      const ticked = card.levels.size > 0 || keepsNulls(card);
      if (ticked) card.levels.clear();
      else for (const [level] of card.candidates.levels) card.levels.add(level);
      card.nulls.pick = !ticked && hasNulls(card);
      card.refresh();
      this.commit();
    });
    body.append(bar, search, status, list, more, picked);
    card.levelList = list;
    this.fitList(card);
    card.refresh();
  }

  // Ticks (`checked`) or unticks a level of a card, taking its stash off,
  // then calls `after` (which shows the count again) and sends the conditions
  // soon.
  tickLevel(card, level, checked, after) {
    this.unstash(card);
    if (checked) card.levels.add(level);
    else card.levels.delete(level);
    after();
    this.commitSoon();
  }

  // The error of a card's candidates, with a button that asks again.
  failureLine(card) {
    const line = document.createElement("div");
    line.className = "filter-error";
    const text = document.createElement("span");
    text.textContent = `Error: ${card.failure}`;
    const retry = document.createElement("button");
    retry.type = "button";
    retry.className = "filter-reset";
    retry.textContent = "Retry";
    retry.title = "Load the candidates again with the same search and order";
    retry.addEventListener("click", () => this.loadCandidates(card));
    line.append(text, retry);
    return line;
  }

  // The switch between ticking candidates and typing the text the values
  // contain; each mode keeps its own state. A switch takes the stash off.
  modeSwitch(card) {
    const bar = document.createElement("div");
    bar.className = "filter-mode";
    bar.setAttribute("role", "group");
    for (const [mode, text, title] of [
      ["pick", "Select levels", "Keep only the rows whose value is one of the levels searched and checked"],
      ["contains", "Contains", "Keep only the rows that contain every word typed"],
    ]) {
      const button = document.createElement("button");
      button.type = "button";
      button.dataset.mode = mode;
      button.textContent = text;
      button.title = title;
      button.setAttribute("aria-pressed", String(card.mode === mode));
      button.addEventListener("click", () => {
        if (card.mode === mode) return;
        card.mode = mode;
        card.stashed = false;
        this.renderCard(card);
        this.commit();
      });
      bar.append(button);
    }
    return bar;
  }

  // A column with too many levels to list is filtered by the text its kept
  // values contain: every word of it, in any order, literally and ignoring
  // case (`ddviz.shared.keywords`); a blank box keeps every row.
  containsBody(card, body) {
    const { n_levels: count } = card.summary;
    const note = document.createElement("div");
    note.className = "filter-note";
    if (card.candidates) {
      note.textContent = `Filter ${counted(card.candidates.n_levels, "level")} by text`;
    } else {
      note.textContent = `Too many levels (about ${count.toLocaleString("en-US")}): filter by text`;
    }
    const bar = document.createElement("div");
    bar.className = "filter-contains";
    const input = document.createElement("input");
    input.type = "text";
    input.value = card.contains;
    input.placeholder = "Text to contain";
    input.title = "Keep only the rows that contain every word separated by spaces (in any order, ignoring case; no filtering when empty)";
    input.addEventListener("change", () => {
      this.unstash(card);
      card.contains = input.value.trim();
      this.commit();
    });
    input.addEventListener("keydown", (event) => {
      // The Enter that commits an IME conversion keeps editing.
      if (plainEnter(event)) input.blur();
    });
    bar.append(input);
    body.append(note, bar);
    if (hasNulls(card)) body.append(this.nullRow(card, () => {}));
  }
}

// Where the filter pane goes back to when a change of the filter fails: the
// state of the pane (`FilterPane.snapshot`) that the result drawn last was
// aggregated with. A request keeps the state it is sent with as a candidate
// (`propose`), which becomes the point once its result is drawn (`confirm`),
// as the figure does; a candidate older than the point never replaces it.
export class RestorePoint {
  constructor(state = []) {
    this.state = state;
    this.order = 0;
    this.confirmed = 0;
  }

  // Returns the candidate of a request sent with the pane's state `state`.
  propose(state) {
    return { state, order: ++this.order };
  }

  // Makes a candidate the point, its request's result being drawn, unless a
  // later one already is.
  confirm(candidate) {
    if (candidate.order <= this.confirmed) return;
    this.confirmed = candidate.order;
    this.state = candidate.state;
  }

  // Returns the state to go back to: that of the result drawn last.
  point() {
    return this.state;
  }
}
