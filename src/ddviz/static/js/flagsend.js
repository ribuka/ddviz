// The flag columns (docs/spec/flags.md, "フラグ列"): how the dialogs that make one
// (flagdialog.js, flagexpressiondialog.js, selectionflagdialog.js,
// filterflagdialog.js, through flagdialogframe.js) send it to the server and
// take the answer.
import { errorText } from "./notice.js";
import { tabHeaders } from "./tabrequest.js";

// POSTs the JSON string `body` to `path`, for the graph tab shown (a flag
// of the selected rows is made from its selection). An answer for which `isCurrent()`
// is false is dropped; a refusal goes to the `error` element; once made,
// closes `dialog` and awaits `created` with the value `made` reads from the
// answer. An error while sending goes to `error` only while `isCurrent()`.
// Returns nothing.
export async function sendFlag({ dialog, path, body, error, isCurrent, made, created }) {
  try {
    const response = await fetch(path, { method: "POST", headers: tabHeaders({ "Content-Type": "application/json" }), body });
    if (!isCurrent()) return;
    if (!response.ok) {
      error.textContent = errorText(await response.text(), response.status);
      return;
    }
    const value = await made(response);
    dialog.close();
    await created(value);
  } catch (thrown) {
    if (isCurrent()) error.textContent = thrown.message;
  }
}
