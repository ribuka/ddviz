"""JS: flagexpressiondialog.js, the flags by expression (Issue #404; the check mark, Tab and the brackets, Issue #418; the list of what may be written, Issue #414): what is wrong and where, the dialog's check as typed, Create and its keys, and the flags of a file of the drawing settings made again."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.js

HEAT = 'pl.when(pl.col("a") > 1)\n  .then(pl.lit("hot"))\n  .otherwise(pl.lit("cold"))'


def test_the_problem_and_its_place(js_page: Page) -> None:
    """A problem is told at its line and column counted from 1; a place is an offset in the text, kept within it."""
    found = js_page.evaluate(
        """async () => {
          const m = await import("/static/js/flagexpressiondialog.js");
          const text = "ab\\ncde\\nf";
          return {
            texts: [
              m.problemText({ message: "x", start: { line: 2, column: 1 } }),
              m.problemText({ message: "y", start: null }),
            ],
            offsets: [
              m.textOffset(text, { line: 1, column: 0 }),
              m.textOffset(text, { line: 2, column: 1 }),
              m.textOffset(text, { line: 3, column: 1 }),
              m.textOffset(text, { line: 9, column: 9 }),
              m.textOffset(text, { line: 2, column: 99 }),
            ],
          };
        }"""
    )
    assert found["texts"] == ["Line 2, column 2: x", "y"]
    assert found["offsets"] == [0, 4, 8, 8, 6]


# Opens the dialog on stubs of the server: `/api/flags/check` answers
# `window.checkAnswer` and records each expression (`window.checked`) and
# name (`window.checkedNames`); `/api/flags/expression`
# answers `window.createAnswer` (`[status, body]`) and records each body;
# `/api/flags/allowed` answers `window.allowedAnswer` (`[status, body]`),
# counted in `window.allowedAsked`.
OPEN = """async () => {
  const { FlagExpressionDialog } = await import("/static/js/flagexpressiondialog.js");
  document.getElementById("expr-under-test")?.remove();
  window.checked = [];
  window.checkedNames = [];
  window.sent = [];
  window.checkAnswer = { ok: true, name: "heat" };
  window.createAnswer = [200, { name: "heat" }];
  window.allowedAsked = 0;
  window.allowedAnswer ??= [200, {
    groups: [{ title: "Methods", items: [{ name: ".ge", text: "Greater than or equal to (same as >=)" }] }],
    refused: [{ names: "and, or, not", reason: "Python's booleans, not values of the expression", instead: "&, |, ~" }],
  }];
  window.fetch = async (url, init) => {
    if (url === "/api/flags/allowed") {
      window.allowedAsked++;
      const [status, answer] = window.allowedAnswer;
      return new Response(JSON.stringify(answer), { status });
    }
    const body = JSON.parse(init.body);
    if (url === "/api/flags/check") {
      window.checked.push(body.expr);
      window.checkedNames.push(body.name);
      return new Response(JSON.stringify(window.checkAnswer));
    }
    window.sent.push(body);
    const [status, answer] = window.createAnswer;
    return new Response(JSON.stringify(answer), { status });
  };
  const dialog = document.createElement("dialog");
  dialog.id = "expr-under-test";
  document.body.append(dialog);
  window.made = [];
  window.exprDialog = new FlagExpressionDialog(dialog, { created: (name) => { window.made.push(name); } });
  window.exprDialog.open();
}"""


@pytest.fixture
def dialog(js_page: Page) -> Iterator[Page]:
    """Open the dialog on the stubs of the server; remove it after (a modal dialog left open makes the page inert)."""
    js_page.evaluate(OPEN)
    yield js_page
    js_page.evaluate("document.getElementById('expr-under-test')?.remove()")


def test_an_expression_checked_ok_is_made_with_ctrl_enter(dialog: Page) -> None:
    """The name is focused first; Create is off while the expression is blank or unchecked; Enter breaks the line; once checked, Ctrl+Enter makes the flag of the name and closes."""
    root = dialog.locator("#expr-under-test")
    field = root.locator(".flag-expression-text")
    name = root.locator(".flag-expression-name")
    expect(name).to_be_focused()
    name.press_sequentially("heat")
    expect(root.locator(".flag-create")).to_be_disabled()
    assert dialog.evaluate("window.checked") == []
    field.fill('pl.when(pl.col("a") > 1)')
    field.press("End")
    field.press("Enter")
    field.press_sequentially('  .then(pl.lit("hot"))\n  .otherwise(pl.lit("cold"))')
    expect(root.locator(".flag-create")).to_be_enabled()
    assert dialog.evaluate("window.checked.at(-1)") == HEAT
    field.press("Control+Enter")
    expect(root).not_to_be_visible()
    assert dialog.evaluate("window.checkedNames.at(-1)") == "heat"
    assert dialog.evaluate("window.sent") == [{"expr": HEAT, "name": "heat"}]
    assert dialog.evaluate("window.made") == ["heat"]


def test_a_name_changed_is_checked_and_its_enter_makes_the_flag(dialog: Page) -> None:
    """A name typed after the expression is checked again once typing paused; Enter in the name's field makes the flag."""
    root = dialog.locator("#expr-under-test")
    name = root.locator(".flag-expression-name")
    root.locator(".flag-expression-text").fill('(pl.col("a") > 1)')
    expect(root.locator(".flag-create")).to_be_enabled()
    dialog.evaluate("window.checkAnswer = { ok: false, message: 'Column name already exists: a', start: null, end: null }")
    name.fill("a")
    expect(root.locator(".flag-expression-problem")).to_have_text("Column name already exists: a")
    expect(root.locator(".flag-create")).to_be_disabled()
    dialog.evaluate("window.checkAnswer = { ok: true, name: 'f' }")
    name.fill("f")
    expect(root.locator(".flag-create")).to_be_enabled()
    assert dialog.evaluate("window.checkedNames.slice(-2)") == ["a", "f"]
    name.press("Enter")
    expect(root).not_to_be_visible()
    assert dialog.evaluate("window.sent") == [{"expr": '(pl.col("a") > 1)', "name": "f"}]


