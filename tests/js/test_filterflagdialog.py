"""JS: filterflagdialog.js, the flags of a card of the local filter (Issue #680): the dialog's fields, the errors of the values, what is sent and its answers, why a card cannot make one, and the title of the flag's mark."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.js

# Opens the dialog for the condition of a card of ``g`` with the levels a and
# b ticked, on a stub of the server: `/api/flags/filter` answers
# `window.answer` (`[status, body]`) and records each body (`window.sent`).
OPEN = """async () => {
  const { FilterFlagDialog } = await import("/static/js/filterflagdialog.js");
  document.getElementById("filter-flag-under-test")?.remove();
  window.sent = [];
  window.answer = [200, { name: "g_in_a_b" }];
  window.fetch = async (url, init) => {
    window.sent.push([url, JSON.parse(init.body)]);
    const [status, answer] = window.answer;
    return new Response(JSON.stringify(answer), { status });
  };
  const dialog = document.createElement("dialog");
  dialog.id = "filter-flag-under-test";
  document.body.append(dialog);
  window.made = [];
  window.filterDialog = new FilterFlagDialog(dialog, { created: (name) => { window.made.push(name); } });
  window.filterDialog.open({ column: "g", levels: ["a", "b"] }, null);
}"""


@pytest.fixture
def dialog(js_page: Page) -> Iterator[Page]:
    """Open the dialog (`OPEN`) and remove it after the test."""
    js_page.evaluate(OPEN)
    yield js_page
    js_page.evaluate("() => document.getElementById('filter-flag-under-test')?.remove()")


def _state(page: Page) -> dict:
    return page.evaluate(
        """() => {
          const d = window.filterDialog;
          return {
            held: d.held.value, other: d.other.value, name: d.name.value, placeholder: d.name.placeholder,
            error: d.labelError.textContent, off: d.button.disabled, open: d.dialog.open,
          };
        }"""
    )


def test_the_dialog_opens_with_the_defaults_and_the_default_name_as_placeholder(dialog: Page) -> None:
    """``True`` and ``False``, no name, the card's default name as the placeholder; the fields in order, then Create and Cancel; a range on a datetime column writes its ends as dates."""
    assert _state(dialog) == {
        "held": "True", "other": "False", "name": "", "placeholder": "g_in_a_b", "error": "", "off": False, "open": True,
    }
    labels = dialog.locator("#filter-flag-under-test .flag-row").all_text_contents()
    assert labels == ["Matching rows", "Other rows", "Name"]
    assert [b.text_content() for b in dialog.locator("#filter-flag-under-test .join-buttons button").all()] == [
        "Create", "Cancel",
    ]
    dialog.evaluate("() => window.filterDialog.dialog.close()")
    dialog.evaluate(
        "() => window.filterDialog.open({ column: 'at', range: [1793404800000, 1793458800000], nulls: true }, 'datetime')"
    )
    assert _state(dialog)["placeholder"] == "at_between_2026-10-31_2026-10-31 15:00_or_null"


def test_values_blank_or_alike_turn_the_button_off(dialog: Page) -> None:
    """A blank value, or alike values (white space aside), is told under the fields with the button off, and Enter sends nothing."""
    held = dialog.get_by_role("textbox", name="Matching rows")
    other = dialog.get_by_role("textbox", name="Other rows")
    for typed, error in (
        (("  ", "x"), "Enter the value labels"),
        (("x", " "), "Enter the value labels"),
        ((" x", "x "), "Make the two value labels different"),
    ):
        held.fill(typed[0])
        other.fill(typed[1])
        assert (_state(dialog)["error"], _state(dialog)["off"]) == (error, True)
    held.press("Enter")
    assert dialog.evaluate("() => window.sent") == []
    held.fill("in")
    assert (_state(dialog)["error"], _state(dialog)["off"]) == ("", False)


