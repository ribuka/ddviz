"""E2E: the Viewer's title bar and its `…` menu (Issue #577): no toolbar, the items in their order in a browser and in the window, the window's commands and the one item of the ``.parquet`` association over a fake ``window.pywebview.api``: its text, the calls and the result's text."""

from __future__ import annotations

from collections.abc import Generator, Iterator
from contextlib import contextmanager
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Locator, Page, expect

from ddviewer.server.app import create_app
from tests.e2e.conftest import TOKEN, served

pytestmark = pytest.mark.e2e

ASSOCIATE = "Open .parquet files with ddviewer by default"
DISSOCIATE = "Stop opening .parquet files with ddviewer"
ASSOCIATED = ".parquet files now open in ddviewer."
OTHER_CHOICE = (
    "Windows still opens them with the app chosen before. To change it, right-click a .parquet file, "
    'choose "Open with", pick ddviewer and check "Always".'
)
# The table page's items in a browser and in the window (`—` a separator).
BROWSER_ITEMS = ["Add column by expression…", "Flag duplicates…", "Join…", "Filter rows by expression…", "—", "Save as…"]
WINDOW_ITEMS = [
    "Open file…",
    "Open folder…",
    "Open in ddviz",
    "—",
    *BROWSER_ITEMS,
    "—",
    ASSOCIATE,
]

# The window's API as the page sees it: the state the menu reads, the
# answers of the calls, and the calls made, in `window.fakeApi`.
FAKE_API = """(state) => {
  window.fakeApi = {
    state,
    answers: { associate: { error: null, other_choice: null }, dissociate: { error: null } },
    calls: [],
  };
  const call = (name, answer) => async (...args) => { window.fakeApi.calls.push([name, ...args].join(" ")); return answer?.(); };
  window.pywebview = { api: {
    association_state: async () => window.fakeApi.state,
    associate: call("associate", () => window.fakeApi.answers.associate),
    dissociate: call("dissociate", () => window.fakeApi.answers.dissociate),
    open_new: call("open_new"),
    open_in_ddviz: call("open_in_ddviz"),
  } };
}"""
NOT_ASSOCIATED = {"unavailable": None, "associated": False, "other_choice": None}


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
    """Press the `…` button and wait for the menu; the association's state arrives after (``expect`` waits for it)."""
    page.get_by_role("button", name="Menu", exact=True).click()
    expect(page.get_by_role("menu")).to_be_visible()


def _items(page: Page) -> list[str]:
    """Return the open menu's items and separators (``—``), in their order."""
    return page.evaluate(
        """() => [...document.querySelector(".titlebar-popup").children].map((e) =>
          e.getAttribute("role") === "separator" ? "—" : e.textContent)"""
    )


def _item(page: Page, name: str) -> Locator:
    """Return the menu's item named `name`."""
    return page.get_by_role("menuitem", name=name, exact=True)


def test_a_browser_has_the_title_bar_and_the_menu_without_the_window_s_items(page: Page, tmp_path: Path) -> None:
    """``--port``: no toolbar; the row has `…` and the title; the menu has the transforms and Save as…, in their order."""
    with _serve(tmp_path, desktop=False) as url:
        page.goto(f"{url}/?token={TOKEN}")
        expect(page.locator(".dt-large-menu-button").first).to_be_attached()
        expect(page.locator(".viewer-toolbar")).to_have_count(0)
        title = page.locator("#titlebar .titlebar-title")
        expect(title).to_have_text(f"ddviewer - {tmp_path / 'small.parquet'}")
        _open_menu(page)
        assert _items(page) == BROWSER_ITEMS
        page.close()


def test_the_window_s_menu_has_every_item_in_order(menu_page: Page) -> None:
    """In the window: the window's commands, the transforms, Save as… and the association, in their order."""
    _open_menu(menu_page)
    expect(_item(menu_page, ASSOCIATE)).to_be_enabled()
    assert _items(menu_page) == WINDOW_ITEMS


@pytest.mark.parametrize(
    ("name", "call"),
    [("Open file…", "open_new file"), ("Open folder…", "open_new folder"), ("Open in ddviz", "open_in_ddviz")],
)
def test_the_window_s_commands_call_the_window(menu_page: Page, name: str, call: str) -> None:
    """Each command calls the window once and closes the menu."""
    page = menu_page
    _open_menu(page)
    _item(page, name).click()
    expect(page.get_by_role("menu")).to_have_count(0)
    page.wait_for_function("() => window.fakeApi.calls.length > 0")
    assert page.evaluate("() => window.fakeApi.calls") == [call]


def test_the_association_s_item_follows_the_state(menu_page: Page) -> None:
    """Not associated: the item associates; associated: it removes, read again at each opening."""
    page = menu_page
    _open_menu(page)
    expect(_item(page, ASSOCIATE)).to_be_enabled()
    expect(_item(page, DISSOCIATE)).to_have_count(0)
    page.keyboard.press("Escape")
    expect(page.get_by_role("menu")).to_have_count(0)
    page.evaluate("() => { window.fakeApi.state = { ...window.fakeApi.state, associated: true }; }")
    _open_menu(page)
    expect(_item(page, DISSOCIATE)).to_be_enabled()
    expect(_item(page, ASSOCIATE)).to_have_count(0)


def test_outside_the_exe_the_item_is_off_with_the_reason(menu_page: Page) -> None:
    """In development the tooltip tells why."""
    page = menu_page
    page.evaluate(
        "() => { window.fakeApi.state = { unavailable: 'Available only in ddviewer.exe', associated: false, other_choice: null }; }"
    )
    _open_menu(page)
    expect(_item(page, ASSOCIATE)).to_be_disabled()
    expect(_item(page, ASSOCIATE)).to_have_attribute("title", "Available only in ddviewer.exe")


def test_associate_calls_the_window_once_and_tells_it(menu_page: Page) -> None:
    """The menu closes, the window is called once, and OK closes the result."""
    page = menu_page
    _open_menu(page)
    _item(page, ASSOCIATE).click()
    expect(page.get_by_role("menu")).to_have_count(0)
    dialog = page.locator(".viewer-menu-dialog")
    expect(dialog).to_have_text(f"{ASSOCIATED}OK")
    assert page.evaluate("() => window.fakeApi.calls") == ["associate"]
    dialog.get_by_role("button", name="OK").click()
    expect(dialog).to_be_hidden()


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
    """Associated, the item calls ``dissociate`` only; Esc closes the result."""
    page = menu_page
    page.evaluate("() => { window.fakeApi.state = { ...window.fakeApi.state, associated: true }; }")
    _open_menu(page)
    _item(page, DISSOCIATE).click()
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
    page.locator(".titlebar-title").click()
    expect(page.get_by_role("menu")).to_have_count(0)
    assert page.evaluate("() => window.fakeApi.calls") == []