def test_a_problem_is_told_and_selected_when_clicked(dialog: Page) -> None:
    """What is wrong is told at its line and column, the caret kept; a click on it selects its place in the field; Create stays off."""
    dialog.evaluate(
        "window.checkAnswer = { ok: false, message: 'Not an allowed method: mean', "
        "start: { line: 2, column: 3 }, end: { line: 2, column: 7 } }"
    )
    root = dialog.locator("#expr-under-test")
    field = root.locator(".flag-expression-text")
    field.fill('pl.col("a")\n  .mean()')
    expect(root.locator(".flag-expression-problem")).to_have_text("Line 2, column 4: Not an allowed method: mean")
    expect(root.locator(".flag-create")).to_be_disabled()
    assert field.evaluate("(f) => [f.selectionStart, f.selectionEnd, f.value.length]") == [21, 21, 21]
    root.locator(".flag-expression-problem").click()
    expect(field).to_be_focused()
    assert field.evaluate("(f) => f.value.slice(f.selectionStart, f.selectionEnd)") == "mean"
    dialog.evaluate("window.checkAnswer = { ok: false, message: 'cannot compare', start: null, end: null }")
    field.fill('(pl.col("t") >= "x")')
    expect(root.locator(".flag-expression-problem")).to_have_text("cannot compare")
    root.locator(".flag-expression-problem").click()
    assert field.evaluate("(f) => [f.selectionStart, f.selectionEnd]") == [20, 20]


def test_typing_goes_on_after_a_problem(dialog: Page) -> None:
    """A problem told while the expression is typed unfinished moves no caret: what is typed next follows it."""
    dialog.evaluate(
        "window.checkAnswer = { ok: false, message: 'invalid syntax', "
        "start: { line: 1, column: 0 }, end: { line: 1, column: 1 } }"
    )
    root = dialog.locator("#expr-under-test")
    field = root.locator(".flag-expression-text")
    field.press_sequentially("pl.")
    expect(root.locator(".flag-expression-problem")).to_have_text("Line 1, column 1: invalid syntax")
    field.press_sequentially('col("a")')
    assert field.input_value() == 'pl.col("a")'
    dialog.wait_for_function("window.checked.at(-1) === 'pl.col(\"a\")'")


