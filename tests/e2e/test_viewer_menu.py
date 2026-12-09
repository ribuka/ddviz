"""E2E: the Viewer's menu of the ``.parquet`` association, over a fake ``window.pywebview.api``: its items, the calls and the result's text."""

from __future__ import annotations

from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Locator, Page, expect

from ddviewer.desktop.window import start_page
from ddviewer.server.app import create_app
from tests.e2e.conftest import TOKEN, served

pytestmark = pytest.mark.e2e

ASSOCIATE = "Associate .parquet files with ddviewer"
REMOVE = "Remove .parquet association"
ASSOCIATED = ".parquet files now open in ddviewer."
OTHER_CHOICE = (
    "Windows still opens them with the app chosen before. To change it, right-click a .parquet file, "
    'choose "Open with", pick ddviewer and check "Always".'
)

# The window's API as the page sees it: the state the menu reads, the
# answers of the two calls, and the calls made, in `window.fakeApi`.
FAKE_API = """(state) => {
  window.fakeApi = {
    state,
    answers: { associate: { error: null, other_choice: null }, dissociate: { error: null } },
    calls: [],
  };
  window.pywebview = { api: {
    association_state: async () => window.fakeApi.state,
    associate: async () => { window.fakeApi.calls.push("associate"); return window.fakeApi.answers.associate; },
    dissociate: async () => { window.fakeApi.calls.push("dissociate"); return window.fakeApi.answers.dissociate; },
  } };
}"""
NOT_ASSOCIATED = {"unavailable": None, "can_associate": True, "can_remove": False, "other_choice": None}


@contextmanager
def _serve(tmp_path: Path, desktop: bool) -> Generator[str]:
    """Serve a small Parquet file's page, marked for the window when `desktop`."""
    path = tmp_path / "small.parquet"
    pl.DataFrame({"n": [1, 2, 3]}).write_parquet(path)
    cache = tmp_path / "cache"
    cache.mkdir()
    with served(create_app(str(path), cache, TOKEN, 0, desktop=desktop)) as url:
        yield url


@pytest.fixture
def menu_page(page: Page, tmp_path: Path) -> Iterator[Page]:
    """Open the table's page of the window with the fake API, the association not written yet; it closes before the server stops."""
    with _serve(tmp_path, desktop=True) as url:
        page.goto(f"{url}/?token={TOKEN}")
        # The table's own buttons (its columns' menus) are there before the tests look.
        expect(page.locator(".dt-large-menu-button").first).to_be_attached()
        page.evaluate(FAKE_API, NOT_ASSOCIATED)
        yield page
        page.close()


def _open_menu(page: Page) -> None:
    """Press the menu's button and wait for its items; the state they follow arrives after (``expect`` waits for it)."""
    page.get_by_role("button", name="Menu", exact=True).click()
    expect(page.locator(".viewer-menu-list")).to_be_visible()


def _item(page: Page, name: str) -> Locator:
    """Return the menu's item named `name`."""
    return page.get_by_role("menuitem", name=name, exact=True)


def test_the_items_follow_the_state(menu_page: Page) -> None:
    """Not associated: only ``Associate…``; associated here: only ``Remove…``, read again at each opening."""
    page = menu_page
    _open_menu(page)
    expect(_item(page, ASSOCIATE)).to_be_enabled()
    expect(_item(page, REMOVE)).to_be_disabled()
    page.keyboard.press("Escape")
    expect(page.locator(".viewer-menu-list")).to_be_hidden()
    page.evaluate("() => { window.fakeApi.state = { ...window.fakeApi.state, can_associate: false, can_remove: true }; }")
    _open_menu(page)
    expect(_item(page, REMOVE)).to_be_enabled()
    expect(_item(page, ASSOCIATE)).to_be_disabled()


def test_outside_the_exe_both_items_are_off_with_the_reason(menu_page: Page) -> None:
    """In development the tooltip tells why."""
    page = menu_page
    page.evaluate(
        "() => { window.fakeApi.state = { unavailable: 'Available only in ddviewer.exe', can_associate: false, can_remove: false, other_choice: null }; }"
    )
    _open_menu(page)
    for name in (ASSOCIATE, REMOVE):
        expect(_item(page, name)).to_be_disabled()
        expect(_item(page, name)).to_have_attribute("title", "Available only in ddviewer.exe")


