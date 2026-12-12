"""E2E: the desktop window's title bar and its app menu (Issue #125).

The server is started as the window starts it (`desktop=True`), and init
scripts stand in for the window: one gives the caption's geometry as the
window does when a document is created (`ddviz.desktop.titlebar.geometry_script`),
another replaces pywebview's JS API and records the commands the menu calls.
This checks the page alone: not pywebview's calls into the window, nor where
the OS draws its caption buttons beside the row.
"""

from __future__ import annotations

import json
import re
import shutil
from pathlib import Path

import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.conftest import close_start_table
from tests.e2e.test_join_dialog import join_dialog, pick, run_join
from tests.e2e.test_kept_ranges import X_ZOOM, Y_ZOOM, settle, shown, zoom
from tests.e2e.test_scatter import place, placed_names, watch_errors

pytestmark = pytest.mark.e2e

# 80 characters with the extension, wide ones: too long for the row at 800 px.
LONG_NAME = "W" * 72 + ".parquet"
FAKE_API = """
window.desktopCalls = [];
window.pywebview = { api: {} };
for (const name of ["new", "quit", "version"]) {
  window.pywebview.api[name] = async () => {
    window.desktopCalls.push(name);
    return name === "version" ? "9.9.9" : null;
  };
}
// The join dialog's OS dialog answers `window.joinChosen`.
window.pywebview.api.choose_join = async (kind) => {
  window.desktopCalls.push(`choose_join:${kind}`);
  return window.joinChosen ?? null;
};
"""
# The caption's geometry in physical pixels, as the window measured it at
# 150 % (Issue #172); Chromium here has a devicePixelRatio of 1.
BUTTONS, ROW = 219, 33
GEOMETRY = f"window.ddvizCaption = [{BUTTONS}, {ROW}];"
# Records the row's height and the top of the page below it at the first
# frame the page is drawn (not hidden by titlebar.css).
FIRST_FRAME = """
const look = () => {
  const app = document.getElementById("app");
  const bar = document.getElementById("titlebar");
  if (app && bar && getComputedStyle(document.body).visibility === "visible") {
    window.firstFrame = [bar.getBoundingClientRect().height, app.getBoundingClientRect().top];
  } else {
    requestAnimationFrame(look);
  }
};
requestAnimationFrame(look);
"""


@pytest.fixture
def desktop() -> bool:
    """Serve the page as the desktop window does."""
    return True


@pytest.fixture
def scatter_path(scatter_path: Path) -> Path:
    """Give the input a name too long for the title bar."""
    assert len(LONG_NAME) == 80
    return Path(shutil.copy(scatter_path, scatter_path.with_name(LONG_NAME)))


def in_window(page: Page) -> None:
    """Replace the window's API on the page served as the window's, and load it again so that it applies; hide the table that Load opens (`close_start_table`)."""
    page.add_init_script(GEOMETRY)
    page.add_init_script(FAKE_API)
    page.reload()
    expect(page.locator("#titlebar")).to_be_visible()
    close_start_table(page)


@pytest.fixture
def menu_page(page: Page, app_page: Page) -> Page:
    """Return the page with the window's API replaced, loaded again so that it applies."""
    in_window(page)
    return page


def calls(page: Page) -> list[str]:
    """Return the window's commands the menu called, in order."""
    return page.evaluate("window.desktopCalls")


def popups(page: Page) -> list[list[str]]:
    """Return the items of the open menu and submenu."""
    return [
        popup.locator(".titlebar-item").all_inner_texts()
        for popup in page.locator(".titlebar-popup").all()
    ]


def focused(page: Page) -> str:
    """Return the text of the focused element."""
    return page.evaluate("document.activeElement.textContent")


def open_item(page: Page, *labels: str) -> None:
    """Click `…` and then each item of `labels`, in the menu and its submenu."""
    page.locator("#titlebar .titlebar-menu").click()
    for label in labels:
        page.locator(".titlebar-popup .titlebar-item").filter(has_text=label).click()


@pytest.mark.parametrize("desktop", [False])
def test_a_browser_page_has_no_title_bar(app_page: Page) -> None:
    """Served for a browser (`--port`), the page has no title bar."""
    expect(app_page.locator("#columns .column").first).to_be_visible()
    expect(app_page.locator("#titlebar")).to_have_count(0)
    assert app_page.title() == "ddviz"


