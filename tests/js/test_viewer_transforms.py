"""JS: the Viewer's Transform menu and the dialogs of a column by expression and of the added columns (Issue #558): older checks dropped, the keys, the dialog while a column is made, Abort, and Remove; the dialog of a flag of duplicates, its column fields and the message shown once (Issue #559)."""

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


#: The list of a column field while it is shown (a popover).
OPEN_LIST = ".viewer-column-list:popover-open"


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


# --- the flag of duplicates (Issue #559)

#: The columns a transform may read, as ``GET /api/transforms/columns`` answers.
READABLE = {"columns": ["price", "Prize", "quantity", "lot"]}


@pytest.fixture
def duplicates(viewer_js_page: Page) -> Page:
    """Open the dialog of a flag of duplicates with the columns of `READABLE`, its `created` and `running` calls noted in `window.__created` and `window.__running`."""
    page = viewer_js_page
    page.evaluate(STUB)
    page.evaluate(
        """async () => {
          const { DuplicateDialog } = await import("/static/duplicate_dialog.js");
          window.__created = [];
          window.__running = [];
          window.__dialog = new DuplicateDialog({
            created: (made) => window.__created.push(made),
            running: (on) => window.__running.push(on),
          });
          window.__dialog.open();
        }"""
    )
    assert _requests(page, 1)[0]["url"] == "/api/transforms/columns"
    _answer(page, 0, 200, READABLE)
    return page


def _pick(page: Page, row: int, text: str, column: str) -> None:
    """Type `text` in the column field of `row` (from 0) and click `column` in its list."""
    field = page.locator("[data-field='column']").nth(row)
    field.fill(text)
    page.locator(f"{OPEN_LIST} [role='option']", has_text=column).first.click()
    expect(field).to_have_value(column)


def close_with_a_list_open(page: Page, dialog: str, how: str) -> None:
    """Open the list of the first column field of `dialog` (a selector), close the dialog `how` (``cancel``, ``escape`` twice, or ``close`` by its code) and check that no list stays open."""
    page.locator("[data-field='column']").first.fill("lo")
    expect(page.locator(OPEN_LIST)).to_have_count(1)
    if how == "cancel":
        page.locator(dialog).get_by_role("button", name="Cancel").click()
    elif how == "escape":
        page.keyboard.press("Escape")
        expect(page.locator(OPEN_LIST)).to_have_count(0)
        page.keyboard.press("Escape")
    else:
        page.evaluate("() => window.__dialog.close()")
    expect(page.locator(dialog)).to_be_hidden()
    expect(page.locator(OPEN_LIST)).to_have_count(0)


def test_the_columns_offered_hold_the_text_typed_and_are_100_at_most(viewer_js_page: Page) -> None:
    """Case is ignored, the table's order kept, and of 100,000 columns the first 100 that match are offered."""
    found = viewer_js_page.evaluate(
        """async () => {
          const { matchingColumns, MAX_SUGGESTIONS } = await import("/static/column_field.js");
          const many = Array.from({ length: 100000 }, (_, i) => `c${i}`);
          return [
            matchingColumns(["price", "Prize", "quantity"], "PRI"),
            matchingColumns(many, "").length,
            matchingColumns(many, "9").slice(0, 3),
            matchingColumns(many, "9").length,
            MAX_SUGGESTIONS,
          ];
        }"""
    )
    assert found == [["price", "Prize"], 100, ["c9", "c19", "c29"], 100, 100]


def test_a_column_is_picked_from_the_list_and_create_turns_on(duplicates: Page) -> None:
    """Typing offers the columns that hold the text; Create is on once every row has a column picked; a column not offered (not readable) is not one."""
    page = duplicates
    create = page.get_by_role("button", name="Create")
    expect(create).to_be_disabled()
    field = page.locator("[data-field='column']")
    field.fill("pri")
    options = page.locator(f"{OPEN_LIST} [role='option']")
    expect(options).to_have_text(["price", "Prize"])
    field.fill("m")
    expect(create).to_be_disabled()
    _pick(page, 0, "pri", "Prize")
    expect(create).to_be_enabled()
    field.fill("added")
    expect(options).to_have_count(0)
    expect(create).to_be_disabled()


def test_rows_are_added_and_removed_and_a_column_twice_keeps_create_off(duplicates: Page) -> None:
    """``+ Add column`` adds a row; × is off with one row; the same column twice keeps Create off; removing a row puts it back on."""
    page = duplicates
    remove = page.get_by_role("button", name="Remove column")
    expect(remove).to_be_disabled()
    _pick(page, 0, "lot", "lot")
    page.get_by_role("button", name="+ Add column").click()
    expect(page.locator("[data-field='column']").nth(1)).to_be_focused()
    expect(remove).to_have_count(2)
    expect(remove.first).to_be_enabled()
    create = page.get_by_role("button", name="Create")
    expect(create).to_be_disabled()
    _pick(page, 1, "LO", "lot")
    expect(create).to_be_disabled()
    _pick(page, 1, "quan", "quantity")
    expect(create).to_be_enabled()
    remove.first.click()
    expect(page.locator("[data-field='column']")).to_have_count(1)
    expect(page.locator("[data-field='column']")).to_have_value("quantity")
    expect(remove).to_be_disabled()
    expect(create).to_be_enabled()


@pytest.mark.parametrize(
    ("duplicated", "unique"), [("", "unique"), ("   ", "unique"), ("same", " same ")], ids=["empty", "blank", "alike"]
)
def test_empty_or_alike_values_keep_create_off(duplicates: Page, duplicated: str, unique: str) -> None:
    """A value empty or white space only, or two values alike but for their ends' white space, keep Create off."""
    page = duplicates
    _pick(page, 0, "lot", "lot")
    page.locator("[data-field='duplicated']").fill(duplicated)
    page.locator("[data-field='unique']").fill(unique)
    expect(page.get_by_role("button", name="Create")).to_be_disabled()


