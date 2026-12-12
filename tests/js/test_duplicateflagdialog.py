"""JS: duplicateflagdialog.js, the dialog of a flag of duplicates: its rows of columns, Create, the body sent, the keys, the wait with Abort, and the flag of a file of the drawing settings (Issue #538)."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from playwright.sync_api import Page, expect

pytestmark = pytest.mark.js

# Opens the dialog with the page's stylesheet on a stub of the server: the
# search of `/api/columns` lists `id`, `day`, `x` and the flag column
# `dupflag` (those holding the words typed); `/api/flags/duplicate` records
# each body in `window.bodies` and answers `window.answer` (`[status,
# body]`), after `window.hold = true` once `window.release()` is called;
# `/api/flags/duplicate/cancel` counts its calls in `window.cancels`.
# `created(name)` records the name in `window.made`, `answered()` counts in
# `window.answered`.
OPEN = """async () => {
  const { DuplicateFlagDialog } = await import("/static/js/duplicateflagdialog.js");
  const columns = [
    { name: "id", dtype: "Int64", numeric: true, temporal: null, flag: false },
    { name: "day", dtype: "String", numeric: false, temporal: null, flag: false },
    { name: "x", dtype: "Float64", numeric: true, temporal: null, flag: false },
    { name: "dupflag", dtype: "String", numeric: false, temporal: null, flag: true },
  ];
  window.bodies = [];
  window.cancels = 0;
  window.answer = [200, { name: "duplicated" }];
  window.hold = false;
  window.made = [];
  window.answered = 0;
  window.fetch = async (url, init) => {
    const [path, query] = String(url).split("?");
    if (path === "/api/columns") {
      const q = new URLSearchParams(query).get("q");
      const found = columns.filter((c) => c.name.includes(q));
      return new Response(JSON.stringify({ total: 4, matched: found.length, columns: found }), { status: 200 });
    }
    if (path === "/api/flags/duplicate/cancel") {
      window.cancels++;
      return new Response(null, { status: 204 });
    }
    window.bodies.push(JSON.parse(init.body));
    if (window.hold) await new Promise((resolve) => { window.release = resolve; });
    const [status, body] = window.answer;
    return new Response(JSON.stringify(body), { status });
  };
  const style = document.createElement("link");
  Object.assign(style, { rel: "stylesheet", href: "/static/app.css", id: "duplicate-style" });
  await new Promise((resolve) => { style.onload = resolve; document.head.append(style); });
  const dialog = document.createElement("dialog");
  dialog.id = "duplicate-under-test";
  document.body.append(dialog);
  window.duplicateDialog = new DuplicateFlagDialog(dialog, {
    created: (name) => { window.made.push(name); },
    answered: () => { window.answered++; },
  });
}"""

D = "#duplicate-under-test"


@pytest.fixture
def dialog(js_page: Page) -> Iterator[Page]:
    """Make the dialog on the stub of the server, open with no column; remove it after."""
    js_page.evaluate(OPEN)
    js_page.evaluate("window.duplicateDialog.open()")
    yield js_page
    js_page.evaluate(
        "document.getElementById('duplicate-under-test').remove(); document.getElementById('duplicate-style').remove()"
    )


def _pick(page: Page, row: int, name: str) -> None:
    """Type `name` in the field of the row `row` and pick it among the candidates."""
    field = page.locator(f"{D} .duplicate-flag-column").nth(row).locator(".join-key-input")
    field.fill(name)
    page.locator(f'{D} .join-candidate[data-name="{name}"]').click()
    expect(field).to_have_value(name)


def _state(page: Page) -> dict:
    """Return the rows (value, disabled, confirmed), whether × of each, `+ Add column`, Create and Cancel are off, and the error of the fields."""
    return page.evaluate(
        """() => {
          const dialog = document.getElementById("duplicate-under-test");
          return {
            rows: [...dialog.querySelectorAll(".duplicate-flag-column .join-key-input")].map((e) => [e.value, e.disabled, e.classList.contains("confirmed")]),
            remove: [...dialog.querySelectorAll(".join-remove-column")].map((e) => e.disabled),
            add: dialog.querySelector(".duplicate-flag-add").disabled,
            create: dialog.querySelector(".flag-create").disabled,
            cancel: dialog.querySelector(".flag-cancel").disabled,
            error: dialog.querySelector(".duplicate-flag-field-error").textContent,
          };
        }"""
    )


def test_the_texts_of_the_columns_and_the_body(js_page: Page) -> None:
    """A column picked twice is told, the first of them; the body has the columns in order, the values only once typed, and the name only when not blank."""
    found = js_page.evaluate(
        """async () => {
          const m = await import("/static/js/duplicateflagdialog.js");
          return {
            none: m.columnsError([]),
            unpicked: m.columnsError(["a", null, null]),
            twice: m.columnsError(["a", "b", "b", "a"]),
            body: m.duplicateBody(["b", "a"], ["duplicated", "unique"], false, "  "),
            typed: m.duplicateBody(["a"], ["d", "unique"], true, " 名前 "),
          };
        }"""
    )
    assert found == {
        "none": None,
        "unpicked": None,
        "twice": "Column picked twice: b",
        "body": {"columns": ["b", "a"], "labels": None, "name": None},
        "typed": {"columns": ["a"], "labels": ["d", "unique"], "name": " 名前 "},
    }


def test_rows_are_added_and_removed_and_the_last_one_stays(dialog: Page) -> None:
    """It opens with one empty row whose × is off; `+ Add column` adds one, × removes it, the last one stays."""
    # The field focused lists its candidates over the rows below: it leaves.
    dialog.locator(f"{D} .join-title").click()
    assert _state(dialog) == {
        "rows": [["", False, False]],
        "remove": [True],
        "add": False,
        "create": True,
        "cancel": False,
        "error": "",
    }
    for _ in range(2):
        dialog.locator(f"{D} .duplicate-flag-add").click()
        # The new row's field is focused, its candidates listed: it leaves.
        expect(dialog.locator(f"{D} .join-key-input").last).to_be_focused()
        dialog.locator(f"{D} .join-title").click()
    assert _state(dialog)["remove"] == [False, False, False]
    dialog.locator(f"{D} .join-remove-column").nth(1).click()
    dialog.locator(f"{D} .join-remove-column").nth(0).click()
    assert _state(dialog)["rows"] == [["", False, False]]
    assert _state(dialog)["remove"] == [True]


def test_the_flag_columns_are_no_candidates(dialog: Page) -> None:
    """The candidates are the columns found but the flag columns."""
    dialog.locator(f"{D} .join-key-input").fill("d")
    expect(dialog.locator(f"{D} .join-candidate")).to_have_text(["id", "day"])
    dialog.locator(f"{D} .join-key-input").fill("dup")
    expect(dialog.locator(f"{D} .join-candidate-none")).to_have_text("No matching columns")


def test_create_is_on_once_every_row_is_picked_once_and_the_values_can_be_sent(dialog: Page) -> None:
    """Create waits for a column picked in every row, none twice (told), and the values not blank or alike (told)."""
    _pick(dialog, 0, "id")
    assert _state(dialog)["create"] is False
    dialog.locator(f"{D} .duplicate-flag-add").click()
    assert _state(dialog)["create"] is True
    _pick(dialog, 1, "id")
    assert (_state(dialog)["create"], _state(dialog)["error"]) == (True, "Column picked twice: id")
    _pick(dialog, 1, "day")
    assert (_state(dialog)["create"], _state(dialog)["error"]) == (False, "")
    dialog.locator(f"{D} .join-key-input").nth(1).fill("da")
    assert _state(dialog)["create"] is True
    _pick(dialog, 1, "day")
    held = dialog.locator(f"{D} .duplicate-flag-held")
    held.fill(" ")
    assert (_state(dialog)["create"], _state(dialog)["error"]) == (True, "Enter the value labels")
    held.fill(" unique ")
    assert (_state(dialog)["create"], _state(dialog)["error"]) == (True, "Make the two value labels different")
    held.fill("重複")
    assert (_state(dialog)["create"], _state(dialog)["error"]) == (False, "")


def test_the_body_sent(dialog: Page) -> None:
    """Create sends the columns in the order of their rows; the values once one is typed (the other its default); the name as typed, null when blank; made, the dialog closes and the flag is told."""
    _pick(dialog, 0, "day")
    dialog.locator(f"{D} .duplicate-flag-add").click()
    _pick(dialog, 1, "id")
    dialog.locator(f"{D} .flag-create").click()
    expect(dialog.locator(D)).not_to_be_visible()
    dialog.evaluate("window.duplicateDialog.open({ name: 'x' })")
    dialog.locator(f"{D} .duplicate-flag-other").fill("one")
    dialog.locator(f"{D} .duplicate-flag-name").fill(" 名前 ")
    dialog.locator(f"{D} .flag-create").click()
    expect(dialog.locator(D)).not_to_be_visible()
    assert dialog.evaluate("window.bodies") == [
        {"columns": ["day", "id"], "labels": None, "name": None},
        {"columns": ["x"], "labels": ["duplicated", "one"], "name": " 名前 "},
    ]
    assert dialog.evaluate("[window.made, window.answered]") == [["duplicated", "duplicated"], 2]


def test_opened_from_the_column_menu_the_column_is_in_the_first_row(dialog: Page) -> None:
    """Opened for a column, the first row holds it picked, and Create is on; opened again empty, it starts empty."""
    dialog.evaluate("window.duplicateDialog.close?.(); document.getElementById('duplicate-under-test').close()")
    dialog.evaluate("window.duplicateDialog.open({ name: 'day' })")
    state = _state(dialog)
    assert (state["rows"], state["create"]) == ([["day", False, True]], False)
    expect(dialog.locator(f"{D} .duplicate-flag-add")).to_be_focused()
    dialog.locator(f"{D} .flag-cancel").click()
    dialog.evaluate("window.duplicateDialog.open()")
    assert _state(dialog)["rows"] == [["", False, False]]
    expect(dialog.locator(f"{D} .join-key-input")).to_be_focused()


def test_enter_creates_but_on_a_button_or_while_candidates_are_listed(dialog: Page) -> None:
    """Enter in a field is Create; on a button it is the button's, and in a field listing its candidates it picks one, not Create."""
    field = dialog.locator(f"{D} .join-key-input")
    field.fill("da")
    expect(dialog.locator(f"{D} .join-candidate")).to_have_text(["day"])
    field.press("ArrowDown")
    field.press("Enter")
    expect(field).to_have_value("day")
    expect(dialog.locator(f"{D} .join-candidates")).to_have_count(0)
    assert dialog.evaluate("window.bodies") == []
    dialog.locator(f"{D} .duplicate-flag-add").press("Enter")
    assert len(_state(dialog)["rows"]) == 2
    assert dialog.evaluate("window.bodies") == []
    dialog.locator(f"{D} .join-remove-column").nth(1).click()
    dialog.locator(f"{D} .duplicate-flag-name").press("Enter")
    expect(dialog.locator(D)).not_to_be_visible()
    assert dialog.evaluate("window.bodies") == [{"columns": ["day"], "labels": None, "name": None}]


