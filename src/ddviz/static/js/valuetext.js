// A value of a column, or a statistic of its values, as the labels of the
// graph show it: the hover's (hover.js) and the bar charts' value labels
// (barchart.js).
import { MISSING_TEXT } from "./names.js";
import { formatTemporal } from "./temporal.js";

// Returns a value as text: a datetime, date or time column's (`kind`) as
// such (`temporal.js`), a number to 6 digits, a null (or NaN, which the
// server sends as null) as the missing level's text.
export function formatValue(value, kind = null) {
  if (value === null) return MISSING_TEXT;
  const temporal = formatTemporal(kind, value);
  if (temporal !== null) return temporal;
  if (typeof value === "number" && !Number.isInteger(value)) {
    return value.toPrecision(6);
  }
  return String(value);
}