def test_enter_creates_unless_a_list_is_open_and_escape_closes_the_list_first(duplicates: Page) -> None:
    """With a list open, Enter picks and Escape closes the list (the dialog stays); then Enter sends Create, and Escape closes the dialog."""
    page = duplicates
    field = page.locator("[data-field='column']")
    field.fill("lo")
    expect(page.locator(OPEN_LIST)).to_have_count(1)
    field.press("Escape")
    expect(page.locator(OPEN_LIST)).to_have_count(0)
    expect(page.locator(".viewer-duplicate-dialog")).to_be_visible()
    field.press("ArrowDown")
    field.press("Enter")
    expect(field).to_have_value("lot")
    assert len(page.evaluate("() => window.__requests")) == 1
    page.locator("[data-field='name']").fill(" twice ")
    page.locator("[data-field='name']").press("Enter")
    sent = _requests(page, 2)[1]
    assert (sent["url"], sent["body"]) == (
        "/api/transforms/duplicate",
        {"columns": ["lot"], "labels": ["duplicated", "unique"], "name": " twice "},
    )
    _answer(page, 1, 409, {"detail": "cancelled"})
    expect(page.locator(".viewer-transform-problem")).to_have_text("Cancelled.")
    page.keyboard.press("Escape")
    expect(page.locator(".viewer-duplicate-dialog")).to_be_hidden()


@pytest.mark.parametrize("how", ["cancel", "escape", "close"])
def test_no_list_stays_open_once_the_dialog_is_closed(duplicates: Page, how: str) -> None:
    """Closed by Cancel, by Escape (the first closes the list, the second the dialog) or by its code with a list open, the dialog leaves no list shown: the list is a popover in the top layer, out of the dialog (Issue #573)."""
    close_with_a_list_open(duplicates, ".viewer-duplicate-dialog", how)


def test_while_creating_escape_stays_abort_cancels_and_a_refusal_keeps_create_off(duplicates: Page) -> None:
    """The fields are off and Abort sends the cancel; a 400 tells its detail and keeps Create off until a field changes; a 200 closes it and gives the flag with its value of the rows duplicated."""
    page = duplicates
    _pick(page, 0, "price", "price")
    page.locator("[data-field='duplicated']").fill(" again ")
    create = page.get_by_role("button", name="Create")
    create.click()
    _requests(page, 2)
    for field in ("[data-field='column']", "[data-field='duplicated']", "[data-field='name']"):
        expect(page.locator(field)).to_be_disabled()
    expect(page.get_by_role("button", name="+ Add column")).to_be_disabled()
    page.keyboard.press("Escape")
    expect(page.locator(".viewer-duplicate-dialog")).to_be_visible()
    page.get_by_role("button", name="Abort").click()
    assert _requests(page, 3)[2]["url"] == "/api/transforms/cancel"
    _answer(page, 2, 204, None)
    _answer(page, 1, 400, {"detail": "The same flag of duplicates already exists: duplicated"})
    expect(page.locator(".viewer-transform-problem")).to_have_text("The same flag of duplicates already exists: duplicated")
    expect(create).to_be_disabled()
    page.locator("[data-field='unique']").fill("once")
    expect(create).to_be_enabled()
    create.click()
    _answer(page, len(_requests(page, 4)) - 1, 200, {"id": 2, "columns": ["duplicated_2"]})
    expect(page.locator(".viewer-duplicate-dialog")).to_be_hidden()
    expect(page.locator(OPEN_LIST)).to_have_count(0)
    assert page.evaluate("() => window.__created") == [{"id": 2, "columns": ["duplicated_2"], "duplicated": "again"}]
    assert page.evaluate("() => window.__running") == [True, False, True, False]


def test_the_message_shows_once_and_its_button_closes_it(viewer_js_page: Page) -> None:
    """Hidden until shown; the text of a flag tells how to filter it; × hides it."""
    page = viewer_js_page
    page.evaluate(
        """async () => {
          const { mountTransformNotice } = await import("/static/transform_notice.js");
          const { noticeText } = await import("/static/duplicate_dialog.js");
          const container = document.createElement("div");
          container.id = "notice";
          document.body.append(container);
          window.__notice = mountTransformNotice(container);
          window.__text = noticeText("duplicated", "again");
        }"""
    )
    notice = page.locator("#notice")
    expect(notice).to_be_hidden()
    page.evaluate("() => window.__notice.show(window.__text)")
    expect(notice).to_have_text('To see only the duplicated rows, filter "duplicated" by "again" in its column menu.×')
    page.get_by_role("button", name="Close").click()
    expect(notice).to_be_hidden()


def test_a_flag_of_duplicates_is_listed_with_its_columns_and_values(viewer_js_page: Page) -> None:
    """Its kind is ``Duplicates`` and its text the columns chosen and the two values."""
    page = viewer_js_page
    text = page.evaluate(
        """async () => {
          const { transformRow } = await import("/static/added_columns_dialog.js");
          const row = transformRow({ id: 1, kind: "duplicate", columns: ["duplicated"], name: "duplicated",
            subset: ["n", "s"], labels: ["duplicated", "unique"] });
          return [row.querySelector(".viewer-added-kind").textContent, row.querySelector(".viewer-added-text").textContent];
        }"""
    )
    assert text == ["Duplicates", "n, s (duplicated / unique)"]
