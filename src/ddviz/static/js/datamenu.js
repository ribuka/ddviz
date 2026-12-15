// The menus that save rows of the plot (`ddviz.compute.tasks.plotdata`) as a
// CSV or a Parquet file: the plot bar's save button saves the plot's rows,
// the statistics of its box plots and bar charts when it draws either
// (`ddviz.compute.statstable`, no radios), or the selected rows while there
// is a selection (Issue #662), and the join
// dialog's save button the rows of both tables of its dry run (its own
// radios of the columns, `joindialog.js`). Radios pick the rows (drawn, or
// every row the filter keeps; not while there is a selection) and the
// columns (drawn, or all), kept by the page until it is reloaded: the rows
// picked come back once the selection ends. A format closes the menu and
// starts the save (`saves.js`), whose progress and end show in a toast; no
// format while an export runs, nor while the selected rows are gathered or
// there are none. A click outside or Esc closes the menu. In a browser, the
// plot bar menu's last item opens the history of the saves (in the window,
// the title bar's button does).
import { Popup } from "./popup.js";
import { selectionFlagBlocked } from "./selectionflagdialog.js";

const FORMATS = [
  ["csv", "CSV"],
  ["parquet", "Parquet"],
];
const CHOICES = [
  {
    key: "rows",
    heading: "Rows",
    options: [
      ["drawn", "Drawn rows"],
      ["filtered", "All filtered rows"],
    ],
  },
  {
    key: "columns",
    heading: "Columns",
    options: [
      ["drawn", "Drawn columns"],
      ["all", "All columns"],
    ],
  },
];

// The rows and columns picked, until the page is reloaded.
const picked = { rows: "drawn", columns: "drawn" };

// The menu. A press on its button does not close it: the button's click
// opens it again (`openDataMenu` closes it first).
const popup = new Popup();

function close() {
  popup.close();
}

// Returns a group of radios of a choice, which change `picked` (the choices
// the caller holds) and keep the menu open.
function radioGroup(choice, picked) {
  const group = document.createElement("div");
  group.className = "data-menu-group";
  group.setAttribute("role", "radiogroup");
  const head = document.createElement("div");
  head.className = "scale-menu-heading";
  head.id = `data-menu-${choice.key}`;
  head.textContent = choice.heading;
  group.setAttribute("aria-labelledby", head.id);
  group.append(head);
  const radios = choice.options.map(([value, text]) => {
    const radio = document.createElement("button");
    radio.type = "button";
    radio.className = "scale-menu-item data-menu-radio";
    radio.setAttribute("role", "radio");
    radio.textContent = text;
    radio.dataset.value = value;
    radio.addEventListener("click", () => {
      picked[choice.key] = value;
      for (const r of radios) r.setAttribute("aria-checked", String(r === radio));
    });
    radio.setAttribute("aria-checked", String(picked[choice.key] === value));
    group.append(radio);
    return radio;
  });
  return group;
}

function separator() {
  const line = document.createElement("div");
  line.className = "scale-menu-separator";
  return line;
}

// Returns a note of the menu, under its formats.
function menuNote(text) {
  const note = document.createElement("div");
  note.className = "data-menu-note";
  note.textContent = text;
  return note;
}

// Returns a new menu with its heading, the radios of `choices` (their values
// in `picked`) and a separator after them, then a button of each format, which closes
// the menu and calls `start(format)`. The formats are disabled, and a note
// says why, when `blocked` tells why the rows cannot be saved, and while an
// export runs.
function saveMenu(heading, choices, picked, saves, start, blocked = "") {
  close();
  saves.closeHistory();
  const menu = document.createElement("div");
  menu.className = "scale-menu data-menu";
  const head = document.createElement("div");
  head.className = "scale-menu-heading";
  head.textContent = heading;
  menu.append(head, ...choices.map((choice) => radioGroup(choice, picked)));
  if (choices.length > 0) menu.append(separator());
  for (const [format, text] of FORMATS) {
    const button = document.createElement("button");
    button.type = "button";
    button.className = "scale-menu-item";
    button.textContent = text;
    button.disabled = saves.running || blocked !== "";
    button.addEventListener("click", () => {
      close();
      start(format);
    });
    menu.append(button);
  }
  if (blocked !== "") menu.append(menuNote(blocked));
  if (saves.running) menu.append(menuNote("You can save when the export ends"));
  return menu;
}