def test_enter_sends_the_card_s_condition_and_closes_once_made(dialog: Page) -> None:
    """Enter sends the card's condition, the values as typed and a blank name as null; once made the dialog closes and `created` gets the name."""
    dialog.get_by_role("textbox", name="Name").fill("   ")
    dialog.get_by_role("textbox", name="Matching rows").press("Enter")
    expect(dialog.locator("#filter-flag-under-test")).not_to_have_attribute("open", "")
    assert dialog.evaluate("() => [window.sent, window.made]") == [
        [["/api/flags/filter", {"filter": {"column": "g", "levels": ["a", "b"]}, "labels": ["True", "False"], "name": None}]],
        ["g_in_a_b"],
    ]


def test_a_refusal_stays_open_and_escape_and_cancel_close_without_sending(dialog: Page) -> None:
    """A refusal shows the server's reason and the dialog stays open; the values and the name typed are sent as they are; Escape and Cancel close without sending."""
    dialog.evaluate("() => { window.answer = [400, { detail: 'Column name already exists: g' }]; }")
    dialog.get_by_role("textbox", name="Matching rows").fill(" in ")
    dialog.get_by_role("textbox", name="Name").fill(" g")
    dialog.get_by_role("button", name="Create").click()
    expect(dialog.locator("#filter-flag-under-test .flag-error")).to_have_text("Column name already exists: g")
    assert _state(dialog)["open"]
    assert dialog.evaluate("() => [window.sent, window.made]") == [
        [["/api/flags/filter", {"filter": {"column": "g", "levels": ["a", "b"]}, "labels": [" in ", "False"], "name": " g"}]],
        [],
    ]
    for close in ("Escape", "Cancel"):
        dialog.evaluate("() => { window.sent = []; window.filterDialog.dialog.close(); window.filterDialog.open({ expr: 'pl.col(\"x\") > 1' }); }")
        assert _state(dialog)["error"] == "" and _state(dialog)["placeholder"] == "expr_filter"
        if close == "Escape":
            dialog.get_by_role("textbox", name="Matching rows").press("Escape")
        else:
            dialog.get_by_role("button", name="Cancel").click()
        assert not _state(dialog)["open"]
        assert dialog.evaluate("() => window.sent") == []


@pytest.mark.parametrize(
    ("state", "reason"),
    [
        ({"expression": False, "columns": ["g"], "active": True, "converting": False}, ""),
        ({"expression": False, "columns": ["g"], "active": False, "converting": False}, "No condition"),
        ({"expression": False, "columns": ["f"], "active": True, "converting": False}, "Not for flag columns"),
        ({"expression": True, "columns": ["g", "f"], "active": True, "converting": False}, "Not for expressions reading flag columns"),
        ({"expression": False, "columns": ["g"], "active": True, "converting": True}, "Converting"),
        (
            {"expression": False, "columns": ["f"], "active": False, "converting": True},
            "Not for flag columns, No condition, Converting",
        ),
    ],
)
def test_why_a_card_cannot_make_a_flag(js_page: Page, state: dict, reason: str) -> None:
    """A card of a flag column, an expression reading one, a card without a condition and the overlay of a conversion are told, joined by ``, ``; nothing when it can."""
    found = js_page.evaluate(
        """async (state) => {
          const { filterFlagBlocked } = await import("/static/js/filterflagdialog.js");
          return filterFlagBlocked({ ...state, flags: { f: { kind: "condition" } } });
        }""",
        state,
    )
    assert found == reason


def test_the_title_of_the_mark_tells_the_condition(js_page: Page) -> None:
    """A condition on a column is told by the default name (a range on a datetime column with its dates), an expression on one line."""
    found = js_page.evaluate(
        """async () => {
          const { flagTitle } = await import("/static/js/flagtexts.js");
          const labels = ["True", "False"];
          return [
            flagTitle({ kind: "filter", filter: { column: "city", levels: ["Osaka", "Tokyo"] }, labels, temporal: null }),
            flagTitle({ kind: "filter", filter: { column: "at", range: [1793404800000, 1793458800000] }, labels, temporal: "datetime" }),
            flagTitle({ kind: "filter", filter: { expr: '  pl.col("x")\\n  > 1 ' }, labels, temporal: null }),
          ];
        }"""
    )
    assert found == [
        "Filter: city_in_Osaka_Tokyo",
        "Filter: at_between_2026-10-31_2026-10-31 15:00",
        'Filter: pl.col("x") > 1',
    ]
