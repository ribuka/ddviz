"""JS: notice.js keeps at most three toasts and stops their time while the window is hidden."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# Shows `texts` as toasts in a new container (`window.box`).
SHOW = """async (texts) => {
  const { Toasts } = await import("/static/js/notice.js");
  window.box = document.createElement("div");
  document.body.append(window.box);
  const toasts = new Toasts(window.box);
  for (const text of texts) toasts.show(text);
}"""

# Returns the texts of the toasts in the container, and of those not leaving.
TEXTS = """() => [
  [...window.box.querySelectorAll(".toast")].map((t) => t.dataset.text),
  [...window.box.querySelectorAll(".toast:not(.toast-leaving)")].map((t) => t.dataset.text),
]"""

HIDE = """(hidden) => {
  Object.defineProperty(document, "hidden", { configurable: true, get: () => hidden });
  document.dispatchEvent(new Event("visibilitychange"));
}"""


def test_a_toast_waits_while_the_window_is_hidden(clock_page: Page) -> None:
    """The toast's 10 s stop while the window is hidden (`document.hidden`) and go on with the time left."""
    page = clock_page
    page.clock.install(time=0)
    page.clock.pause_at(1000)
    page.evaluate(SHOW, ["a"])
    page.clock.run_for(4000)
    page.evaluate(HIDE, True)
    page.clock.run_for(15000)
    assert page.evaluate(TEXTS)[1] == ["a"]
    page.evaluate(HIDE, False)
    page.clock.run_for(5900)
    assert page.evaluate(TEXTS)[1] == ["a"]
    page.clock.run_for(200)
    assert page.evaluate(TEXTS)[1] == []
    # It leaves the DOM after its exit.
    page.clock.run_for(150)
    assert page.evaluate(TEXTS)[0] == []


def test_leaving_toasts_are_not_counted(clock_page: Page) -> None:
    """A fourth toast closes the oldest, and the same text again replaces its toast; the leaving ones go after their exit."""
    page = clock_page
    page.clock.install(time=0)
    page.clock.pause_at(1000)
    page.evaluate(SHOW, ["a", "b", "c", "d", "b"])
    everything, shown = page.evaluate(TEXTS)
    assert shown == ["c", "d", "b"]
    assert everything == ["a", "b", "c", "d", "b"]
    page.clock.run_for(150)
    assert page.evaluate(TEXTS) == [["c", "d", "b"], ["c", "d", "b"]]


# Tells `results` as the desktop window does (`showSaveResult`), in a new
# container (`window.box`).
SAVED = """async (results) => {
  const { Toasts, showSaveResult } = await import("/static/js/notice.js");
  window.box = document.createElement("div");
  document.body.append(window.box);
  const toasts = new Toasts(window.box);
  for (const result of results) showSaveResult(toasts, result);
}"""

# The text, role and classes of each toast that is not leaving.
LOOKS = """() => [...window.box.querySelectorAll(".toast:not(.toast-leaving)")].map((t) => [
  t.querySelector(".toast-text").textContent, t.getAttribute("role"), t.className,
])"""

POINTER = """(type) => window.box.querySelector(".toast").dispatchEvent(new MouseEvent(type))"""


def test_a_save_tells_its_name_or_its_error(js_page: Page) -> None:
    """A save shows its name as a plain status; a failed one shows why as an error alert."""
    js_page.evaluate(SAVED, [{"saved": "a (1).csv"}, {"error": "Not enough free disk space."}])
    assert js_page.evaluate(LOOKS) == [
        ["Saved to Downloads (a (1).csv)", "status", "toast toast-success"],
        ["Could not save: Not enough free disk space.", "alert", "toast notice-error"],
    ]


def test_a_success_leaves_after_7_s_and_an_error_after_10_s(clock_page: Page) -> None:
    """The success's toast starts leaving at 7,000 ms, the error's at 10,000 ms."""
    page = clock_page
    page.clock.install(time=0)
    page.clock.pause_at(1000)
    page.evaluate(SAVED, [{"saved": "a.csv"}])
    page.clock.run_for(6999)
    assert len(page.evaluate(LOOKS)) == 1
    page.clock.run_for(1)
    assert page.evaluate(LOOKS) == []

    page.evaluate(SAVED, [{"error": "x"}])
    page.clock.run_for(9999)
    assert len(page.evaluate(LOOKS)) == 1
    page.clock.run_for(1)
    assert page.evaluate(LOOKS) == []