def test_typing_drops_the_older_check_and_a_refusal_stays(dialog: Page) -> None:
    """Only the text typed last is checked once typing paused; a refusal of Create is told in the dialog, which stays open; Cancel makes nothing."""
    root = dialog.locator("#expr-under-test")
    field = root.locator(".flag-expression-text")
    field.press_sequentially('(pl.col("a") > 1)', delay=20)
    expect(root.locator(".flag-create")).to_be_enabled()
    assert dialog.evaluate("window.checked") == ['(pl.col("a") > 1)']
    dialog.evaluate("window.createAnswer = [400, { detail: 'conversion from `str` to `i64` failed' }]")
    root.locator(".flag-create").click()
    expect(root.locator(".flag-error")).to_have_text("conversion from `str` to `i64` failed")
    expect(root).to_be_visible()
    expect(field).to_be_enabled()
    root.locator(".flag-cancel").click()
    expect(root).not_to_be_visible()
    assert dialog.evaluate("window.made") == []


def test_ctrl_shift_j_opens_unless_a_key_is_taken(js_page: Page) -> None:
    """Ctrl+Shift+J opens when it may; not in a field, not without Shift."""
    js_page.evaluate(
        """async () => {
          const { attachFlagExpressionKey } = await import("/static/js/flagexpressiondialog.js");
          window.opened = 0;
          window.mayOpen = true;
          attachFlagExpressionKey(() => window.mayOpen, () => { window.opened++; });
          document.activeElement?.blur();
        }"""
    )
    js_page.keyboard.press("Control+Shift+J")
    js_page.keyboard.press("Control+J")
    js_page.evaluate("window.mayOpen = false")
    js_page.keyboard.press("Control+Shift+J")
    assert js_page.evaluate("window.opened") == 1


def test_a_file_s_flags_by_expression_are_made_again(js_page: Page) -> None:
    """`createFlags` sends a flag by expression to its route and one of a condition to its own; the mark's title tells the expression."""
    found = js_page.evaluate(
        """async () => {
          const { createFlags } = await import("/static/js/flagdialog.js");
          const { flagTitle } = await import("/static/js/flagtexts.js");
          const asked = [];
          window.fetch = async (url, init) => {
            asked.push([url, JSON.parse(init.body)]);
            return new Response("{}", { status: 200 });
          };
          const refused = await createFlags([
            { kind: "expression", expr: "E", name: "e" },
            { kind: "condition", column: "t", op: "ge", value: 1, labels: ["a", "b"], name: "c" },
          ]);
          return { asked, refused, title: flagTitle({ kind: "expression", expr: "E" }) };
        }"""
    )
    assert found["asked"] == [
        ["/api/flags/expression", {"expr": "E", "name": "e"}],
        ["/api/flags", {"column": "t", "op": "ge", "labels": ["a", "b"], "name": "c", "value": 1}],
    ]
    assert found["refused"] == []
    assert found["title"] == "Expression: E"


def test_the_dialog_stays_open_while_create_waits(dialog: Page) -> None:
    """While Create waits for its answer, Cancel is off and Escape does not close the dialog; the answer then closes it and the flag made is told (PR #406 review)."""
    dialog.evaluate(
        """() => {
          const answer = window.fetch;
          window.fetch = async (url, init) => {
            if (url === "/api/flags/expression") await new Promise((resolve) => { window.release = resolve; });
            return answer(url, init);
          };
        }"""
    )
    root = dialog.locator("#expr-under-test")
    root.locator(".flag-expression-text").fill('(pl.col("a") > 1)')
    expect(root.locator(".flag-create")).to_be_enabled()
    root.locator(".flag-create").click()
    expect(root.locator(".flag-cancel")).to_be_disabled()
    dialog.keyboard.press("Escape")
    expect(root).to_be_visible()
    dialog.evaluate("window.release()")
    expect(root).not_to_be_visible()
    assert dialog.evaluate("window.made") == ["heat"]
    dialog.evaluate("window.exprDialog.open()")
    expect(root.locator(".flag-cancel")).to_be_enabled()


