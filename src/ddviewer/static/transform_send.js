/*
 * The requests of the transforms' dialogs to the UI server (the routes
 * `/api/transforms…`, docs/viewer-spec.md "加工"): any request, the making
 * of a transform and its cancel, and the text of a refusal.
 */

const CANCEL_URL = "/api/transforms/cancel";

// Sends `body` (JSON; none when undefined) to `url` with `method` and
// returns `{status, data}`: the HTTP status and the answer's JSON (null for
// an answer without a body). Throws what fetch throws (the server is gone).
export async function send(method, url, body) {
  const options = { method };
  if (body !== undefined) {
    options.headers = { "Content-Type": "application/json" };
    options.body = JSON.stringify(body);
  }
  const response = await fetch(url, options);
  const text = await response.text();
  return { status: response.status, data: text ? JSON.parse(text) : null };
}

// Returns the text of a refusal `{status, data}` from `send`: the server's
// `detail`, or the status when it gave none.
export function refusalText({ status, data }) {
  const detail = data?.detail;
  return typeof detail === "string" ? detail : `The server answered ${status}.`;
}

// Returns the text of a request that got no answer (`error` from fetch).
export function failureText(error) {
  return `Could not reach the server: ${String(error?.message ?? error)}`;
}

// Sends the making of a transform (`body` to `url`) and returns `{made}`,
// the server's `{id, columns}`, when it was made; else `{message,
// cancelled, data}`: the text to tell (`Cancelled.` after a cancel), whether
// a cancel stopped it, and the refusal's JSON (null when none came).
export async function makeTransform(url, body) {
  let answer;
  try {
    answer = await send("POST", url, body);
  } catch (error) {
    return { message: failureText(error), cancelled: false, data: null };
  }
  if (answer.status === 200) {
    return { made: answer.data };
  }
  const cancelled = answer.status === 409 && answer.data?.detail === "cancelled";
  return { message: cancelled ? "Cancelled." : refusalText(answer), cancelled, data: answer.data };
}

// Asks the server to cancel the transform being made; the making's own
// answer tells what happened. Returns nothing.
export async function abortTransform() {
  try {
    await send("POST", CANCEL_URL);
  } catch {
    // The making's answer tells it.
  }
}
