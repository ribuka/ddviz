// The value of a flag's condition in its dialog (flagdialog.js, docs/spec/flags.md
// "フラグ列"): the field of a threshold, the two of a range, or the text of
// a categorical column, read as the server takes them (`ddviz.server.flags`).
// A datetime, date or time is typed as text as the filter reads it
// (temporal.js), with a button that opens the browser's own picker. A
// numeric or temporal column has a slider over its range (`GET
// /api/summary`, rangeslider.js); the text of `=` and `!=` has candidates
// among the column's levels (`GET /api/filter-levels`).
import { formatTemporal, isDateKind, parseTemporal } from "./temporal.js";
import { RANGE_OP } from "./flagtexts.js";
import { RangeSlider } from "./rangeslider.js";

const NOT_A_NUMBER = "Enter a number";
const NOT_A_DATE = "Enter a date and time";
const BAD_RANGE = "Make the range [lower, upper]";
const SUMMARY_RETRY_MS = 300;
const SEARCH_WAIT_MS = 200;
// Most candidates shown under the text.
const CANDIDATES = 20;
// The input of the browser's picker of each date kind, with its step.
const PICKERS = { datetime: ["datetime-local", "0.001"], date: ["date", null], time: ["time", "0.001"] };

// Returns a bound typed as `text` in a column of the temporal kind
// `temporal` (null for a number, seconds for a duration): `{value}`,
// `{empty: true}` for blank text, or `{error}` for text it cannot read.
export function readBound(text, temporal) {
  const trimmed = text.trim();
  if (trimmed === "") return { empty: true };
  if (isDateKind(temporal)) {
    const value = parseTemporal(temporal, trimmed);
    return value === null ? { error: NOT_A_DATE } : { value };
  }
  const value = Number(trimmed);
  return Number.isFinite(value) ? { value } : { error: NOT_A_NUMBER };
}

// Returns the value of the condition `op` typed as `texts` (one field, or a
// range's two): `{value}` (a number, `[lo, hi]` or a text), `{empty: true}`
// while a field needed is blank, or `{error}`. The text of `=` and `!=`
// may be empty; that of `contains` needs a keyword.
export function readCondition(op, texts, temporal) {
  if (op === "eq" || op === "ne") return { value: texts[0] };
  if (op === "contains") return texts[0].trim() ? { value: texts[0] } : { empty: true };
  const bounds = texts.map((text) => readBound(text, temporal));
  const failed = bounds.find((b) => b.error);
  if (failed) return failed;
  if (bounds.some((b) => b.empty)) return { empty: true };
  if (op !== RANGE_OP) return { value: bounds[0].value };
  const [lo, hi] = bounds.map((b) => b.value);
  return lo <= hi ? { value: [lo, hi] } : { error: BAD_RANGE };
}

// Returns a value of a column as its field shows it: a datetime, date or
// time as the filter writes it, a number as is.
export function boundField(value, temporal) {
  return isDateKind(temporal) ? formatTemporal(temporal, value) : String(value);
}

// Returns the value of the browser's picker of the date kind `kind` for the
// value `value` (milliseconds): `2026-10-31T15:00:00.123`, `2026-10-31` or
// `15:00:00.123`.
export function pickerValue(kind, value) {
  const shown = formatTemporal(kind, value);
  if (kind === "datetime") return shown.slice(0, 23).replace(" ", "T");
  if (kind === "time") return shown.slice(0, 12);
  return shown;
}

// The fields of the value of a flag's condition. `changed()` is called when
// the value typed may have changed.
export class FlagValues {
  constructor(changed) {
    this.changed = changed;
    this.element = document.createElement("div");
    this.element.className = "flag-values";
    this.fields = document.createElement("div");
    this.fields.className = "flag-fields";
    this.error = document.createElement("span");
    this.error.className = "flag-value-error";
    this.candidates = document.createElement("div");
    this.candidates.className = "flag-candidates";
    this.sliderBox = document.createElement("div");
    this.sliderBox.className = "flag-slider";
    this.element.append(this.fields, this.error, this.candidates, this.sliderBox);
    this.inputs = [];
    this.summary = null;
    this.slider = null;
    // Raised at each open and close: an older answer is dropped.
    this.generation = 0;
    this.searchTimer = null;
  }

  // Shows the fields of the column `column` (`{name, numeric, temporal}`)
  // and the operator `op`, empty, and asks for the column's summary.
  open(column, op) {
    this.close();
    this.column = column;
    this.temporal = column.numeric ? column.temporal : null;
    this.summary = null;
    // Another column: nothing typed for the last one is kept.
    this.inputs = [];
    this.error.textContent = "";
    this.setOp(op);
    if (column.numeric) this.loadSummary(this.generation);
  }

  // Drops the answers still awaited.
  close() {
    this.generation++;
    clearTimeout(this.searchTimer);
  }

  // Shows the fields of the operator `op`: one, or two for a range, keeping
  // the text typed in the first.
  setOp(op) {
    this.op = op;
    const kept = this.inputs.map((input) => input.value);
    const count = op === RANGE_OP ? 2 : 1;
    this.inputs = Array.from({ length: count }, (_, i) => this.field(i, kept[i] ?? ""));
    const parts = this.inputs.map((input) => this.withPicker(input));
    if (count === 2) parts.splice(1, 0, document.createTextNode("–"));
    this.fields.replaceChildren(...parts);
    this.candidates.replaceChildren();
    this.showSlider();
  }

