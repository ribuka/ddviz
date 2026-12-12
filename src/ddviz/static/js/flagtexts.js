// The conditions of the flag columns (docs/spec/flags.md, "フラグ列"), written as
// the server writes them (`ddviz.shared.flags`): the operators of each kind
// of column, how a value is written, the default values and name of a
// flag, and the body of `POST /api/flags`. A temporal value is the column's
// number (milliseconds; seconds for a duration).
import { counted } from "./plural.js";
import { formatTemporal, isDateKind } from "./temporal.js";

// The operators of a numeric or temporal column, with the signs of either
// side of a threshold (`THRESHOLD_OPS`), then the range's.
export const THRESHOLD_OPS = [
  ["gt", ">", "<="],
  ["ge", ">=", "<"],
  ["lt", "<", ">="],
  ["le", "<=", ">"],
];
export const RANGE_OP = "between";
// The operators of a categorical column, with the words of either side.
export const TEXT_OPS = [
  ["eq", "=", "!="],
  ["ne", "!=", "="],
  ["contains", "contains", "not contains"],
];

// Returns the operators the dialog offers for a column (`{numeric}`), in
// its order, each `[op, text]`, and the default one.
export function columnOperators(column) {
  if (!column.numeric) return { ops: TEXT_OPS.map(([op, held]) => [op, held]), first: "eq" };
  return { ops: [...THRESHOLD_OPS.map(([op, held]) => [op, held]), [RANGE_OP, RANGE_OP]], first: "ge" };
}

// Returns the digits of `text` with a decimal point put `point` digits from
// the start (left of the digits when negative, with zeros).
function placePoint(digits, point) {
  if (point <= 0) return `0.${"0".repeat(-point)}${digits}`;
  if (point >= digits.length) return digits + "0".repeat(point - digits.length);
  return `${digits.slice(0, point)}.${digits.slice(point)}`;
}

// Returns how the number `value` (finite) is written in a flag's name and
// values, as the server writes it (`ddviz.shared.flags.value_text`):
// Python's repr of a float, the shortest digits that read back as the
// number, in exponent form below 1e-4 and from 1e16 (`1e-05`, `1e+16`),
// without a trailing `.0` (`10`); -0 is `-0`.
export function flagValueText(value) {
  const sign = value < 0 || Object.is(value, -0) ? "-" : "";

  const [mantissa, power] = Math.abs(value).toExponential().split("e");
  const exponent = Number(power);
  const digits = mantissa.replace(".", "");
  if (exponent < -4 || exponent >= 16) {
    const size = String(Math.abs(exponent)).padStart(2, "0");
    return `${sign}${mantissa}e${exponent < 0 ? "-" : "+"}${size}`;
  }
  return sign + placePoint(digits, exponent + 1);
}

// Returns a time of day `HH:MM:SS.ffffff` without the trailing zeros of
// its fraction, then without zero seconds.
function shortClock(clock) {
  const [hms, fraction] = clock.split(".");
  const kept = fraction.replace(/0+$/, "");
  if (kept) return `${hms}.${kept}`;
  return hms.endsWith(":00") ? hms.slice(0, -3) : hms;
}

// Returns how a threshold or an end of a range of a column of the temporal
// kind `temporal` (null for a number) is written (`bound_text`): a
// datetime, date or time as shown without the zeros at its end
// (`2026-10-31 15:00`, `2026-10-31` at midnight, `15:00:30.5`), another
// value as `flagValueText`.
export function boundText(value, temporal) {
  const shown = isDateKind(temporal) ? formatTemporal(temporal, value) : null;
  if (shown === null) return flagValueText(value);
  if (temporal === "date") return shown;
  const at = shown.lastIndexOf(" ");
  const clock = shortClock(shown.slice(at + 1));
  if (at < 0) return clock;
  const day = shown.slice(0, at);
  return clock === "00:00" ? day : `${day} ${clock}`;
}

// Returns the value `value` of the condition `op` as its sides write it:
// `[lo, hi]` for a range, the text of a categorical column, or the bound.
function shownValue(op, value, temporal) {
  if (op === RANGE_OP) return `[${boundText(value[0], temporal)}, ${boundText(value[1], temporal)}]`;
  if (TEXT_OPS.some(([o]) => o === op)) return value;
  return boundText(value, temporal);
}