def test_a_success_waits_while_hovered_or_hidden(clock_page: Page) -> None:
    """The success's 7 s stop while the pointer is on it or the window is hidden, and go on with the time left once both end."""
    page = clock_page
    page.clock.install(time=0)
    page.clock.pause_at(1000)
    page.evaluate(SAVED, [{"saved": "a.csv"}])
    page.clock.run_for(2000)
    page.evaluate(POINTER, "mouseenter")
    page.clock.run_for(20000)
    page.evaluate(HIDE, True)
    page.evaluate(POINTER, "mouseleave")
    page.clock.run_for(20000)  # still hidden
    assert len(page.evaluate(LOOKS)) == 1
    page.evaluate(HIDE, False)
    page.clock.run_for(4999)
    assert len(page.evaluate(LOOKS)) == 1
    page.clock.run_for(1)
    assert page.evaluate(LOOKS) == []


def test_a_success_closes_by_its_button(js_page: Page) -> None:
    """The close button takes the success's toast away at once."""
    js_page.evaluate(SAVED, [{"saved": "a.csv"}])
    js_page.evaluate("() => window.box.querySelector('.toast-success .toast-close').click()")
    assert js_page.evaluate(LOOKS) == []


@pytest.mark.parametrize(
    ("args", "expected"),
    [
        (['{"detail":"bad"}', 400], "bad"),
        (["oops", 500], "oops"),
        (["", 502], "HTTP 502"),
        ([""], ""),
    ],
)
def test_error_text(js_page: Page, args: list, expected: str) -> None:
    """`errorText` takes the JSON's `detail`, else the text; an empty text is `HTTP <status>` when a status is given."""
    text = js_page.evaluate(
        """async (args) => {
          const { errorText } = await import("/static/js/notice.js");
          return errorText(...args);
        }""",
        args,
    )
    assert text == expected


def test_the_toasts_go_over_a_modal_dialog_while_it_is_open(js_page: Page) -> None:
    """While a modal dialog is open the stack sits in it, its toasts on top and pressable; once the dialog closes it is back in its place (Issue #379)."""
    found = js_page.evaluate(
        """async () => {
          const { Toasts } = await import("/static/js/notice.js");
          const before = document.createElement("p");
          const box = document.createElement("div");
          box.style.cssText = "position: fixed; top: 10px; right: 10px;";
          const after = document.createElement("p");
          const dialog = document.createElement("dialog");
          document.body.append(before, box, after, dialog);
          const toasts = new Toasts(box);
          dialog.showModal();
          toasts.over(dialog);
          toasts.over(dialog);
          toasts.show("gone");
          const toast = box.querySelector(".toast");
          const rect = toast.getBoundingClientRect();
          const hit = document.elementFromPoint(rect.left + 2, rect.top + 2);
          const inside = box.parentNode === dialog;
          const closed = new Promise((resolve) => dialog.addEventListener("close", resolve, { once: true }));
          dialog.close();
          await closed;
          const back = before.nextSibling === box && box.nextSibling === after;
          [before, box, after, dialog].forEach((e) => e.remove());
          return { inside, hit: toast.contains(hit), back };
        }"""
    )
    assert found == {"inside": True, "hit": True, "back": True}


# Replaces the page's clipboard: `writeText` keeps each text in
# `window.copied`, or rejects with `failure` when it is given; null takes the
# clipboard away.
CLIPBOARD = """(failure) => {
  window.copied = [];
  const clipboard = {
    writeText: async (text) => {
      if (failure) throw new Error(failure);
      window.copied.push(text);
    },
  };
  Object.defineProperty(navigator, "clipboard", { configurable: true, value: failure === null ? undefined : clipboard });
}"""

# Clicks the copy button of the first toast and lets the copy end.
COPY = """async () => {
  window.box.querySelector(".toast .toast-copy").click();
  for (let i = 0; i < 20; i++) await null;
}"""