def test_the_title_bar_shows_the_title_and_leaves_the_buttons_room(menu_page: Page) -> None:
    """The row shows `…` and the window's title, cut short before the caption buttons at 800 px."""
    page = menu_page
    page.set_viewport_size({"width": 800, "height": 600})
    title = page.locator("#titlebar .titlebar-title")
    expect(title).to_have_text(f"ddviz - {LONG_NAME}")
    assert page.title() == f"ddviz - {LONG_NAME}"
    menu = page.locator("#titlebar .titlebar-menu").bounding_box()
    box = title.bounding_box()
    assert menu["x"] + menu["width"] <= box["x"]
    assert box["x"] + box["width"] <= 800 - BUTTONS
    assert title.evaluate("(e) => e.scrollWidth > e.clientWidth")
    assert title.evaluate("(e) => getComputedStyle(e).textOverflow") == "ellipsis"


def test_the_page_is_first_drawn_with_the_windows_geometry(page: Page, app_page: Page) -> None:
    """Given the geometry when the document is created, the first frame drawn has the row's height, and the page does not move after (review of #173)."""
    page.add_init_script(GEOMETRY)
    page.add_init_script(FIRST_FRAME)
    page.reload()
    page.wait_for_function("window.firstFrame !== undefined")
    expect(page.locator("#columns .column").first).to_be_visible()
    page.wait_for_timeout(1200)
    first = page.evaluate("window.firstFrame")
    now = page.evaluate(
        "[document.getElementById('titlebar').getBoundingClientRect().height,"
        " document.getElementById('app').getBoundingClientRect().top]"
    )
    assert first == [ROW, ROW]
    assert now == first


def test_without_the_geometry_the_page_shows_with_the_defaults(page: Page, app_page: Page) -> None:
    """A window that never tells the geometry gets the page drawn with the defaults after a second."""
    page.reload()
    body = page.locator("body")
    assert body.evaluate("(e) => getComputedStyle(e).visibility") == "hidden"
    page.wait_for_function("getComputedStyle(document.body).visibility === 'visible'")
    assert page.locator("#titlebar").evaluate("(e) => e.getBoundingClientRect().height") == 30


def test_the_menu_works_with_the_mouse(menu_page: Page) -> None:
    """`…` opens File, Edit, Data and Help; one submenu at a time; commands call the window."""
    page = menu_page
    button = page.locator("#titlebar .titlebar-menu")
    expect(button).to_have_attribute("title", "Menu")
    expect(button).to_have_attribute("aria-label", "Menu")
    button.click()
    assert popups(page) == [["File", "Edit", "Data", "Help"]]
    assert focused(page) == "File"
    page.locator(".titlebar-item").filter(has_text="Edit").click()
    assert popups(page) == [["File", "Edit", "Data", "Help"], ["Preferences…"]]
    page.locator(".titlebar-item").filter(has_text="Help").click()
    assert popups(page) == [["File", "Edit", "Data", "Help"], ["Version"]]
    page.locator(".titlebar-item").filter(has_text="File").click()
    # Save drawing settings… (Issue #287) is there, disabled without a figure;
    # Save table as Parquet… (Issue #634) below it.
    assert popups(page) == [["File", "Edit", "Data", "Help"], ["New", "Save drawing settings…", "Save table as Parquet…", "Quit"]]
    # The submenu opens on the right of the menu.
    menu, submenu = (p.bounding_box() for p in page.locator(".titlebar-popup").all())
    assert submenu["x"] >= menu["x"] + menu["width"] - 1

    page.mouse.click(400, 400)
    assert popups(page) == []
    button.click()
    button.click()
    assert popups(page) == []

    open_item(page, "File", "Quit")
    assert popups(page) == []
    open_item(page, "Help", "Version")
    dialog = page.locator(".titlebar-dialog")
    expect(dialog).to_contain_text("ddviz 9.9.9")
    dialog.get_by_role("button", name="OK").click()
    expect(dialog).to_have_count(0)
    assert calls(page) == ["quit", "version"]