// Returns the menu of the plot's rows: `drawn` returns `{task, filters,
// statistics}`, the task of the overview drawn, the page's local filter and
// whether the plot draws box plots or bar charts, or null without a plot;
// the rows are chosen by that filter, not the overview's,
// which is older while zoomed or under the lock of the axes, and until the
// overview of a new filter comes (Issue #438).
function plotRowsMenu(drawn, saves) {
  return saveMenu("Save data", CHOICES, picked, saves, (format) => {
    const plot = drawn();
    const request =
      plot === null
        ? { error: "No graph" }
        : { url: `/api/plot-data/${plot.task}`, fields: { ...picked, filters: plot.filters } };
    saves.start(format, request);
  });
}

// Returns the menu of the statistics of the plot's box plots and bar charts
// (`POST /api/plot-data/{task}/statistics`): no radios. `drawn` is
// `plotRowsMenu`'s; the statistics are of the page's local filter too.
function statisticsMenu(drawn, saves) {
  return saveMenu("Save statistics", [], picked, saves, (format) => {
    const plot = drawn();
    const request =
      plot === null
        ? { error: "No graph" }
        : { url: `/api/plot-data/${plot.task}/statistics`, fields: { filters: plot.filters } };
    saves.start(format, request);
  });
}

// Returns the menu of the selected rows (`POST /api/plot-data/selection`),
// so no radios of the rows; the columns are those `picked` holds. Its
// formats are off while the selected rows are gathered or there are none
// (`selection`, `selectionFlagBlocked`'s reasons of the selection).
function selectedRowsMenu(selection, saves) {
  const columns = CHOICES.filter((c) => c.key === "columns");
  const { gathering, rows } = selection;
  const blocked = selectionFlagBlocked({ selected: true, gathering, rows });
  const start = (format) =>
    saves.start(format, { url: "/api/plot-data/selection", fields: { columns: picked.columns } });
  return saveMenu("Save selected rows", columns, picked, saves, start, blocked);
}

// Returns the menu of the plot bar's button: of the selected rows while there
// is a selection (`state`), of the statistics of a plot that draws box plots
// or bar charts, of the plot's rows otherwise.
function plotMenu(state, drawn, saves) {
  if (state.selected) return selectedRowsMenu(state, saves);
  return drawn()?.statistics ? statisticsMenu(drawn, saves) : plotRowsMenu(drawn, saves);
}

// Opens the menu under `anchor` (the plot bar's button), as `plotMenu` picks
// it. `selection()` returns `{selected, gathering, rows}`, whether there is a
// selection, whether its rows are gathered and how many there are
// (`selectionFlagState`); `drawn` is `plotRowsMenu`'s, whose `statistics`
// tells whether the plot draws box plots or bar charts. `saves` runs the
// saves (`saves.js`).
export function openDataMenu(anchor, drawn, saves, selection) {
  const menu = plotMenu(selection(), drawn, saves);
  if (!saves.desktop) {
    const history = document.createElement("button");
    history.type = "button";
    history.className = "scale-menu-item";
    history.textContent = "Save history…";
    history.disabled = saves.empty;
    history.addEventListener("click", () => {
      close();
      saves.openHistory(anchor);
    });
    menu.append(separator(), history);
  }
  popup.openUnder(menu, anchor, { align: "right", gap: 4 });
}

// The join dialog's columns of the rows of both tables (`POST
// /api/plot-data/join-rows`): the key columns, or all.
const JOIN_COLUMNS = {
  key: "columns",
  heading: "Columns",
  options: [
    ["key", "Key columns"],
    ["all", "All columns"],
  ],
};

// Opens the menu of the join dialog's save button under `anchor`, in that
// dialog (`Popup.openUnder`): the radios of the columns, whose choice
// `picked.columns` the dialog holds, and the formats, which call
// `start(format)`.
export function openJoinRowsMenu(anchor, saves, picked, start) {
  const menu = saveMenu("Save row list", [JOIN_COLUMNS], picked, saves, start);
  popup.openUnder(menu, anchor, { align: "right", gap: 4 });
}

// Closes the menu, when one is open.
export function closeDataMenu() {
  close();
}
