// A slider over the range of a numeric or temporal column (the minimum and
// the maximum of `GET /api/summary`): two thumbs for a range, or one for a
// threshold. A value is rounded as the column shows it: a date to days, a
// datetime or time to microseconds, an integer to integers, another number
// to 6 significant digits. The filter pane's cards (filters.js) and the
// dialog of the flag columns (flagdialog.js) show it.
import { isDateKind } from "./temporal.js";

// Steps of a slider over the column's range.
const STEPS = 1000;
const MS_PER_DAY = 86_400_000;

// Returns `{toStep, fromStep}`: the step of a value of the column summed up
// in `summary` (`{min, max, integer, temporal}`, `min` not null), and the
// value of a step, rounded as the column shows it.
export function sliderScale({ min, max, integer, temporal }) {
  const span = max - min;
  const dates = isDateKind(temporal);
  const toStep = (v) => (span > 0 ? Math.round(((v - min) / span) * STEPS) : 0);
  const fromStep = (s) => {
    if (s <= 0) return min;
    if (s >= STEPS) return max;
    const v = min + (span * s) / STEPS;
    // A date steps by days, as it is shown; a datetime or time keeps its
    // microseconds (6 digits of milliseconds since 1970 are days).
    if (temporal === "date") return Math.round(v / MS_PER_DAY) * MS_PER_DAY;
    if (dates) return Math.round(v * 1000) / 1000;
    return integer ? Math.round(v) : Number(v.toPrecision(6));
  };
  return { toStep, fromStep };
}

// The slider of a column summed up in `summary`, at `values` (one value or
// two, the lower first). Dragging a thumb calls `input(values, i)` with the
// values moved and the thumb's index (the thumbs of a range do not cross);
// letting it go calls `change(values)`. With one thumb, the bar is filled
// from the thumb up (`side` "above") or down ("below"). `element` is the
// slider to place.
export class RangeSlider {
  constructor(summary, values, { input = () => {}, change = () => {}, side = "above" } = {}) {
    this.scale = sliderScale(summary);
    this.side = side;
    this.element = document.createElement("div");
    this.element.className = "filter-slider";
    this.fill = document.createElement("div");
    this.fill.className = "filter-slider-fill";
    this.thumbs = values.map(() => {
      const thumb = document.createElement("input");
      thumb.type = "range";
      thumb.min = 0;
      thumb.max = STEPS;
      thumb.disabled = summary.max === summary.min;
      return thumb;
    });
    this.element.append(this.fill, ...this.thumbs);
    this.values = [...values];
    this.thumbs.forEach((thumb, i) => {
      thumb.addEventListener("input", () => {
        input(this.move(i, Number(thumb.value)), i);
      });
      thumb.addEventListener("change", () => change([...this.values]));
    });
    this.set(values);
  }

  // Moves the thumb `i` to `step`, kept on its side of the other thumb;
  // returns the values.
  move(i, step) {
    if (this.thumbs.length === 2) {
      const other = Number(this.thumbs[1 - i].value);
      step = i === 0 ? Math.min(step, other) : Math.max(step, other);
    }
    this.values[i] = this.scale.fromStep(step);
    this.show();
    return [...this.values];
  }

  // Shows `values` (as many as the thumbs).
  set(values) {
    this.values = [...values];
    this.show();
  }

  show() {
    this.thumbs.forEach((thumb, i) => {
      thumb.value = this.scale.toStep(this.values[i]);
    });
    const at = this.thumbs.map((t) => (Number(t.value) / STEPS) * 100);
    let [a, b] = at;
    if (at.length === 1) [a, b] = this.side === "above" ? [at[0], 100] : [0, at[0]];
    this.fill.style.left = `${a}%`;
    this.fill.style.width = `${b - a}%`;
  }
}