def test_escape_and_cancel_close_without_making_one(dialog: Page) -> None:
    """Escape and Cancel close the dialog and send nothing."""
    _pick(dialog, 0, "id")
    dialog.locator(f"{D} .duplicate-flag-name").press("Escape")
    expect(dialog.locator(D)).not_to_be_visible()
    dialog.evaluate("window.duplicateDialog.open()")
    dialog.locator(f"{D} .flag-cancel").click()
    expect(dialog.locator(D)).not_to_be_visible()
    assert dialog.evaluate("window.bodies") == []


def test_a_refusal_is_told_and_the_dialog_stays_open(dialog: Page) -> None:
    """A refusal shows the server's reason in red; the fields come back and nothing is made."""
    dialog.evaluate("window.answer = [400, { detail: 'The same flag already exists: duplicated' }]")
    _pick(dialog, 0, "id")
    dialog.locator(f"{D} .flag-create").click()
    expect(dialog.locator(f"{D} .flag-error")).to_have_text("The same flag already exists: duplicated")
    expect(dialog.locator(f"{D} .flag-error")).not_to_have_class("join-error flag-error join-notice")
    expect(dialog.locator(D)).to_be_visible()
    assert _state(dialog)["create"] is False
    assert dialog.evaluate("[window.made, window.answered]") == [[], 1]