// Returns the default values of the flag of `op` and `value` (`flag_texts`):
// that of the rows the condition holds of, then that of the others,
// without white space at either end.
export function flagTexts(op, value, temporal = null) {
  const shown = shownValue(op, value, temporal);
  if (op === RANGE_OP) return [`in ${shown}`, `not in ${shown}`];
  const [, held, other] = [...THRESHOLD_OPS, ...TEXT_OPS].find(([o]) => o === op);
  return [`${held} ${shown}`.trim(), `${other} ${shown}`.trim()];
}

// Returns the default name of the flag of `column` by `op` and `value`
// before a clash moves it (`flag_name`); `<column>_<op>_` while the value
// cannot be read (null).
export function flagName(column, op, value, temporal = null) {
  if (value === null) return `${column}_${op}_`;
  if (op === RANGE_OP) return `${column}_${op}_${boundText(value[0], temporal)}_${boundText(value[1], temporal)}`;
  return `${column}_${op}_${shownValue(op, value, temporal)}`;
}

// A flag of a card of the local filter names its levels while they are at
// most this many, else counts them (`ddviz.shared.flags.NAMED_LEVELS`).
const NAMED_LEVELS = 3;

// Returns the default name of the flag of a card of the local filter
// before a clash moves it (`ddviz.shared.flags.filter_flag_name`; Issue
// #680): `condition` is the card's condition as the page sends it
// (`FilterPane.cardCondition`), `temporal` the kind of the column of a
// range (null for a number). `city_in_Osaka_Tokyo` (the levels in the order
// given, at most 3), `city_in_12_levels`, `x_between_0_10`,
// `id_contains_abc`, each with `_or_null` when the missing rows pass too;
// `city_is_null`, `x_not_null`; `expr_filter` for an expression.
export function filterFlagName(condition, temporal = null) {
  if (condition.expr !== undefined) return "expr_filter";
  const { column, range, contains, levels, nulls = false } = condition;
  let shown;
  if (range !== undefined && range !== null) {
    shown = `${column}_${RANGE_OP}_${boundText(range[0], temporal)}_${boundText(range[1], temporal)}`;
  } else if (contains !== undefined && contains !== null) {
    shown = `${column}_contains_${contains}`;
  } else if (levels?.length) {
    shown = `${column}_in_${levels.length <= NAMED_LEVELS ? levels.join("_") : `${levels.length}_levels`}`;
  } else {
    return nulls ? `${column}_is_null` : `${column}_not_null`;
  }
  return nulls ? `${shown}_or_null` : shown;
}

// Returns a number as JSON: -0 as `-0.0`, which `JSON.stringify` would
// write as 0.
function numberJson(value) {
  return Object.is(value, -0) ? "-0.0" : JSON.stringify(value);
}

// Returns the body of `POST /api/flags` of the flag of `column` by `op` and
// `value` (a number, `[lo, hi]` or a text), with the values `labels` and
// the name `name` (null for the defaults).
export function flagBody({ column, op, value, labels = null, name = null }) {
  const shown = Array.isArray(value) ? `[${value.map(numberJson).join(",")}]` : typeof value === "number" ? numberJson(value) : JSON.stringify(value);
  return `${JSON.stringify({ column, op, labels, name }).slice(0, -1)},"value":${shown}}`;
}

// Returns the title of the mark of a flag column defined by `flag` (of
// `/api/columns`' `flags`): `Flag: <column> <held>`, `Expression: <expr>` for
// one by expression, `Selection (<n> steps)` for one of the selected rows,
// `Duplicates: <column>, <column>, …` for one of duplicates, or `Filter:
// <name>` for one of a card of the local filter, its default name
// (`filterFlagName`), `Filter: <expr>` on one line for an expression.
export function flagTitle(flag) {
  if (flag.kind === "filter") {
    const { expr } = flag.filter;
    return `Filter: ${expr !== undefined ? expr.trim().replace(/\s+/g, " ") : filterFlagName(flag.filter, flag.temporal)}`;
  }
  if (flag.kind === "expression") return `Expression: ${flag.expr}`;
  if (flag.kind === "selection") return `Selection (${counted(flag.labels.length, "step")})`;
  if (flag.kind === "duplicate") return `Duplicates: ${flag.columns.join(", ")}`;
  return `Flag: ${flag.column} ${flag.labels[0]}`;
}