def test_the_menu_works_with_the_keyboard(menu_page: Page) -> None:
    """Tab reaches `…`; arrows, Enter, Space and Esc move through the menu and run commands."""
    page = menu_page
    keys = page.keyboard
    page.locator("body").focus()
    keys.press("Tab")
    assert page.evaluate("document.activeElement.classList.contains('titlebar-menu')")
    keys.press("Enter")
    assert focused(page) == "File"
    keys.press("ArrowDown")
    assert focused(page) == "Edit"
    keys.press("ArrowDown")
    assert focused(page) == "Data"
    keys.press("ArrowDown")
    assert focused(page) == "Help"
    keys.press("ArrowRight")
    assert popups(page) == [["File", "Edit", "Data", "Help"], ["Version"]]
    assert focused(page) == "Version"
    keys.press("ArrowLeft")
    assert popups(page) == [["File", "Edit", "Data", "Help"]]
    assert focused(page) == "Help"
    keys.press("ArrowUp")
    keys.press("ArrowUp")
    keys.press("ArrowUp")
    keys.press("Space")
    assert popups(page) == [["File", "Edit", "Data", "Help"], ["New", "Save drawing settings…", "Save table as Parquet…", "Quit"]]
    assert focused(page) == "New"
    # Save drawing settings… is disabled without a figure: the arrows skip it.
    keys.press("ArrowDown")
    assert focused(page) == "Save table as Parquet…"
    keys.press("ArrowDown")
    assert focused(page) == "Quit"
    keys.press("ArrowDown")
    assert focused(page) == "New"
    keys.press("Escape")
    assert popups(page) == [["File", "Edit", "Data", "Help"]]
    assert focused(page) == "File"
    keys.press("Escape")
    assert popups(page) == []
    assert focused(page) == "…"

    keys.press("Space")
    keys.press("ArrowUp")
    assert focused(page) == "Help"
    keys.press("Enter")
    keys.press("Enter")
    expect(page.locator(".titlebar-dialog")).to_contain_text("ddviz 9.9.9")
    expect(page.locator(".titlebar-dialog").get_by_role("button", name="OK")).not_to_have_class(
        re.compile(r"\bdanger\b")
    )
    keys.press("Escape")
    expect(page.locator(".titlebar-dialog")).to_have_count(0)
    assert popups(page) == []
    assert calls(page) == ["version"]


def test_new_asks_first_and_keeps_the_graph_when_cancelled(menu_page: Page) -> None:
    """`New` asks in two lines with the focus on Cancel and a red Discard and Start Over.

    Cancel and Esc keep the columns, filter and ranges; Discard and Start Over calls the window.
    """
    page = menu_page
    place(page, "x", "x")
    place(page, "y", "y")
    page.locator("#columns .column").filter(
        has=page.get_by_text("label", exact=True)
    ).drag_to(page.locator("#filters"))
    expect(page.locator(".filter-card")).to_have_count(1)
    zoom(page, {"xaxis.range": X_ZOOM, "yaxis.range": Y_ZOOM})
    before = (placed_names(page), shown(page, "xaxis"), shown(page, "yaxis"))
    dialog = page.locator(".titlebar-dialog")

    open_item(page, "File", "New")
    lines = dialog.locator("p").inner_text().split("\n")
    assert lines == [
        (
            "This discards the current graph settings and filters"
            " and returns to the Parquet file selection."
        ),
    ]
    assert dialog.get_by_role("button").all_inner_texts() == ["Discard and Start Over", "Cancel"]
    assert focused(page) == "Cancel"
    discard = dialog.get_by_role("button", name="Discard and Start Over")
    cancel = dialog.get_by_role("button", name="Cancel")
    expect(discard).to_have_class(re.compile(r"\bdanger\b"))
    expect(discard).to_have_css("background-color", "rgb(204, 0, 0)")
    expect(discard).to_have_css("color", "rgb(255, 255, 255)")
    expect(cancel).not_to_have_class(re.compile(r"\bdanger\b"))
    cancel.click()
    expect(dialog).to_have_count(0)

    open_item(page, "File", "New")
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)
    assert calls(page) == []
    assert (placed_names(page), shown(page, "xaxis"), shown(page, "yaxis")) == before
    expect(page.locator(".filter-card")).to_have_count(1)

    open_item(page, "File", "New")
    dialog.get_by_role("button", name="Discard and Start Over").click()
    expect(dialog).to_have_count(0)
    page.wait_for_function("window.desktopCalls.length === 1")
    assert calls(page) == ["new"]


EXCLUDE = "Exclude flagged rows from auto range"


def data_item(page: Page, label: str = "Join…") -> Locator:
    """Open `…` → `Data` and return its item `label` (`Join…`, `Flag by expression…`, `Flag duplicates…` or `EXCLUDE`)."""
    page.locator("#titlebar .titlebar-menu").click()
    page.locator(".titlebar-popup .titlebar-item").filter(has_text="Data").click()
    submenu = page.locator(".titlebar-popup").nth(1)
    items = submenu.locator(".titlebar-item")
    expect(items).to_have_text(
        [
            re.compile("^Join…"),
            re.compile("^Flag by expression…"),
            re.compile("^Flag duplicates…"),
            re.compile(f"{EXCLUDE}$"),
        ]
    )
    # The check item comes after a separator.
    expect(submenu.locator("> *").nth(3)).to_have_attribute("role", "separator")
    return items.filter(has_text=label)