def test_a_check_marks_an_expression_with_nothing_wrong(dialog: Page) -> None:
    """Only an answer with nothing wrong shows the green check, without text and read as No problems; typing, checking, a problem and a blank field show none (Issue #418)."""
    root = dialog.locator("#expr-under-test")
    problem = root.locator(".flag-expression-problem")
    mark = problem.locator("svg.flag-expression-ok")
    field = root.locator(".flag-expression-text")
    expect(mark).to_have_count(0)
    field.fill('(pl.col("a") > 1)')
    expect(mark).to_have_count(1)
    expect(mark).to_have_attribute("role", "img")
    expect(mark).to_have_attribute("aria-label", "No problems")
    expect(problem).to_have_text("")
    field.press("End")
    field.press_sequentially(" ")
    expect(mark).to_have_count(0)
    dialog.evaluate("window.checkAnswer = { ok: false, message: 'x', start: null, end: null }")
    expect(problem).to_have_text("x")
    expect(mark).to_have_count(0)
    dialog.evaluate("window.checkAnswer = { ok: true, name: 'heat' }")
    field.fill(" ")
    expect(problem).to_have_text("")
    expect(mark).to_have_count(0)


def test_tab_indents_the_expression_and_is_checked(dialog: Page) -> None:
    """Tab in the expression's field indents by 4 spaces instead of leaving it, and the text is checked again; the placeholder is indented alike (Issue #418)."""
    root = dialog.locator("#expr-under-test")
    field = root.locator(".flag-expression-text")
    assert "\n    .then(" in field.get_attribute("placeholder")
    field.fill('pl.when(pl.col("a") > 1)\n.then(pl.lit(1))')
    expect(root.locator(".flag-create")).to_be_enabled()
    field.evaluate("(f) => f.setSelectionRange(f.value.indexOf('.then'), f.value.indexOf('.then'))")
    dialog.keyboard.press("Tab")
    expect(field).to_be_focused()
    assert field.input_value() == 'pl.when(pl.col("a") > 1)\n    .then(pl.lit(1))'
    expect(root.locator(".flag-create")).to_be_enabled()
    assert dialog.evaluate("window.checked.at(-1)") == 'pl.when(pl.col("a") > 1)\n    .then(pl.lit(1))'


def test_the_brackets_of_the_expression_are_marked(dialog: Page) -> None:
    """The expression's field sits on its bracket layer: the caret's pair is marked, and a bracket left open is marked in red (Issue #418)."""
    root = dialog.locator("#expr-under-test")
    field = root.locator(".flag-expression-text")
    field.focus()
    field.press_sequentially('pl.col("a")')
    expect(root.locator(".code-field .code-backdrop .bracket-match")).to_have_count(2)
    field.press_sequentially(".is_in([1]")
    expect(root.locator(".code-backdrop .bracket-lone")).to_have_text("(")
    dialog.evaluate("window.exprDialog.dialog.close(); window.exprDialog.open()")
    expect(root.locator(".code-backdrop span")).to_have_count(0)


def test_a_flag_the_server_has_already_is_not_refused(js_page: Page) -> None:
    """`createFlags` takes a flag refused as one of the same definition, by condition or by expression, as made; any other refusal is told (Issue #418)."""
    found = js_page.evaluate(
        """async () => {
          const { createFlags } = await import("/static/js/flagdialog.js");
          const details = ["The same flag already exists: c", "A flag column of the same expression already exists: e", "Column not in the data: t"];
          window.fetch = async () => new Response(JSON.stringify({ detail: details.shift() }), { status: 400 });
          return createFlags([
            { kind: "condition", column: "t", op: "ge", value: 1, labels: ["a", "b"], name: "c" },
            { kind: "expression", expr: "E", name: "e" },
            { kind: "expression", expr: "F", name: "f" },
          ]);
        }"""
    )
    assert found == [{"name": "f", "detail": "Column not in the data: t", "transform": False}]