def test_associate_calls_the_window_once_and_tells_it(menu_page: Page) -> None:
    """The menu closes, the window is called once, and OK closes the result."""
    page = menu_page
    _open_menu(page)
    _item(page, ASSOCIATE).click()
    expect(page.locator(".viewer-menu-list")).to_be_hidden()
    dialog = page.locator(".viewer-menu-dialog")
    expect(dialog).to_have_text(f"{ASSOCIATED}OK")
    assert page.evaluate("() => window.fakeApi.calls") == ["associate"]
    dialog.get_by_role("button", name="OK").click()
    expect(dialog).to_be_hidden()


def test_enter_picks_the_focused_item(menu_page: Page) -> None:
    """Opening the menu focuses its first item that is on; Enter picks it."""
    page = menu_page
    _open_menu(page)
    expect(_item(page, ASSOCIATE)).to_be_focused()
    page.keyboard.press("Enter")
    expect(page.locator(".viewer-menu-dialog")).to_be_visible()
    assert page.evaluate("() => window.fakeApi.calls") == ["associate"]


def test_the_app_chosen_before_adds_its_steps(menu_page: Page) -> None:
    """A ``UserChoice`` of another app adds the way to pick ddviewer, on a line of its own."""
    page = menu_page
    page.evaluate("() => { window.fakeApi.answers.associate = { error: null, other_choice: 'Other.Parquet' }; }")
    _open_menu(page)
    _item(page, ASSOCIATE).click()
    message = page.locator(".viewer-menu-message")
    expect(message).to_be_visible()
    assert message.evaluate("(p) => p.textContent") == f"{ASSOCIATED}\n{OTHER_CHOICE}"


def test_remove_calls_the_window_once_and_tells_it(menu_page: Page) -> None:
    """``Remove…`` calls ``dissociate`` only; Esc closes the result."""
    page = menu_page
    page.evaluate("() => { window.fakeApi.state = { ...window.fakeApi.state, can_associate: false, can_remove: true }; }")
    _open_menu(page)
    _item(page, REMOVE).click()
    dialog = page.locator(".viewer-menu-dialog")
    expect(dialog.locator(".viewer-menu-message")).to_have_text("The .parquet association of ddviewer was removed.")
    assert page.evaluate("() => window.fakeApi.calls") == ["dissociate"]
    page.keyboard.press("Escape")
    expect(dialog).to_be_hidden()


def test_a_write_that_failed_tells_the_os_error(menu_page: Page) -> None:
    """The OS's error follows the sentence."""
    page = menu_page
    page.evaluate("() => { window.fakeApi.answers.associate = { error: '[WinError 5] Access is denied', other_choice: null }; }")
    _open_menu(page)
    _item(page, ASSOCIATE).click()
    expect(page.locator(".viewer-menu-message")).to_have_text(
        "Could not change the .parquet association: [WinError 5] Access is denied"
    )


def test_a_press_outside_closes_the_menu(menu_page: Page) -> None:
    """Nothing is called."""
    page = menu_page
    _open_menu(page)
    page.locator(".viewer-path").click()
    expect(page.locator(".viewer-menu-list")).to_be_hidden()
    assert page.evaluate("() => window.fakeApi.calls") == []


def test_a_browser_has_no_menu(page: Page, tmp_path: Path) -> None:
    """The page served for a browser (``--port``, no window mark) hides the button."""
    with _serve(tmp_path, desktop=False) as url:
        page.goto(f"{url}/?token={TOKEN}")
        expect(page.locator(".dt-large-menu-button").first).to_be_attached()
        expect(page.get_by_role("button", name="Menu", exact=True)).to_be_hidden()
        page.close()


def test_the_start_screen_has_the_same_menu(page: Page) -> None:
    """Without a dataset (the page the window shows without a server), the menu associates too."""
    page.set_content(start_page())
    page.evaluate(FAKE_API, NOT_ASSOCIATED)
    _open_menu(page)
    _item(page, ASSOCIATE).click()
    expect(page.locator(".viewer-menu-message")).to_have_text(ASSOCIATED)
    assert page.evaluate("() => window.fakeApi.calls") == ["associate"]
