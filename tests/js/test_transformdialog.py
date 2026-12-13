"""JS: the columns transformed (Issue #632): the dialog of flagexpressiondialog.js made to transform a column, and the transformations of a file of the drawing settings made again (flagdialog.js)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.js

# Opens the dialog to transform the column `a b` on stubs of the server:
# `/api/transforms/check` answers `window.checkAnswer` and records each body
# (`window.checked`); `/api/transforms` answers `window.createAnswer`
# (`[status, body]`) and records each body (`window.sent`).
OPEN = """async () => {
  const { FlagExpressionDialog, TRANSFORM } = await import("/static/js/flagexpressiondialog.js");
  document.getElementById("transform-under-test")?.remove();
  window.checked = [];
  window.sent = [];
  window.checkAnswer = { ok: true };
  window.createAnswer = [200, {}];
  window.fetch = async (url, init) => {
    const body = JSON.parse(init.body);
    if (url === "/api/transforms/check") {
      window.checked.push(body);
      return new Response(JSON.stringify(window.checkAnswer));
    }
    window.sent.push([url, body]);
    const [status, answer] = window.createAnswer;
    return new Response(JSON.stringify(answer), { status });
  };
  const dialog = document.createElement("dialog");
  dialog.id = "transform-under-test";
  document.body.append(dialog);
  window.made = [];
  window.transformDialog = new FlagExpressionDialog(dialog, {
    created: (name) => { window.made.push(name); },
    mode: TRANSFORM,
  });
  window.transformDialog.open({ name: "a b", numeric: true, temporal: null, flag: false });
}"""


@pytest.fixture
def dialog(js_page: Page) -> Iterator[Page]:
    """Open the dialog on the stubs of the server; remove it after (a modal dialog left open makes the page inert)."""
    js_page.evaluate(OPEN)
    yield js_page
    js_page.evaluate("document.getElementById('transform-under-test')?.remove()")


def test_the_dialog_opens_on_the_column_and_applies(dialog: Page) -> None:
    """Titled for the column, with no name, its expression the column itself focused and checked at once; Apply sends the column and the expression and closes."""
    root = dialog.locator("#transform-under-test")
    field = root.locator(".flag-expression-text")
    expect(root.locator(".join-title")).to_have_text('Transform "a b"')
    expect(root.locator(".flag-expression-name")).to_have_count(0)
    expect(field).to_have_value('pl.col("a b")')
    expect(field).to_be_focused()
    apply = root.locator(".flag-create")
    expect(apply).to_have_text("Apply")
    expect(apply).to_be_enabled()
    assert dialog.evaluate("window.checked") == [{"column": "a b", "expr": 'pl.col("a b")'}]
    field.fill('pl.col("a b") * 2')
    expect(apply).to_be_enabled()
    field.press("Control+Enter")
    expect(root).not_to_be_visible()
    assert dialog.evaluate("window.sent") == [["/api/transforms", {"column": "a b", "expr": 'pl.col("a b") * 2'}]]
    assert dialog.evaluate("window.made") == ["a b"]


def test_a_refusal_keeps_the_dialog_open(dialog: Page) -> None:
    """What the check finds wrong keeps Apply off; a refusal of Apply is told in the dialog, which stays open."""
    root = dialog.locator("#transform-under-test")
    field = root.locator(".flag-expression-text")
    expect(root.locator(".flag-create")).to_be_enabled()
    dialog.evaluate("window.checkAnswer = { ok: false, message: 'a b cannot be transformed: …', start: null, end: null }")
    field.fill('pl.col("a b") + 1')
    expect(root.locator(".flag-expression-problem")).to_have_text("a b cannot be transformed: …")
    expect(root.locator(".flag-create")).to_be_disabled()
    dialog.evaluate("window.checkAnswer = { ok: true }; window.createAnswer = [400, { detail: 'conversion failed' }]")
    field.fill('pl.col("a b") + 2')
    expect(root.locator(".flag-create")).to_be_enabled()
    root.locator(".flag-create").click()
    expect(root.locator(".flag-error")).to_have_text("conversion failed")
    expect(root).to_be_visible()
    assert dialog.evaluate("window.made") == []


def test_the_transformations_of_a_file_are_made_in_order(js_page: Page) -> None:
    """`createFlags` sends the flags and the transformations of a file in their order; without `transforms` (the server has some already), the transformations are not sent; a refused one is told as a transformation of its column."""
    found = js_page.evaluate(
        """async () => {
          const { createFlags, refusedFlagText } = await import("/static/js/flagdialog.js");
          const asked = [];
          window.fetch = async (url, init) => {
            asked.push([url, JSON.parse(init.body)]);
            const refused = url === "/api/transforms" && asked.length === 3;
            return new Response(JSON.stringify(refused ? { detail: "Column not in the data: n" } : { name: "e" }), { status: refused ? 400 : 200 });
          };
          const flags = [
            { kind: "transform", column: "t", expr: "A" },
            { kind: "expression", expr: "E", name: "e" },
            { kind: "transform", column: "n", expr: "B" },
          ];
          const refused = await createFlags(flags);
          const first = asked.splice(0);
          const again = await createFlags(flags, false);
          return { first, refused, text: refusedFlagText(refused[0]), again, asked };
        }"""
    )
    assert found["first"] == [
        ["/api/transforms", {"column": "t", "expr": "A"}],
        ["/api/flags/expression", {"expr": "E", "name": "e"}],
        ["/api/transforms", {"column": "n", "expr": "B"}],
    ]
    assert found["refused"] == [{"name": "n", "detail": "Column not in the data: n", "transform": True}]
    assert found["text"] == "Could not make the transform of the drawing settings (n: Column not in the data: n)"
    assert found["again"] == []
    assert found["asked"] == [["/api/flags/expression", {"expr": "E", "name": "e"}]]
