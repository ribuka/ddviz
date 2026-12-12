"""JS: selectionflagdialog.js, the flags of the selected rows (Issue #464): the dialog's fields, painting over under a name, the errors of the values, what is sent and its keys, and why it cannot open."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.js

# Opens the dialog on a stub of the server: `/api/flags/selection` answers
# `window.answer` (`[status, body]`) and records each body (`window.sent`);
# the column list knows a flag of the selected rows ``sel`` and a flag of a
# condition ``cond``.
OPEN = """async () => {
  const { SelectionFlagDialog } = await import("/static/js/selectionflagdialog.js");
  document.getElementById("selection-flag-under-test")?.remove();
  window.sent = [];
  window.answer = [200, { name: "selection", merged: false }];
  window.fetch = async (url, init) => {
    window.sent.push([url, JSON.parse(init.body)]);
    const [status, answer] = window.answer;
    return new Response(JSON.stringify(answer), { status });
  };
  const dialog = document.createElement("dialog");
  dialog.id = "selection-flag-under-test";
  document.body.append(dialog);
  window.made = [];
  window.answered = 0;
  const flags = {
    sel: { kind: "selection", base: "rest", labels: ["a", "b"] },
    cond: { kind: "condition", column: "t", op: "ge", value: 1, labels: [">= 1", "< 1"] },
  };
  window.selectionDialog = new SelectionFlagDialog(dialog, {
    flags: () => flags,
    created: (made) => { window.made.push(made); },
    answered: () => { window.answered++; },
  });
  window.selectionDialog.open();
}"""


@pytest.fixture
def dialog(js_page: Page) -> Iterator[Page]:
    """Open the dialog (`OPEN`) and remove it after the test."""
    js_page.evaluate(OPEN)
    yield js_page
    js_page.evaluate("() => document.getElementById('selection-flag-under-test')?.remove()")


def _state(page: Page) -> dict:
    return page.evaluate(
        """() => {
          const d = window.selectionDialog;
          return {
            label: d.label.value, base: d.base.value, baseOff: d.base.disabled, name: d.name.value,
            placeholder: d.name.placeholder, notice: d.notice.textContent, error: d.labelError.textContent,
            button: d.button.textContent, off: d.button.disabled, open: d.dialog.open,
          };
        }"""
    )


def test_the_dialog_opens_with_the_defaults_and_paints_over_a_flag_of_its_name(dialog: Page) -> None:
    """The defaults and no name; the name of a flag of the selected rows (white space included) says so, turns Create into Merge and shows its base, not editable; another name gives back the value typed."""
    assert _state(dialog) == {
        "label": "selected", "base": "unselected", "baseOff": False, "name": "", "placeholder": "selection",
        "notice": "", "error": "", "button": "Create", "off": False, "open": True,
    }
    assert [b.text_content() for b in dialog.locator("#selection-flag-under-test .join-buttons button").all()] == [
        "Create", "Cancel",
    ]
    base = dialog.get_by_role("textbox", name="Other rows")
    base.fill("others")
    name = dialog.get_by_role("textbox", name="Name")
    name.fill("sel")
    state = _state(dialog)
    assert (state["notice"], state["button"], state["base"], state["baseOff"]) == ("Paints over sel", "Merge", "rest", True)
    for other in ("sel ", "cond", "se"):
        name.fill(other)
        state = _state(dialog)
        assert (state["notice"], state["button"], state["base"], state["baseOff"]) == ("", "Create", "others", False)


def test_values_blank_or_alike_turn_the_button_off(dialog: Page) -> None:
    """A blank value, or alike values when making one, is told under the fields with the button off; painting over, the value alike to the base is fine."""
    label = dialog.get_by_role("textbox", name="Selected rows")
    base = dialog.get_by_role("textbox", name="Other rows")
    name = dialog.get_by_role("textbox", name="Name")
    for typed, error in ((("  ", "x"), "Enter the value labels"), (("x", " "), "Enter the value labels"), ((" x", "x "), "Make the two value labels different")):
        label.fill(typed[0])
        base.fill(typed[1])
        assert (_state(dialog)["error"], _state(dialog)["off"]) == (error, True)
    label.fill("rest")
    name.fill("sel")
    assert (_state(dialog)["error"], _state(dialog)["off"]) == ("", False)
    label.fill(" ")
    assert (_state(dialog)["error"], _state(dialog)["off"]) == ("Enter the value labels", True)
    label.press("Enter")
    assert dialog.evaluate("() => window.sent") == []


def test_the_body_sent_and_its_answers(dialog: Page) -> None:
    """Making one sends the values and the name (null when blank); painting over sends no base; a refusal stays open with the server's reason; Enter sends; Escape and Cancel close without sending."""
    label = dialog.get_by_role("textbox", name="Selected rows")
    label.press("Enter")
    expect(dialog.locator("#selection-flag-under-test")).not_to_have_attribute("open", "")
    assert dialog.evaluate("() => [window.sent, window.made, window.answered]") == [
        [["/api/flags/selection", {"label": "selected", "base": "unselected", "name": None}]],
        [{"name": "selection", "merged": False}],
        1,
    ]
    dialog.evaluate(
        "() => { window.sent = []; window.answer = [400, { detail: 'The same flag already exists: selection' }]; window.selectionDialog.open(); }"
    )
    dialog.get_by_role("textbox", name="Name").fill("sel")
    label.fill(" B ")
    dialog.get_by_role("button", name="Merge").click()
    expect(dialog.locator("#selection-flag-under-test .flag-error")).to_have_text("The same flag already exists: selection")
    assert _state(dialog)["open"]
    assert dialog.evaluate("() => window.sent") == [["/api/flags/selection", {"label": " B ", "base": None, "name": "sel"}]]
    dialog.evaluate("() => { window.answer = [200, { name: 'sel', merged: true }]; }")
    dialog.get_by_role("button", name="Merge").click()
    expect(dialog.locator("#selection-flag-under-test")).not_to_have_attribute("open", "")
    assert dialog.evaluate("() => window.made.at(-1)") == {"name": "sel", "merged": True}
    for close in ("Escape", "Cancel"):
        dialog.evaluate("() => { window.sent = []; window.selectionDialog.open(); }")
        if close == "Escape":
            label.press("Escape")
        else:
            dialog.get_by_role("button", name="Cancel").click()
        assert not _state(dialog)["open"]
        assert dialog.evaluate("() => window.sent") == []


@pytest.mark.parametrize(
    ("state", "reason"),
    [
        ({"selected": False, "gathering": False, "rows": 0}, "No selection"),
        ({"selected": True, "gathering": True, "rows": 0}, "Aggregating selected rows"),
        ({"selected": True, "gathering": False, "rows": 0}, "No selected rows"),
        ({"selected": True, "gathering": False, "rows": 3}, ""),
        ({"selected": True, "gathering": False, "rows": 3, "plotting": True}, "Plotting"),
        ({"selected": False, "gathering": False, "rows": 0, "plotting": True, "converting": True}, "No selection, Plotting, Converting"),
    ],
    ids=["no-selection", "gathering", "no-rows", "ready", "plotting", "several"],
)
def test_why_a_flag_of_the_selected_rows_cannot_be_made(js_page: Page, state: dict, reason: str) -> None:
    """No selection, its layer asked for, no row, a plot and a conversion each tell their reason, joined by , ."""
    found = js_page.evaluate(
        """async (state) => {
          const m = await import("/static/js/selectionflagdialog.js");
          return m.selectionFlagBlocked({ plotting: false, converting: false, ...state });
        }""",
        state,
    )
    assert found == reason
