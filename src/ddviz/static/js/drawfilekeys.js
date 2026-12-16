// Ctrl+S and Ctrl+Shift+S of the window's graph page (docs/spec/ui-state.md,
// "描画設定のファイル"): `File → Save drawing settings` and `Save drawing
// settings as…` of the title bar (titlebar.js). The page in a browser does
// not save its drawing settings, so app.js attaches them in the window only.
import { keyTaken } from "./undo.js";

// Listens to Ctrl+S (`save`) and Ctrl+Shift+S (`saveAs`), but for those
// `keyTaken` leaves to the browser and those of an IME composing. While the
// settings cannot be saved (`canSave` false), the keys do nothing, and
// WebView2's own `Save page` does not open either.
export function attachDrawFileKeys(canSave, save, saveAs) {
  document.addEventListener("keydown", (event) => {
    if (!event.ctrlKey || event.altKey || event.metaKey || event.isComposing) return;
    if (event.key.toLowerCase() !== "s" || keyTaken(event)) return;
    event.preventDefault();
    if (!canSave()) return;
    if (event.shiftKey) saveAs();
    else save();
  });
}
