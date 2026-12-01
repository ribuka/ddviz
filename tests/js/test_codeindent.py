"""JS: codeindent.js, Tab and Shift+Tab in a field of code (Issue #418): the edit of the text, and the keys in a textarea, taken back with Ctrl+Z."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.js


@pytest.mark.parametrize(
    ("text", "start", "end", "outdent", "after", "selection"),
    [
        # Tab within a line: one step in place of the caret or the selection.
        ("ab", 1, 1, False, "a    b", (5, 5)),
        ("abcd", 1, 3, False, "a    d", (5, 5)),
        # Shift+Tab within a line: the line's leading spaces, at most one step.
        ("      ab", 7, 7, True, "  ab", (3, 3)),
        ("  ab", 3, 3, True, "ab", (1, 1)),
        ("  ab", 1, 1, True, "ab", (0, 0)),
        # Over lines: each line, all of it selected after.
        ("a\nb\nc", 0, 3, False, "    a\n    b\nc", (0, 11)),
        ("    a\n  b\nc", 2, 8, True, "a\nb\nc", (0, 3)),
        # A selection ending at the start of a line leaves that line out.
        ("a\nb\nc", 0, 4, False, "    a\n    b\nc", (0, 11)),
        ("a\nb", 0, 2, False, "    a\nb", (0, 5)),
        ("    a\nb", 0, 6, True, "a\nb", (0, 1)),
    ],
)
def test_the_edit_of_tab_and_shift_tab(
    js_page: Page, text: str, start: int, end: int, outdent: bool, after: str, selection: tuple[int, int]
) -> None:
    """Tab puts one step (4 spaces) in place of a selection within a line, or before each line of one over lines; Shift+Tab takes at most one step from the start of each line."""
    found = js_page.evaluate(
        """async ([text, start, end, outdent]) => {
          const { indentEdit } = await import("/static/js/codeindent.js");
          const edit = indentEdit(text, start, end, outdent);
          return { after: text.slice(0, edit.from) + edit.insert + text.slice(edit.to), selection: edit.selection };
        }""",
        [text, start, end, outdent],
    )
    assert found == {"after": after, "selection": list(selection)}


def test_shift_tab_with_nothing_to_take_changes_nothing(js_page: Page) -> None:
    """Shift+Tab on lines without leading spaces makes no edit."""
    found = js_page.evaluate(
        """async () => {
          const { indentEdit } = await import("/static/js/codeindent.js");
          return [indentEdit("ab", 1, 1, true), indentEdit("a\\nb", 0, 3, true)];
        }"""
    )
    assert found == [None, None]


@pytest.fixture
def field(js_page: Page) -> Iterator[Page]:
    """Put a textarea with Tab attached, focused; the inputs it sends are counted in `window.inputs`."""
    js_page.evaluate(
        """async () => {
          const { attachIndent } = await import("/static/js/codeindent.js");
          const field = document.createElement("textarea");
          field.id = "code-under-test";
          document.body.append(field);
          window.inputs = 0;
          field.addEventListener("input", () => window.inputs++);
          attachIndent(field);
          field.focus();
        }"""
    )
    yield js_page
    js_page.evaluate("document.getElementById('code-under-test').remove()")


def _state(page: Page) -> list:
    """Return the field's text and selection."""
    return page.evaluate("(() => { const f = document.getElementById('code-under-test'); return [f.value, f.selectionStart, f.selectionEnd]; })()")


def test_tab_keys_edit_in_place_and_ctrl_z_takes_each_back(field: Page) -> None:
    """Tab and Shift+Tab edit the text instead of moving the focus, each sending an input; Ctrl+Z takes each back in one step."""
    box = field.locator("#code-under-test")
    box.fill("a\nb")
    box.evaluate("(f) => f.setSelectionRange(1, 1)")
    field.keyboard.press("Tab")
    assert _state(field) == ["a    \nb", 5, 5]
    expect(box).to_be_focused()
    box.evaluate("(f) => f.setSelectionRange(0, f.value.length)")
    field.keyboard.press("Tab")
    assert _state(field) == ["    a    \n    b", 0, 15]
    field.keyboard.press("Shift+Tab")
    assert _state(field) == ["a    \nb", 0, 7]
    expect(box).to_be_focused()
    assert field.evaluate("window.inputs") >= 4
    field.keyboard.press("Control+z")
    assert _state(field)[0] == "    a    \n    b"
    field.keyboard.press("Control+z")
    assert _state(field)[0] == "a    \nb"
    field.keyboard.press("Control+z")
    assert _state(field)[0] == "a\nb"