  // Returns the field `i` holding `text`.
  field(i, text) {
    const input = document.createElement("input");
    input.type = "text";
    input.className = "flag-value";
    input.value = text;
    let label = "Value";
    if (this.op === RANGE_OP) label = i === 0 ? "Lower end" : "Upper end";
    input.setAttribute("aria-label", label);
    input.addEventListener("input", () => {
      this.typed();
      if (this.op === "eq" || this.op === "ne") this.search();
    });
    return input;
  }

  // Returns `input`, beside the button of the browser's picker for a
  // datetime, date or time column.
  withPicker(input) {
    const picker = PICKERS[this.temporal];
    if (!picker) return input;
    const hidden = document.createElement("input");
    [hidden.type] = picker;
    if (picker[1]) hidden.step = picker[1];
    hidden.className = "flag-picker-input";
    hidden.tabIndex = -1;
    hidden.setAttribute("aria-hidden", "true");
    hidden.addEventListener("change", () => {
      const value = parseTemporal(this.temporal, hidden.value);
      if (value === null) return;
      input.value = formatTemporal(this.temporal, value);
      this.typed();
    });
    const button = document.createElement("button");
    button.type = "button";
    button.className = "flag-picker";
    button.textContent = "📅";
    button.title = "Pick from the calendar";
    button.addEventListener("click", () => {
      const found = readBound(input.value, this.temporal);
      hidden.value = found.value === undefined ? "" : pickerValue(this.temporal, found.value);
      hidden.showPicker();
    });
    const box = document.createElement("span");
    box.className = "flag-field";
    box.append(input, button, hidden);
    return box;
  }

  // Returns the texts of the fields.
  texts() {
    return this.inputs.map((input) => input.value);
  }

  // Returns the value typed (`readCondition`).
  read() {
    return readCondition(this.op, this.texts(), this.temporal);
  }

  // After the text changed: the error, the slider, then `changed`.
  typed() {
    const found = this.read();
    this.error.textContent = found.error ?? "";
    if (this.slider && found.value !== undefined) {
      const values = Array.isArray(found.value) ? found.value : [found.value];
      this.slider.set(values.map((v) => Math.min(Math.max(v, this.summary.min), this.summary.max)));
    }
    this.changed();
  }

  // Shows the error of the value now (one of a blank field stays unshown).
  showError() {
    this.error.textContent = this.read().error ?? "";
  }

  // Fetches the summary of a numeric or temporal column for the slider,
  // again while the plot pool converts.
  async loadSummary(generation) {
    for (;;) {
      let response;
      try {
        response = await fetch(`/api/summary?${new URLSearchParams({ column: this.column.name })}`);
      } catch {
        return;
      }
      if (generation !== this.generation) return;
      if (response.status === 409) {
        await new Promise((resolve) => setTimeout(resolve, SUMMARY_RETRY_MS));
        if (generation !== this.generation) return;
        continue;
      }
      if (!response.ok) return;
      this.summary = await response.json();
      if (generation === this.generation) this.showSlider();
      return;
    }
  }

  // Shows the slider of the operator, at the values typed (the ends of the
  // column's range otherwise); none without a finite value or for a
  // categorical column.
  showSlider() {
    this.slider = null;
    this.sliderBox.replaceChildren();
    const summary = this.summary;
    if (!summary || summary.min === null || summary.min === undefined) return;
    const count = this.inputs.length;
    const ends = count === 2 ? [summary.min, summary.max] : [summary.min];
    const found = this.read();
    let values = ends;
    if (found.value !== undefined) values = Array.isArray(found.value) ? found.value : [found.value];
    values = values.map((v) => Math.min(Math.max(v, summary.min), summary.max));
    const side = this.op === "lt" || this.op === "le" ? "below" : "above";
    this.slider = new RangeSlider(summary, values, { side, input: (moved, i) => this.slid(moved[i], i) });
    this.sliderBox.append(this.slider.element);
  }

  // Writes the value the slider's thumb `i` moved to into its field.
  slid(value, i) {
    this.inputs[i].value = boundField(value, this.temporal);
    this.error.textContent = this.read().error ?? "";
    this.changed();
  }

  // Asks for the levels of the column holding the text typed, once typing
  // paused; shows them under the field.
  search() {
    clearTimeout(this.searchTimer);
    const generation = this.generation;
    const query = this.inputs[0].value;
    this.searchTimer = setTimeout(() => this.loadCandidates(generation, query), SEARCH_WAIT_MS);
  }

  async loadCandidates(generation, query) {
    let found = null;
    try {
      const params = new URLSearchParams({ column: this.column.name, q: query, order: "count" });
      const response = await fetch(`/api/filter-levels?${params}`);
      if (response.ok) found = await response.json();
    } catch {
      found = null;
    }
    const searching = this.op === "eq" || this.op === "ne";
    if (generation !== this.generation || !searching || query !== this.inputs[0].value) return;
    const levels = (found?.levels ?? []).map(([level]) => level).filter((level) => typeof level === "string");
    this.candidates.replaceChildren(
      ...levels.slice(0, CANDIDATES).map((level) => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "flag-candidate";
        button.textContent = level;
        button.addEventListener("click", () => {
          this.inputs[0].value = level;
          this.candidates.replaceChildren();
          this.typed();
        });
        return button;
      }),
    );
  }

  // Puts the focus on the first field.
  focus() {
    this.inputs[0].focus();
  }
}