# The copy button of the first toast: its mark, title, aria-label and classes.
BUTTON = """() => {
  const button = window.box.querySelector(".toast .toast-copy");
  return [
    button.querySelector(".toast-copy-mark").textContent,
    button.title,
    button.getAttribute("aria-label"),
    button.className,
  ];
}"""

COPY_LOOK = ["", "Copy", "Copy", "toast-copy"]
COPIED_LOOK = ["✓", "Copy", "Copy", "toast-copy copied"]


def test_an_error_toast_has_a_copy_button_left_of_its_close(js_page: Page) -> None:
    """An error's toast holds its text, the copy button and the close button in that order; a success's toast has no copy button (Issue #725)."""
    js_page.evaluate(SHOW, ["Error: x"])
    children = js_page.evaluate(
        "() => [...window.box.querySelector('.toast').children].map((e) => e.className)"
    )
    assert children == ["toast-text", "toast-copy", "toast-close"]
    assert js_page.evaluate(BUTTON) == COPY_LOOK
    js_page.evaluate(SAVED, [{"saved": "a.csv"}])
    assert js_page.evaluate("() => window.box.querySelectorAll('.toast-copy').length") == 0


def test_a_held_save_toast_has_no_copy_button(js_page: Page) -> None:
    """A save's toast, held and then settled as an error, has no copy button (Issue #725)."""
    found = js_page.evaluate(
        """async () => {
          const { Toasts } = await import("/static/js/notice.js");
          const box = document.createElement("div");
          document.body.append(box);
          const toasts = new Toasts(box);
          const content = document.createElement("span");
          content.textContent = "Saving";
          toasts.settle(toasts.hold(content, () => {}), "error");
          const copies = box.querySelectorAll(".toast-copy").length;
          box.remove();
          return copies;
        }"""
    )
    assert found == 0


def test_the_copy_button_copies_the_text_and_shows_a_check_for_2_s(clock_page: Page) -> None:
    """A click writes the toast's whole text to the clipboard and shows a green ✓ for 2,000 ms; a click again starts the 2 s again (Issue #725)."""
    page = clock_page
    page.clock.install(time=0)
    page.clock.pause_at(1000)
    page.evaluate(CLIPBOARD, "")
    page.evaluate(SHOW, ["Error: 集約に失敗した\nline 2"])
    page.evaluate(COPY)
    assert page.evaluate("() => window.copied") == ["Error: 集約に失敗した\nline 2"]
    assert page.evaluate(BUTTON) == COPIED_LOOK
    page.clock.run_for(1500)
    page.evaluate(COPY)
    page.clock.run_for(1999)
    assert page.evaluate(BUTTON) == COPIED_LOOK
    page.clock.run_for(1)
    assert page.evaluate(BUTTON) == COPY_LOOK
    assert page.evaluate("() => window.copied").count("Error: 集約に失敗した\nline 2") == 2


@pytest.mark.parametrize(
    ("failure", "reason"),
    [
        ("Write permission denied.", "Write permission denied."),
        (None, "This environment cannot write text to the clipboard"),
    ],
)
def test_a_failed_copy_shows_a_cross_and_its_reason_for_2_s(
    clock_page: Page, failure: str | None, reason: str
) -> None:
    """A copy that fails shows a red ✗ and `Could not copy: <reason>` as the title for 2,000 ms, and opens no toast (Issue #725)."""
    page = clock_page
    page.clock.install(time=0)
    page.clock.pause_at(1000)
    page.evaluate(CLIPBOARD, failure)
    page.evaluate(SHOW, ["Error: x"])
    page.evaluate(COPY)
    label = f"Could not copy: {reason}"
    assert page.evaluate(BUTTON) == ["✗", label, label, "toast-copy copy-failed"]
    assert page.evaluate(TEXTS)[1] == ["Error: x"]
    page.clock.run_for(1999)
    assert page.evaluate(BUTTON)[0] == "✗"
    page.clock.run_for(1)
    assert page.evaluate(BUTTON) == COPY_LOOK
