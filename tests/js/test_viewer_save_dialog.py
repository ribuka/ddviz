"""JS: the Viewer's dialog of a save (Issue #561): the path offered, Save and its message, the question before a replace, a path picked in the window, refusals, and Abort."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page, expect

from tests.js.test_viewer_transforms import STUB, _answer, _requests

pytestmark = pytest.mark.js

#: The path the server offers.
OFFERED = "D:\\data\\t_transformed.parquet"


@pytest.fixture
def save(viewer_js_page: Page) -> Page:
    """Open the dialog of a save, its offered path answered; its `saved` and `running` calls noted in `window.__saved` and `window.__running`."""
    page = viewer_js_page
    page.evaluate(STUB)
    page.evaluate(
        """async () => {
          const { SaveDialog } = await import("/static/save_dialog.js");
          window.__saved = [];
          window.__running = [];
          window.__dialog = new SaveDialog({
            saved: (written) => window.__saved.push(written),
            running: (on) => window.__running.push(on),
          });
          window.__dialog.open();
        }"""
    )
    assert _requests(page, 1) == [{"url": "/api/transforms/save", "method": "GET", "body": None}]
    _answer(page, 0, 200, {"path": OFFERED})
    expect(page.locator("[data-field='path']")).to_have_value(OFFERED)
    return page


def _sent(page: Page, count: int) -> dict:
    """Wait for request `count` (from 1) and return it."""
    return _requests(page, count)[count - 1]


def test_the_texts_of_the_message_and_the_question(viewer_js_page: Page) -> None:
    """`savedText` writes the rows with thousands separators; `replaceText` quotes the path."""
    found = viewer_js_page.evaluate(
        """async () => {
          const { savedText, replaceText } = await import("/static/save_dialog.js");
          return [savedText({ rows: 100000000, path: "D:/a.parquet", columns: 3 }), replaceText("D:/a.parquet")];
        }"""
    )
    assert found == ["Saved 100,000,000 rows to D:/a.parquet.", '"D:/a.parquet" exists. Replace it?']


def test_save_writes_the_path_and_closes(save: Page) -> None:
    """Enter sends the path without overwrite; while it waits, the field is off and the waiting part shows; once written the dialog closes and `saved` gets the answer."""
    page = save
    page.locator("[data-field='path']").press("Enter")
    assert _sent(page, 2) == {"url": "/api/transforms/save", "method": "POST", "body": {"path": OFFERED, "overwrite": False}}
    expect(page.locator("[data-field='path']")).to_be_disabled()
    expect(page.locator(".viewer-transform-waiting")).to_be_visible()
    _answer(page, 1, 200, {"path": OFFERED, "rows": 12, "columns": 4})
    expect(page.locator(".viewer-save-dialog")).to_be_hidden()
    assert page.evaluate("() => window.__saved") == [{"path": OFFERED, "rows": 12, "columns": 4}]
    assert page.evaluate("() => window.__running") == [True, False]


def test_a_file_that_exists_is_replaced_only_after_replace(save: Page) -> None:
    """409 ``exists`` asks before replacing; Cancel sends nothing and shows Save again; Replace sends the path with overwrite."""
    page = save
    path = "D:\\out\\a.parquet"
    page.locator("[data-field='path']").fill(path)
    page.get_by_role("button", name="Save").click()
    _answer(page, 1, 409, {"detail": "exists"})
    question = page.locator("[data-field='question']")
    expect(question).to_have_text(f'"{path}" exists. Replace it?')
    expect(page.get_by_role("button", name="Save")).to_be_hidden()
    expect(page.locator("[data-field='path']")).to_be_disabled()
    page.get_by_role("button", name="Cancel").click()
    expect(question).to_be_hidden()
    expect(page.get_by_role("button", name="Save")).to_be_enabled()
    assert page.evaluate("() => window.__requests.length") == 2
    page.get_by_role("button", name="Save").click()
    _answer(page, 2, 409, {"detail": "exists"})
    page.get_by_role("button", name="Replace").click()
    assert _sent(page, 4)["body"] == {"path": path, "overwrite": True}
    _answer(page, 3, 200, {"path": path, "rows": 1, "columns": 1})
    expect(page.locator(".viewer-save-dialog")).to_be_hidden()


def test_a_path_picked_in_the_window_is_not_asked_about_again_until_typed(save: Page) -> None:
    """Browse… asks the window from the field's path; the path picked is saved with overwrite; once typed, it is asked about again."""
    page = save
    page.evaluate(
        """() => {
          window.__asked = [];
          window.pywebview = { api: { choose_save: async (start) => { window.__asked.push(start); return "D:\\\\out\\\\b.parquet"; } } };
        }"""
    )
    page.locator("[data-action='browse']").evaluate("(button) => button.click()")
    expect(page.locator("[data-field='path']")).to_have_value("D:\\out\\b.parquet")
    assert page.evaluate("() => window.__asked") == [OFFERED]
    page.get_by_role("button", name="Save").click()
    assert _sent(page, 2)["body"] == {"path": "D:\\out\\b.parquet", "overwrite": True}
    _answer(page, 1, 400, {"detail": "Folder not found: D:\\out"})
    expect(page.locator(".viewer-transform-problem")).to_have_text("Folder not found: D:\\out")
    page.locator("[data-field='path']").press("End")
    page.locator("[data-field='path']").press("Backspace")
    page.locator("[data-field='path']").press_sequentially("t")
    page.get_by_role("button", name="Save").click()
    assert _sent(page, 3)["body"] == {"path": "D:\\out\\b.parquet", "overwrite": False}


def test_a_refusal_is_told_and_keeps_save_off_until_the_path_changes(save: Page) -> None:
    """400 shows its detail and turns Save off; a change of the path turns it on and clears the text."""
    page = save
    page.get_by_role("button", name="Save").click()
    _answer(page, 1, 400, {"detail": "Cannot overwrite a file the table reads: D:\\t.parquet"})
    problem = page.locator(".viewer-transform-problem")
    expect(problem).to_have_text("Cannot overwrite a file the table reads: D:\\t.parquet")
    expect(page.get_by_role("button", name="Save")).to_be_disabled()
    expect(page.locator(".viewer-save-dialog")).to_be_visible()
    page.locator("[data-field='path']").fill("D:\\u.parquet")
    expect(page.get_by_role("button", name="Save")).to_be_enabled()
    expect(problem).to_have_text("")


def test_abort_cancels_the_save_and_keeps_the_dialog_open(save: Page) -> None:
    """Abort sends the cancel; 409 ``cancelled`` tells ``Cancelled.`` and leaves Save on."""
    page = save
    page.get_by_role("button", name="Save").click()
    _requests(page, 2)
    page.get_by_role("button", name="Abort").click()
    assert _sent(page, 3) == {"url": "/api/transforms/cancel", "method": "POST", "body": None}
    _answer(page, 2, 204, None)
    _answer(page, 1, 409, {"detail": "cancelled"})
    expect(page.locator(".viewer-transform-problem")).to_have_text("Cancelled.")
    expect(page.get_by_role("button", name="Save")).to_be_enabled()
    expect(page.locator(".viewer-save-dialog")).to_be_visible()
