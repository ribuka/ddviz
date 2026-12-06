// The settings a zone of the builder keeps for the column it holds, which
// go with the column into the zone's history as it leaves (`zonehistory.js`)
// and come back with it when it is picked from there (docs/spec.md,
// "欄の履歴"): Color's intervals of a numeric column (`PlotOptions.colorBins`)
// and the colors picked for its levels (`colorscale.js`), Symbol's shapes
// picked for its levels, and Wrap's number of panels to a row with the
// number of the result (`wrapCols`, `wrapAuto`). The other zones keep none:
// the settings of the axis columns and the sizes of the symbol levels are
// kept by column already. A column placed any other way starts from the
// defaults.
import { pickedColors, waitPicked } from "./colorscale.js";

// The roles whose zone keeps settings for its column.
export const KEEPING_ROLES = ["color", "symbol", "wrap"];

// Returns the settings the zone of `role` keeps for its column `name` as it
// leaves, from `options` (`PlotOptions`), or null for a role that keeps none.
export function columnSettings(options, role, name) {
  if (role === "color") return { colorBins: structuredClone(options.colorBins), colors: pickedColors(name) };
  if (role === "symbol") return { shapes: options.shapesOf(name) };
  if (role === "wrap") return { wrapCols: options.wrapCols, wrapAuto: options.wrapAuto };
  return null;
}

// Sets the settings of the zone of `role` (of `KEEPING_ROLES`) for its new
// column `name` in `options`: `settings` (`columnSettings`) for a column
// put back from the zone's history, else (null) the defaults. The colors
// and the shapes picked wait for a result of the column, as those of the
// column before stay until then.
export function setColumnSettings(options, role, name, settings) {
  if (role === "color") {
    options.colorBins = structuredClone(settings?.colorBins ?? null);
    waitPicked(name, settings?.colors ?? null);
  } else if (role === "symbol") {
    options.waitShapes(name, settings?.shapes ?? null);
  } else {
    options.wrapCols = settings?.wrapCols ?? null;
    options.wrapAuto = settings?.wrapAuto ?? null;
  }
}

// Drops the colors and the shapes picked that wait for a column's result
// (`setColumnSettings`): the zones went back to the committed graph.
export function dropWaiting(options) {
  waitPicked(null, null);
  options.waitShapes(null, null);
}
