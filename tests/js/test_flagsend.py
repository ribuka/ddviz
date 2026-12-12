"""JS: flagsend.js, how the flag dialogs send a flag and take the answer (Issue #489): made, refused, a stale answer, and an error while sending."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# Sends `{"a": 1}` to `/api/flags/x` with `sendFlag` on a stub of `fetch`:
# `answer` is `[status, text]`, or the message `fetch` throws when `thrown`;
# `current` is what `isCurrent` gives back. Returns what was sent, the text of
# the error element, whether the dialog is still open, and the values
# `created` was called with.
SEND = """async ({ answer, thrown, current }) => {
  const { sendFlag } = await import("/static/js/flagsend.js");
  const sent = [];
  window.fetch = async (url, init) => {
    sent.push({ url, method: init.method, headers: init.headers, body: init.body });
    if (thrown) throw new Error(thrown);
    return new Response(answer[1], { status: answer[0] });
  };
  const dialog = document.createElement("dialog");
  document.body.append(dialog);
  dialog.showModal();
  const error = document.createElement("p");
  error.textContent = "before";
  const created = [];
  await sendFlag({
    dialog,
    path: "/api/flags/x",
    body: JSON.stringify({ a: 1 }),
    error,
    isCurrent: () => current,
    made: async (response) => (await response.json()).name,
    created: async (value) => { created.push([value, dialog.open]); },
  });
  const open = dialog.open;
  dialog.remove();
  return { sent, error: error.textContent, open, created };
}"""


def _send(page: Page, *, answer: list | None = None, thrown: str | None = None, current: bool = True) -> dict:
    return page.evaluate(SEND, {"answer": answer, "thrown": thrown, "current": current})


def test_a_made_flag_closes_the_dialog_and_calls_created_with_the_value_made_reads(js_page: Page) -> None:
    """POSTs the body as JSON to the path; once made, closes the dialog, then calls `created` with what `made` reads, and leaves the error as it was."""
    result = _send(js_page, answer=[200, '{"name": "f"}'])
    assert result == {
        "sent": [{"url": "/api/flags/x", "method": "POST", "headers": {"Content-Type": "application/json"}, "body": '{"a":1}'}],
        "error": "before",
        "open": False,
        "created": [["f", False]],
    }


@pytest.mark.parametrize(
    ("answer", "text"),
    [([400, '{"detail": "The same flag already exists: f"}'], "The same flag already exists: f"), ([500, ""], "HTTP 500")],
)
def test_a_refusal_goes_to_the_error_and_keeps_the_dialog_open(js_page: Page, answer: list, text: str) -> None:
    """A refusal shows the text of `errorText` (the detail, or the status when empty); the dialog stays open and `created` is not called."""
    result = _send(js_page, answer=answer)
    assert (result["error"], result["open"], result["created"]) == (text, True, [])


@pytest.mark.parametrize("answer", [[200, '{"name": "f"}'], [400, '{"detail": "no"}']])
def test_a_stale_answer_is_dropped(js_page: Page, answer: list) -> None:
    """When `isCurrent` is false, neither a made flag nor a refusal changes the error, closes the dialog, or calls `created`."""
    result = _send(js_page, answer=answer, current=False)
    assert (result["error"], result["open"], result["created"]) == ("before", True, [])


@pytest.mark.parametrize(("current", "text"), [(True, "offline"), (False, "before")])
def test_an_error_while_sending_goes_to_the_error_only_while_current(js_page: Page, current: bool, text: str) -> None:
    """An error thrown while sending shows its message only while `isCurrent` is true; the dialog stays open and `created` is not called."""
    result = _send(js_page, thrown="offline", current=current)
    assert (result["error"], result["open"], result["created"]) == (text, True, [])