def test_the_wait_is_cancelled_with_abort(dialog: Page) -> None:
    """While Create waits, every field and Cancel are off, Escape does not close the dialog, and Abort shows; Abort sends the cancel and tells `Aborting…`; cancelled, the fields come back with `Aborted.`, told plainly."""
    dialog.evaluate("window.hold = true; window.answer = [409, { detail: 'cancelled' }]")
    _pick(dialog, 0, "id")
    dialog.locator(f"{D} .flag-create").click()
    abort = dialog.locator(f"{D} .join-abort")
    expect(abort).to_be_visible()
    expect(dialog.locator(f"{D} .join-spinner")).to_be_visible()
    expect(dialog.locator(f"{D} .join-busy")).to_be_hidden()
    state = _state(dialog)
    assert (state["rows"], state["add"], state["create"], state["cancel"]) == ([["id", True, True]], True, True, True)
    assert dialog.evaluate(
        f"[...document.querySelectorAll('{D} .duplicate-flag-held, {D} .duplicate-flag-other, {D} .duplicate-flag-name')].every((e) => e.disabled)"
    )
    dialog.keyboard.press("Escape")
    expect(dialog.locator(D)).to_be_visible()
    abort.click()
    expect(dialog.locator(f"{D} .join-busy")).to_have_text("Aborting…")
    expect(abort).to_be_disabled()
    assert dialog.evaluate("window.cancels") == 1
    dialog.evaluate("window.release()")
    expect(dialog.locator(f"{D} .flag-error")).to_have_text("Aborted.")
    expect(dialog.locator(f"{D} .flag-error")).to_have_class("join-error flag-error join-notice")
    expect(abort).to_be_hidden()
    expect(dialog.locator(D)).to_be_visible()
    state = _state(dialog)
    assert (state["rows"], state["add"], state["create"], state["cancel"]) == ([["id", False, True]], False, False, False)
    assert dialog.evaluate("[window.made, window.answered]") == [[], 1]


def test_a_flag_of_a_file_of_the_drawing_settings_and_its_title(js_page: Page) -> None:
    """A flag of duplicates of a file of the drawing settings is made by its columns, values and name, and taken as made when the server has it; its mark's title names its columns."""
    found = js_page.evaluate(
        """async () => {
          const { createFlags } = await import("/static/js/flagdialog.js");
          const { flagTitle } = await import("/static/js/flagtexts.js");
          const asked = [];
          window.fetch = async (url, init) => {
            asked.push([url, JSON.parse(init.body)]);
            return new Response(JSON.stringify({ detail: "The same flag already exists: d" }), { status: 400 });
          };
          const refused = await createFlags([{ kind: "duplicate", columns: ["a", "b"], labels: ["x", "y"], name: "d" }]);
          return {
            asked,
            refused,
            title: flagTitle({ kind: "duplicate", columns: ["lot", "測定日"], labels: ["duplicated", "unique"] }),
          };
        }"""
    )
    assert found == {
        "asked": [["/api/flags/duplicate", {"columns": ["a", "b"], "labels": ["x", "y"], "name": "d"}]],
        "refused": [],
        "title": "Duplicates: lot, 測定日",
    }