def test_data_join_opens_the_dialog_until_the_join(menu_page: Page, join_paths: list[Path]) -> None:
    """`Data → Join…` (Ctrl+J beside it) opens the dialog before the join and is disabled after (Issue #344)."""
    page = menu_page
    page.wait_for_function("window.ddvizCanJoin()")
    item = data_item(page)
    expect(item).to_contain_text("Join…")
    expect(item.locator(".titlebar-shortcut")).to_have_text("Ctrl+J")
    expect(item).to_be_enabled()
    item.click()
    dialog = join_dialog(page)
    expect(dialog).to_be_visible()
    assert popups(page) == []

    # The window's dialog has no field of the paths: its OS dialog gives them.
    expect(dialog.locator(".join-paths")).to_have_count(0)
    page.evaluate("(chosen) => { window.joinChosen = chosen; }", [str(join_paths[0].parent)])
    dialog.get_by_role("button", name="Folder…").click()
    expect(dialog.locator(".join-source-result")).to_have_text("2 files, 1,500 rows, 5 columns")
    pick(page, 0, 0, "lab", "label")
    run_join(page)

    item = data_item(page)
    expect(item).to_be_disabled()
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    assert popups(page) == []
    assert calls(page) == ["choose_join:folder"]


def test_the_join_dialogs_buttons_read_what_the_os_dialog_chose(
    menu_page: Page, join_paths: list[Path]
) -> None:
    """`Files…` and `Folder…` call the window's `choose_join`, list the paths it returns and read them; the subfolders' check reads them again at once; a closed dialog changes nothing (Issue #344, #451)."""
    page = menu_page
    page.wait_for_function("window.ddvizCanJoin()")
    page.keyboard.press("Control+j")
    dialog = join_dialog(page)
    expect(dialog.locator(".join-paths")).to_have_count(0)
    listed = dialog.locator(".join-paths-list")
    result = dialog.locator(".join-source-result")
    files = dialog.get_by_role("button", name="Files…")
    folder = dialog.get_by_role("button", name="Folder…")
    reads: list[str] = []
    page.on("request", lambda r: reads.append(r.post_data) if r.url.endswith("/api/join/source") else None)

    files.click()
    page.wait_for_function("window.desktopCalls.length === 1")
    folder.click()
    page.wait_for_function("window.desktopCalls.length === 2")
    expect(listed).to_have_text("None selected")
    expect(result).to_have_text("")

    page.evaluate("(chosen) => { window.joinChosen = chosen; }", [str(p) for p in join_paths])
    files.click()
    expect(listed.locator(".join-path")).to_have_text([str(p) for p in join_paths])
    expect(result).to_have_text("2 files, 1,500 rows, 5 columns")

    # The check reads the paths listed again at once, without `読む`.
    with page.expect_response("**/api/join/source"):
        dialog.locator(".join-recursive").check()
    expect(result).to_have_text("2 files, 1,500 rows, 5 columns")

    page.evaluate("(chosen) => { window.joinChosen = chosen; }", [str(join_paths[0].parent)])
    folder.click()
    expect(listed.locator(".join-path")).to_have_text([str(join_paths[0].parent)])
    expect(result).to_have_text("2 files, 1,500 rows, 5 columns")

    page.evaluate("window.joinChosen = null")
    files.click()
    page.wait_for_function("window.desktopCalls.length === 5")
    expect(listed.locator(".join-path")).to_have_text([str(join_paths[0].parent)])
    expect(result).to_have_text("2 files, 1,500 rows, 5 columns")
    assert calls(page) == [
        "choose_join:files",
        "choose_join:folder",
        "choose_join:files",
        "choose_join:folder",
        "choose_join:files",
    ]
    assert [json.loads(r) for r in reads] == [
        {"paths": [str(p) for p in join_paths], "recursive": False},
        {"paths": [str(p) for p in join_paths], "recursive": True},
        {"paths": [str(join_paths[0].parent)], "recursive": True},
    ]


