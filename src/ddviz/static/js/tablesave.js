// The save of the whole table as Parquet (docs/spec/selection-and-table.md, "データの保存", Issue
// #634): the dialog the window's `File → Save table as Parquet…` opens
// (titlebar.js, through app.js), where the rows are picked, `All filtered
// rows` (the rows the local filter keeps, the default) or `All rows`. Save
// closes it and starts the save of every column (`POST /api/plot-data/table`)
// as the plot's saves run (`saves.js`): the toast, its progress and cancel,
// the Downloads folder. While an export runs, Save is off and a note says
// why. The rows picked stay until the page is reloaded, as the radios of the
// plot bar's save menu (datamenu.js).

// The rows to pick: the value sent (`TableDataRequest.rows`) and its label.
const ROWS = [
  ["filtered", "All filtered rows"],
  ["all", "All rows"],
];
export const WAIT_NOTE = "You can save when the export ends";

function element(tag, className, text) {
  const made = document.createElement(tag);
  if (className) made.className = className;
  if (text !== undefined) made.textContent = text;
  return made;
}

// The dialog in `dialog`. `saves` runs the saves (`running` while one is
// written); `start(rows)` starts the save of the rows picked.
export class TableSaveDialog {
  constructor(dialog, { saves, start }) {
    this.dialog = dialog;
    this.saves = saves;
    this.start = start;
    this.rows = "filtered";
    dialog.classList.add("join-dialog", "table-save-dialog");
    const choice = element("div", "join-choice");
    choice.setAttribute("role", "radiogroup");
    const label = element("span", "join-choice-label", "Rows");
    label.id = "table-save-rows";
    choice.setAttribute("aria-labelledby", label.id);
    choice.append(label);
    this.radios = ROWS.map(([value, text]) => {
      const row = element("label", "table-save-row");
      const radio = element("input");
      Object.assign(radio, { type: "radio", name: "table-save-rows", value });
      radio.addEventListener("change", () => {
        if (radio.checked) this.rows = value;
      });
      row.append(radio, ` ${text}`);
      choice.append(row);
      return radio;
    });
    this.note = element("p", "table-save-note", WAIT_NOTE);
    this.saveButton = element("button", "primary table-save", "Save");
    this.saveButton.type = "button";
    this.saveButton.addEventListener("click", () => this.save());
    const cancel = element("button", "table-save-cancel", "Cancel");
    cancel.type = "button";
    cancel.addEventListener("click", () => dialog.close());
    const buttons = element("div", "join-buttons");
    buttons.append(this.saveButton, cancel);
    dialog.replaceChildren(element("h2", "join-title", "Save table as Parquet"), choice, this.note, buttons);
  }

  get isOpen() {
    return this.dialog.open;
  }

  // Opens the dialog with the rows picked last checked and the focus on Save
  // (on the radios while Save is off).
  open() {
    for (const radio of this.radios) radio.checked = radio.value === this.rows;
    this.update();
    this.dialog.showModal();
    (this.saveButton.disabled ? this.radios.find((r) => r.checked) : this.saveButton).focus();
  }

  // Turns Save off, with the note, while an export runs; the saves call it
  // whenever one starts or ends.
  update() {
    this.saveButton.disabled = this.saves.running;
    this.note.hidden = !this.saves.running;
  }

  // Closes the dialog and starts the save of the rows picked; nothing while
  // an export runs.
  save() {
    if (this.saves.running) return;
    this.dialog.close();
    this.start(this.rows);
  }
}
