"""JS: the Viewer's dialog of a join (Issue #560): Join on and off, the keys hidden by rows, the joined table loaded or picked in the window, refusals, the message shown once, the row of a join in the added columns, and Join… off in the menu."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect

from tests.js.test_viewer_transforms import (
    OPEN_LIST,
    STUB,
    _answer,
    _pick,
    _requests,
    close_with_a_list_open,
)

pytestmark = pytest.mark.js

#: The columns a transform may read and the transforms, as the server answers: ``m`` was added.
READABLE = {"columns": ["n", "lot", "m"]}
LISTED = {"transforms": [{"id": 1, "kind": "join", "columns": ["m"], "path": "D:/j", "by": "rows", "keys": []}]}
#: The joined table read.
SOURCE = {"path": "D:/joined", "rows": 1234567, "columns": [{"name": "k", "type": "i64"}, {"name": "lot", "type": "str"}]}


@pytest.fixture
def join(viewer_js_page: Page) -> Page:
    """Open the dialog of a join over the columns of `READABLE`, its `created` and `running` calls noted in `window.__created` and `window.__running`."""
    page = viewer_js_page
    page.evaluate(STUB)
    page.evaluate(
        """async () => {
          const { JoinDialog } = await import("/static/join_dialog.js");
          window.__created = [];
          window.__running = [];
          window.__dialog = new JoinDialog({
            created: (made) => window.__created.push(made),
            running: (on) => window.__running.push(on),
          });
          window.__dialog.open();
        }"""
    )
    sent = _requests(page, 2)
    assert sorted(r["url"] for r in sent) == ["/api/transforms", "/api/transforms/columns"]
    for i, request in enumerate(sent):
        _answer(page, i, 200, READABLE if request["url"] == "/api/transforms/columns" else LISTED)
    return page


def _load(page: Page, path: str = "D:/joined") -> None:
    """Type `path`, press Enter, and answer its reading with `SOURCE`."""
    page.locator("[data-field='path']").fill(path)
    page.locator("[data-field='path']").press("Enter")
    sent = _requests(page, 3)
    assert sent[-1] == {"url": "/api/transforms/join/source", "method": "POST", "body": {"path": path}}
    _answer(page, len(sent) - 1, 200, SOURCE)
    expect(page.locator("[data-field='info']")).to_have_text("1,234,567 rows, 2 columns")


def test_join_needs_the_joined_table_and_by_keys_both_columns_of_every_pair(viewer_js_page: Page) -> None:
    """`canJoin`: off before the table is loaded; by rows on; by keys on when every pair has both columns."""
    found = viewer_js_page.evaluate(
        """async () => {
          const { canJoin } = await import("/static/join_dialog.js");
          return [
            canJoin(false, "rows", []),
            canJoin(true, "rows", []),
            canJoin(true, "key", []),
            canJoin(true, "key", [["n", "k"]]),
            canJoin(true, "key", [["n", "k"], ["lot", null]]),
            canJoin(true, "key", [[null, "k"]]),
          ];
        }"""
    )
    assert found == [False, True, False, True, False, False]


def test_join_turns_on_once_loaded_and_picked_and_rows_hide_the_keys(join: Page) -> None:
    """The table's side offers only the files' columns; Join is on once loaded and both columns picked; Rows hides the keys and needs none; a changed path forgets the table read."""
    page = join
    create = page.get_by_role("button", name="Join", exact=True)
    expect(create).to_be_disabled()
    page.locator("[data-field='column']").nth(0).fill("m")
    expect(page.locator(OPEN_LIST)).to_have_count(0)
    _load(page)
    _pick(page, 0, "n", "n")
    expect(create).to_be_disabled()
    _pick(page, 1, "k", "k")
    expect(create).to_be_enabled()
    page.get_by_role("button", name="+ Add key").click()
    expect(create).to_be_disabled()
    # The new pair's field has the focus and its list open: Escape closes it.
    page.keyboard.press("Escape")
    page.get_by_role("radio", name="Rows").check()
    expect(page.locator(".viewer-join-keys")).to_be_hidden()
    expect(create).to_be_enabled()
    page.get_by_role("radio", name="Key").check()
    expect(page.locator(".viewer-join-keys")).to_be_visible()
    page.get_by_role("button", name="Remove key").nth(1).click()
    expect(create).to_be_enabled()
    page.locator("[data-field='path']").fill("D:/other")
    expect(page.locator("[data-field='info']")).to_have_text("")
    expect(create).to_be_disabled()


def test_a_path_refused_is_told_and_keeps_join_off(join: Page) -> None:
    """A refused reading tells its detail; the table is not loaded."""
    page = join
    page.locator("[data-field='path']").fill("D:/none")
    page.get_by_role("button", name="Load").click()
    _answer(page, len(_requests(page, 3)) - 1, 400, {"detail": '"D:/none" was not found.'})
    expect(page.locator(".viewer-join-dialog .viewer-transform-problem")).to_have_text('"D:/none" was not found.')
    page.get_by_role("radio", name="Rows").check()
    expect(page.get_by_role("button", name="Join", exact=True)).to_be_disabled()


def test_the_window_s_dialogs_put_the_path_picked_and_load_it(join: Page) -> None:
    """``Browse folder…`` asks the window for a folder, puts the path picked in the field and reads it."""
    page = join
    page.evaluate(
        """() => {
          window.__kinds = [];
          window.pywebview = { api: { choose_join: async (kind) => { window.__kinds.push(kind); return "D:/picked"; } } };
        }"""
    )
    page.get_by_role("button", name="Browse folder…").click()
    sent = _requests(page, 3)
    assert sent[-1]["body"] == {"path": "D:/picked"}
    expect(page.locator("[data-field='path']")).to_have_value("D:/picked")
    assert page.evaluate("() => window.__kinds") == ["folder"]


@pytest.mark.parametrize("how", ["cancel", "escape", "close"])
def test_no_list_stays_open_once_the_dialog_is_closed(join: Page, how: str) -> None:
    """Closed by Cancel, by Escape (the first closes the list, the second the dialog) or by its code with a list open, the dialog leaves no list shown (Issue #573)."""
    close_with_a_list_open(join, ".viewer-join-dialog", how)


def test_while_joining_escape_stays_abort_cancels_and_a_refusal_keeps_join_off(join: Page) -> None:
    """The fields are off and Abort sends the cancel; a 400 tells its detail and keeps Join off until a field changes; a 200 closes it and gives what the server made."""
    page = join
    _load(page)
    page.get_by_role("radio", name="Rows").check()
    create = page.get_by_role("button", name="Join", exact=True)
    create.click()
    sent = _requests(page, 4)
    assert sent[-1] == {"url": "/api/transforms/join", "method": "POST", "body": {"kind": "rows", "keys": []}}
    for field in ("[data-field='path']", "[data-field='kind']"):
        expect(page.locator(field).first).to_be_disabled()
    expect(page.get_by_role("button", name="Load")).to_be_disabled()
    page.keyboard.press("Escape")
    expect(page.locator(".viewer-join-dialog")).to_be_visible()
    page.get_by_role("button", name="Abort").click()
    assert _requests(page, 5)[4]["url"] == "/api/transforms/cancel"
    _answer(page, 4, 204, None)
    _answer(page, 3, 400, {"detail": "Row counts differ: 12 rows in the table, 6 rows in the joined table."})
    expect(page.locator(".viewer-transform-problem")).to_have_text("Row counts differ: 12 rows in the table, 6 rows in the joined table.")
    expect(create).to_be_disabled()
    page.get_by_role("radio", name="Key").check()
    _pick(page, 0, "lot", "lot")
    _pick(page, 1, "lot", "lot")
    expect(create).to_be_enabled()
    create.click()
    sent = _requests(page, 6)
    assert sent[-1]["body"] == {"kind": "key", "keys": [{"left": "lot", "right": "lot"}]}
    made = {"id": 2, "columns": ["_joined", "k"], "rows": 12, "matched": 3, "skipped": ["lot"]}
    _answer(page, len(sent) - 1, 200, made)
    expect(page.locator(".viewer-join-dialog")).to_be_hidden()
    expect(page.locator(OPEN_LIST)).to_have_count(0)
    assert page.evaluate("() => window.__created") == [made]
    assert page.evaluate("() => window.__running") == [True, False, True, False]


def test_the_message_tells_the_rows_joined_and_the_columns_not_added(viewer_js_page: Page) -> None:
    """``Joined <matched> of <rows> rows.``, with thousands separators, then the columns not added when any."""
    found = viewer_js_page.evaluate(
        """async () => {
          const { joinNoticeText } = await import("/static/join_dialog.js");
          return [
            joinNoticeText({ rows: 100000000, matched: 49999999, skipped: [] }),
            joinNoticeText({ rows: 12, matched: 4, skipped: ["s", "x"] }),
          ];
        }"""
    )
    assert found == [
        "Joined 49,999,999 of 100,000,000 rows.",
        "Joined 4 of 12 rows. Not added (same values): s, x",
    ]


def test_a_join_is_listed_with_its_path_and_keys(viewer_js_page: Page) -> None:
    """Its kind is ``Join`` and its text the joined table's path with its keys, or ``by rows``."""
    found = viewer_js_page.evaluate(
        """async () => {
          const { transformRow } = await import("/static/added_columns_dialog.js");
          const text = (transform) => {
            const row = transformRow({ id: 1, kind: "join", columns: ["_joined"], ...transform });
            return [row.querySelector(".viewer-added-kind").textContent, row.querySelector(".viewer-added-text").textContent];
          };
          return [
            text({ path: "D:/j", by: "key", keys: [{ left: "n", right: "k" }, { left: "s", right: "t" }] }),
            text({ path: "D:/j", by: "rows", keys: [] }),
          ];
        }"""
    )
    assert found == [["Join", "D:/j (by keys: n = k, s = t)"], ["Join", "D:/j (by rows)"]]


def test_join_is_off_in_the_menu_while_a_join_is_listed(viewer_js_page: Page) -> None:
    """`setOff` turns the item off with its reason as the title, and on again with null; `joinOff` gives the reason while a join is listed."""
    page = viewer_js_page
    reasons = page.evaluate(
        """async () => {
          const { mountTransformMenu } = await import("/static/transform_menu.js");
          const { joinOff } = await import("/static/join_dialog.js");
          const container = document.createElement("div");
          document.body.append(container);
          window.__menu = mountTransformMenu(container, [
            { name: "duplicate", text: "Flag duplicates…", open: () => {} },
            { name: "join", text: "Join…", open: () => {} },
          ]);
          const off = joinOff([{ kind: "expression" }, { kind: "join" }]);
          window.__menu.setOff("join", off);
          return [off, joinOff([{ kind: "expression" }])];
        }"""
    )
    assert reasons == ["Remove the current join first.", None]
    page.get_by_role("button", name="Transform").click()
    item = page.get_by_role("menuitem", name="Join…")
    expect(item).to_be_disabled()
    expect(item).to_have_attribute("title", "Remove the current join first.")
    expect(page.get_by_role("menuitem", name="Flag duplicates…")).to_be_enabled()
    page.evaluate("() => window.__menu.setOff('join', null)")
    expect(item).to_be_enabled()
    expect(item).not_to_have_attribute("title", "Remove the current join first.")
