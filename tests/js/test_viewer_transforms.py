"""JS: the Viewer's Transform menu and the dialogs of a column by expression and of the added columns (Issue #558): older checks dropped, the keys, the dialog while a column is made, Abort, and Remove."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.js

# Holds each request (its URL, method and JSON body) until the test answers
# it with `window.__answer(<index>, <status>, <body or null>)`.
STUB = """() => {
  window.__requests = [];
  window.__pending = [];
  window.fetch = (url, init) => new Promise((resolve) => {
    window.__requests.push({ url, method: init?.method ?? "GET", body: init?.body ? JSON.parse(init.body) : null });
    window.__pending.push(resolve);
  });
  window.__answer = (i, status, body) =>
    window.__pending[i](new Response(body === null ? null : JSON.stringify(body), { status }));
}"""


def _requests(page: Page, count: int) -> list[dict]:
    """Wait until `count` requests were sent and return them."""
    page.wait_for_function("(n) => window.__requests.length >= n", arg=count)
    return page.evaluate("() => window.__requests")


def _answer(page: Page, index: int, status: int, body: object) -> None:
    """Answer the request `index`."""
    page.evaluate("([i, s, b]) => window.__answer(i, s, b)", [index, status, body])


@pytest.fixture
def dialog(viewer_js_page: Page) -> Page:
    """Open the dialog of a column by expression, its `created` and `running` calls noted in `window.__created` and `window.__running`."""
    page = viewer_js_page
    page.evaluate(STUB)
    page.evaluate(
        """async () => {
          const { ExpressionDialog } = await import("/static/expression_dialog.js");
          window.__created = [];
          window.__running = [];
          window.__dialog = new ExpressionDialog({
            created: (made) => window.__created.push(made),
            running: (on) => window.__running.push(on),
          });
          window.__dialog.open();
        }"""
    )
    return page


def _checked_ok(page: Page, name: str = "m", expr: str = 'pl.col("n")') -> None:
    """Type a name and an expression and pass their check (the last one sent, once typing paused)."""
    before = page.evaluate("() => window.__requests.length")
    page.locator("[data-field='name']").fill(name)
    page.locator("[data-field='expr']").fill(expr)
    requests = _requests(page, before + 1)
    page.wait_for_timeout(400)
    requests = page.evaluate("() => window.__requests")
    _answer(page, len(requests) - 1, 200, {"ok": True})
    expect(page.get_by_role("button", name="Create")).to_be_enabled()


def test_text_offset_counts_lines_from_1_and_columns_from_0(viewer_js_page: Page) -> None:
    """A place in a later line counts the earlier lines and their breaks; a place past the text stays in it."""
    found = viewer_js_page.evaluate(
        """async () => {
          const { textOffset } = await import("/static/expression_dialog.js");
          return [textOffset("ab\\ncd", { line: 2, column: 1 }), textOffset("ab", { line: 5, column: 9 })];
        }"""
    )
    assert found == [4, 2]


def test_an_older_check_s_answer_is_dropped(dialog: Page) -> None:
    """The answer to the latest check turns Create on; the earlier one, answered later, changes nothing."""
    page = dialog
    page.locator("[data-field='name']").fill("m")
    page.locator("[data-field='expr']").fill('pl.col("n"')
    first = _requests(page, 1)[0]
    page.locator("[data-field='expr']").fill('pl.col("n")')
    second = _requests(page, 2)[1]
    assert (first["url"], first["body"]["expr"], second["body"]["expr"]) == ("/api/transforms/expression/check", 'pl.col("n"', 'pl.col("n")')
    _answer(page, 1, 200, {"ok": True})
    expect(page.get_by_role("button", name="Create")).to_be_enabled()
    _answer(page, 0, 200, {"ok": False, "message": "old", "start": None, "end": None})
    page.evaluate("() => new Promise((r) => setTimeout(r, 50))")
    expect(page.locator(".viewer-transform-problem")).to_have_text("")
    expect(page.get_by_role("button", name="Create")).to_be_enabled()


def test_what_is_wrong_is_told_and_a_click_selects_its_place(dialog: Page) -> None:
    """The message shows below the expression with Create off; clicking it selects its place, which typing never does."""
    page = dialog
    page.locator("[data-field='name']").fill("m")
    expression = page.locator("[data-field='expr']")
    expression.fill('1 +\npl.col("q")')
    _requests(page, 1)
    _answer(page, 0, 200, {"ok": False, "message": "Column not found: q", "start": {"line": 2, "column": 0}, "end": {"line": 2, "column": 11}})
    problem = page.locator(".viewer-transform-problem")
    expect(problem).to_have_text("Column not found: q")
    expect(page.get_by_role("button", name="Create")).to_be_disabled()
    assert expression.evaluate("(e) => [e.selectionStart, e.selectionEnd]") == [15, 15]
    problem.click()
    assert expression.evaluate("(e) => [e.selectionStart, e.selectionEnd]") == [4, 15]


def test_ctrl_enter_and_enter_in_the_name_create_and_enter_in_the_expression_breaks_the_line(dialog: Page) -> None:
    """Enter in the expression adds a line; Ctrl+Enter there, or Enter in the name, sends Create."""
    page = dialog
    _checked_ok(page)
    expression = page.locator("[data-field='expr']")
    expression.press("End")
    expression.press("Enter")
    assert expression.input_value() == 'pl.col("n")\n'
    _answer(page, len(_requests(page, 2)) - 1, 200, {"ok": True})
    expect(page.get_by_role("button", name="Create")).to_be_enabled()
    expression.press("Control+Enter")
    sent = _requests(page, 3)[-1]
    assert (sent["url"], sent["body"]) == ("/api/transforms/expression", {"expr": 'pl.col("n")\n', "name": "m"})
    _answer(page, len(sent) and 2, 409, {"detail": "cancelled"})
    expect(page.locator(".viewer-transform-problem")).to_have_text("Cancelled.")
    count = len(page.evaluate("() => window.__requests"))
    page.locator("[data-field='name']").press("Enter")
    assert _requests(page, count + 1)[-1]["url"] == "/api/transforms/expression"


def test_while_creating_the_fields_are_off_escape_stays_and_abort_cancels(dialog: Page) -> None:
    """The fields and buttons are off, the spinner and Abort show, Escape keeps it open; Abort sends the cancel, and ``cancelled`` gives the fields back with ``Cancelled.``."""
    page = dialog
    _checked_ok(page)
    page.get_by_role("button", name="Create").click()
    _requests(page, 2)
    for field in ("[data-field='name']", "[data-field='expr']"):
        expect(page.locator(field)).to_be_disabled()
    expect(page.get_by_role("button", name="Create")).to_be_disabled()
    expect(page.get_by_role("button", name="Cancel")).to_be_disabled()
    expect(page.locator(".viewer-transform-waiting")).to_be_visible()
    assert page.evaluate("() => window.__running") == [True]
    page.keyboard.press("Escape")
    expect(page.locator(".viewer-expression-dialog")).to_be_visible()
    page.get_by_role("button", name="Abort").click()
    cancel = _requests(page, 3)[2]
    assert (cancel["url"], cancel["method"]) == ("/api/transforms/cancel", "POST")
    _answer(page, 2, 204, None)
    _answer(page, 1, 409, {"detail": "cancelled"})
    expect(page.locator(".viewer-transform-problem")).to_have_text("Cancelled.")
    expect(page.locator("[data-field='expr']")).to_be_enabled()
    expect(page.get_by_role("button", name="Create")).to_be_enabled()
    expect(page.locator(".viewer-transform-waiting")).to_be_hidden()
    expect(page.locator(".viewer-expression-dialog")).to_be_visible()
    assert page.evaluate("() => window.__running") == [True, False]
    assert page.evaluate("() => window.__created") == []


def test_a_column_made_closes_the_dialog_and_a_refusal_keeps_it_open(dialog: Page) -> None:
    """A 400 tells its detail and stays open; a 200 closes the dialog and gives the column made."""
    page = dialog
    _checked_ok(page)
    page.get_by_role("button", name="Create").click()
    _requests(page, 2)
    _answer(page, 1, 400, {"detail": "Could not make the column: x", "start": None, "end": None})
    expect(page.locator(".viewer-transform-problem")).to_have_text("Could not make the column: x")
    expect(page.locator(".viewer-expression-dialog")).to_be_visible()
    _checked_ok(page, name="k")
    count = len(page.evaluate("() => window.__requests"))
    page.get_by_role("button", name="Create").click()
    _answer(page, len(_requests(page, count + 1)) - 1, 200, {"id": 1, "columns": ["k"]})
    expect(page.locator(".viewer-expression-dialog")).to_be_hidden()
    assert page.evaluate("() => window.__created") == [{"id": 1, "columns": ["k"]}]


def test_the_menu_s_items_are_off_while_a_transform_runs(viewer_js_page: Page) -> None:
    """Opening focuses the first item; Escape and a press outside close it; while running, its items are off."""
    page = viewer_js_page
    page.evaluate(
        """async () => {
          const { mountTransformMenu } = await import("/static/transform_menu.js");
          const container = document.createElement("div");
          document.body.append(container);
          window.__opened = [];
          window.__menu = mountTransformMenu(container, [
            { name: "a", text: "First…", open: () => window.__opened.push("a") },
            "separator",
            { name: "b", text: "Second…", open: () => window.__opened.push("b") },
          ]);
        }"""
    )
    button = page.get_by_role("button", name="Transform")
    button.click()
    expect(page.get_by_role("menuitem", name="First…")).to_be_focused()
    page.keyboard.press("Escape")
    expect(page.get_by_role("menu")).to_be_hidden()
    expect(button).to_be_focused()
    button.click()
    page.mouse.click(500, 500)
    expect(page.get_by_role("menu")).to_be_hidden()
    button.click()
    page.get_by_role("menuitem", name="Second…").press("Enter")
    assert page.evaluate("() => window.__opened") == ["b"]
    page.evaluate("() => window.__menu.setRunning(true)")
    button.click()
    expect(page.get_by_role("menuitem", name="First…")).to_be_disabled()
    expect(page.get_by_role("menuitem", name="Second…")).to_be_disabled()
    page.evaluate("() => window.__menu.setRunning(false)")
    expect(page.get_by_role("menuitem", name="First…")).to_be_enabled()


def test_the_added_columns_are_listed_and_removed(viewer_js_page: Page) -> None:
    """Each transform's column, kind and expression with Remove; a 409 tells its detail; a 204 lists them again and calls `changed`; none left reads ``No columns added.``."""
    page = viewer_js_page
    page.evaluate(STUB)
    page.evaluate(
        """async () => {
          const { AddedColumnsDialog } = await import("/static/added_columns_dialog.js");
          window.__changed = 0;
          new AddedColumnsDialog({ changed: () => { window.__changed += 1; } }).open();
        }"""
    )
    listing = {"transforms": [{"id": 3, "kind": "expression", "columns": ["m"], "name": "m", "expr": 'pl.col("n") * 2'}]}
    assert _requests(page, 1)[0]["url"] == "/api/transforms"
    _answer(page, 0, 200, listing)
    row = page.locator(".viewer-added-row")
    expect(row).to_have_count(1)
    expect(row).to_contain_text("m")
    expect(row).to_contain_text("Expression")
    expect(row).to_contain_text('pl.col("n") * 2')
    row.get_by_role("button", name="Remove").click()
    sent = _requests(page, 2)[1]
    assert (sent["url"], sent["method"]) == ("/api/transforms/3", "DELETE")
    _answer(page, 1, 409, {"detail": '"k" reads "m". Remove it first.'})
    expect(page.locator(".viewer-added-dialog .viewer-transform-problem")).to_have_text('"k" reads "m". Remove it first.')
    row.get_by_role("button", name="Remove").click()
    _requests(page, 3)
    _answer(page, 2, 204, None)
    _requests(page, 4)
    _answer(page, 3, 200, {"transforms": []})
    expect(page.locator(".viewer-added-none")).to_have_text("No columns added.")
    assert page.evaluate("() => window.__changed") == 1
