/*
 * The requests of the transforms' dialogs to the UI server (the routes
 * `/api/transforms…`, docs/viewer-spec.md "加工"), and the text of a
 * refusal.
 */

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