def test_data_flag_by_expression_opens_its_dialog(menu_page: Page) -> None:
    """`Data → Flag by expression…` (Ctrl+Shift+J beside it) opens its dialog, and is disabled while a dialog is open (Issue #404)."""
    page = menu_page
    page.wait_for_function("window.ddvizCanFlagExpression()")
    item = data_item(page, "Flag by expression…")
    expect(item.locator(".titlebar-shortcut")).to_have_text("Ctrl+Shift+J")
    expect(item).to_be_enabled()
    item.click()
    dialog = page.locator("#flag-expression")
    expect(dialog).to_be_visible()
    assert popups(page) == []
    assert not page.evaluate("window.ddvizCanFlagExpression()")
    page.keyboard.press("Escape")
    expect(dialog).not_to_be_visible()
    assert calls(page) == []


def test_data_flag_duplicates_opens_its_dialog(menu_page: Page) -> None:
    """`Data → Flag duplicates…` (no shortcut) opens its dialog with an empty row, and is disabled while a dialog is open (Issue #538)."""
    page = menu_page
    page.wait_for_function("window.ddvizCanFlagDuplicates()")
    item = data_item(page, "Flag duplicates…")
    expect(item.locator(".titlebar-shortcut")).to_have_count(0)
    expect(item).to_be_enabled()
    item.click()
    dialog = page.locator("#duplicate-flag")
    expect(dialog).to_be_visible()
    expect(dialog.locator(".join-key-input")).to_have_value("")
    assert popups(page) == []
    assert not page.evaluate("window.ddvizCanFlagDuplicates()")
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    expect(dialog).not_to_be_visible()
    assert calls(page) == []


def aggregations(page: Page) -> list[str]:
    """Collect the paths of the aggregations the page asks for from now on."""
    sent: list[str] = []
    page.on("request", lambda r: sent.append(r.url) if re.search(r"/api/(plot|view|overview)\b", r.url) else None)
    return sent


def switch_exclusion(page: Page, checked: bool) -> None:
    """Check that `Data → EXCLUDE` shows `checked`, then click it."""
    item = data_item(page, EXCLUDE)
    expect(item).to_be_enabled()
    expect(item).to_have_attribute("role", "menuitemcheckbox")
    expect(item).to_have_attribute("aria-checked", str(checked).lower())
    expect(item.locator(".titlebar-check")).to_have_text("✓" if checked else "")
    item.click()
    assert popups(page) == []
    assert page.evaluate("window.ddvizRangeExclude()") is not checked


def test_data_switches_the_rows_left_out_of_the_automatic_ranges(menu_page: Page) -> None:
    """`Data → Exclude flagged rows from auto range` is checked by default; without the flag it asks for nothing; with it, off spans every row and on the others again, but the lock and an axis set by hand keep their ranges (Issue #493)."""
    # Imported here: its helpers import this module (test_undo).
    from tests.e2e.test_range_exclusion import exclude_from_the_table

    page = menu_page
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    whole = shown(page, "yaxis")
    sent = aggregations(page)
    switch_exclusion(page, True)
    switch_exclusion(page, False)
    page.wait_for_timeout(300)
    assert sent == []
    assert shown(page, "yaxis") == pytest.approx(whole)

    # The points of y 1.5 and more left out.
    x = shown(page, "xaxis")
    inset = (x[1] - x[0]) * 0.01
    assert exclude_from_the_table(page, ((x[0] + inset, 1.5), (x[1] - inset, whole[1] - 0.01))) > 0
    narrowed = shown(page, "yaxis")
    assert narrowed[1] < whole[1]
    with page.expect_request(re.compile(r"/api/overview\b")):
        switch_exclusion(page, True)
    settle(page)
    assert shown(page, "yaxis") == pytest.approx(whole)
    switch_exclusion(page, False)
    settle(page)
    assert shown(page, "yaxis") == pytest.approx(narrowed)

    # Under the lock the ranges stay.
    page.locator("#axis-freeze").click()
    switch_exclusion(page, True)
    settle(page)
    assert shown(page, "yaxis") == pytest.approx(narrowed)
    switch_exclusion(page, False)
    settle(page)
    page.locator("#axis-freeze").click()
    settle(page)
    assert shown(page, "yaxis") == pytest.approx(narrowed)

    # An x set by hand keeps its range; y spans every row.
    zoom(page, {"xaxis.range": X_ZOOM})
    switch_exclusion(page, True)
    settle(page)
    assert shown(page, "xaxis") == pytest.approx(X_ZOOM)
    assert shown(page, "yaxis") == pytest.approx(whole)
    assert errors == []