def test_the_list_of_what_may_be_written_opens_with_the_question_mark(dialog: Page) -> None:
    """The ? button by the title opens and closes the list (aria-expanded) above the buttons: the note of the type of the result (Issue #534), the kinds with their items, then what may not be written; it is closed at each opening of the dialog and read once per page (Issue #414)."""
    root = dialog.locator("#expr-under-test")
    button = root.locator(".flag-expression-head .flag-help-button")
    panel = root.locator(".flag-help")
    expect(button).to_have_attribute("aria-expanded", "false")
    expect(button).to_have_attribute("aria-controls", panel.get_attribute("id"))
    expect(panel).to_be_hidden()
    button.click()
    expect(button).to_have_attribute("aria-expanded", "true")
    expect(panel).to_be_visible()
    expect(panel.locator(".flag-help-title")).to_have_text(["Methods", "Not allowed"])
    # The note of the type of the result comes first, before every heading (Issue #534).
    expect(panel.locator(":scope > *").first).to_have_class("flag-help-note")
    expect(panel.locator(".flag-help-note")).to_have_text(
        "A result of numbers or datetimes makes a numeric or datetime column; any other result makes a text (category) column. To make a category, write .cast(pl.String) at the end."
    )
    expect(panel.locator(".flag-help-item").first).to_have_text(".geGreater than or equal to (same as >=)")
    expect(panel.locator(".flag-help-refused")).to_have_text("and, or, notPython's booleans, not values of the expression. Instead: &, |, ~")
    assert root.evaluate("(d) => [...d.children].map((c) => c.className).slice(-2)") == ["flag-help", "join-buttons"]
    button.click()
    expect(panel).to_be_hidden()
    button.click()
    dialog.evaluate("window.exprDialog.dialog.close(); window.exprDialog.open()")
    expect(panel).to_be_hidden()
    expect(button).to_have_attribute("aria-expanded", "false")
    assert dialog.evaluate("window.allowedAsked") == 1


def test_a_list_not_read_is_told_and_read_again(js_page: Page) -> None:
    """A list the server does not give is told in the panel and read again at the next opening of the dialog (Issue #414)."""
    js_page.evaluate("window.allowedAnswer = [500, { detail: 'boom' }]")
    js_page.evaluate(OPEN)
    root = js_page.locator("#expr-under-test")
    root.locator(".flag-help-button").click()
    expect(root.locator(".flag-help")).to_have_text("Could not read the list: boom")
    js_page.evaluate("window.allowedAnswer = [200, { groups: [], refused: [] }]")
    js_page.evaluate("window.exprDialog.dialog.close(); window.exprDialog.open()")
    root.locator(".flag-help-button").click()
    expect(root.locator(".flag-help-title")).to_have_text(["Not allowed"])
    assert js_page.evaluate("window.allowedAsked") == 2
    js_page.evaluate("delete window.allowedAnswer; document.getElementById('expr-under-test').remove()")


def test_the_keys_work_with_the_list_open(dialog: Page) -> None:
    """With the list open, Ctrl+Enter makes the flag; Escape closes the dialog (Issue #414)."""
    root = dialog.locator("#expr-under-test")
    root.locator(".flag-help-button").click()
    field = root.locator(".flag-expression-text")
    field.fill('(pl.col("a") > 1)')
    expect(root.locator(".flag-create")).to_be_enabled()
    field.press("Control+Enter")
    expect(root).not_to_be_visible()
    assert dialog.evaluate("window.made") == ["heat"]
    dialog.evaluate("window.exprDialog.open()")
    root.locator(".flag-help-button").click()
    dialog.keyboard.press("Escape")
    expect(root).not_to_be_visible()
