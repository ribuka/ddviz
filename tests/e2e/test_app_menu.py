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
from tests.waits import nothing_happens_within

pytestmark = pytest.mark.e2e

# 80 characters with the extension, wide ones: too long for the row at 800 px.
LONG_NAME = "W" * 72 + ".parquet"
FAKE_API = """
window.desktopCalls = [];
window.pywebview = { api: {} };
for (const name of ["new", "quit", "version", "clear_recent", "open_picked", "forget_picked"]) {
  window.pywebview.api[name] = async () => {
    window.desktopCalls.push(name);
    return name === "version" ? "9.9.9" : null;
  };
}
// The recently opened list (`window.recentEntries`, empty by default), read
// each time `Open Recent` opens and not recorded; what the window answers
// to a pick from the graph (`window.pickAnswer`, null: the dialog closed),
// and the graph's data and tabs the pick was given (`window.pickHere`).
window.pywebview.api.recent = async () => window.recentEntries ?? [];
window.pywebview.api.pick_open = async (kind, here) => {
  window.desktopCalls.push(`pick_open:${kind}`);
  window.pickHere = here;
  return window.pickAnswer ?? null;
};
window.pywebview.api.pick_recent = async (entry, here) => {
  window.desktopCalls.push(`pick_recent:${entry.paths.join("|")}`);
  window.pickHere = here;
  return window.pickAnswer ?? null;
};
// The file of the drawing settings the input opened with (`window.openedDrawFile`, null by default).
window.pywebview.api.opened_draw_file = async () => window.openedDrawFile ?? null;
// The saves of the drawing settings, with the content's settings and the
// tab's file given (`window.savedPaths`); a save writes `window.savePath`
// (`C:/graphs/graph.ddviz.json` by default) when no file is given or it is
// `Save as`, else the file given.
window.savedPaths = [];
for (const name of ["save_draw_file", "save_draw_file_as"]) {
  window.pywebview.api[name] = async (text, path) => {
    window.desktopCalls.push(name);
    window.savedPaths.push(path);
    window.savedSettings = JSON.parse(text).settings;
    const written = name === "save_draw_file" && path ? path : (window.savePath ?? "C:/graphs/graph.ddviz.json");
    return { saved: written.split("/").pop(), path: written };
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
    """Replace the window's API on the page served as the window's, and load it again so that it applies; hide the table that Load opens (`close_start_table`).

    The first page is loaded again only once it lists the input's columns
    (attached, as the caller may have hidden them). The server reads them
    once, and its `schema` progress goes to every page connected then; were
    it late enough to reach the page loaded again, it would hide the
    conversion's overlay a test shows there (Issue #781).
    """
    page.add_init_script(GEOMETRY)
    page.add_init_script(FAKE_API)
    expect(page.locator("#columns .column").first).to_be_attached()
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


def menu_item(popup: Locator, label: str) -> Locator:
    """Return the item of `popup` whose label, without its shortcut, is `label`: `Save drawing settings` is not `Save drawing settings as…`."""
    return popup.locator(".titlebar-item").filter(has_text=re.compile(f"^{re.escape(label)}(Ctrl|$)"))


def open_item(page: Page, *labels: str) -> None:
    """Click `…` and then each item of `labels`, in the menu and its submenus (`menu_item`)."""
    page.locator("#titlebar .titlebar-menu").click()
    for depth, label in enumerate(labels):
        menu_item(page.locator(".titlebar-popup").nth(depth), label).click()


# The items of `File` (Issue #759), as `popups` reads them: a shortcut follows its label.
FILE_ITEMS = [
    "New",
    "Open files…",
    "Open folder…",
    "Open Recent",
    "Save drawing settings\nCtrl+S",
    "Save drawing settings as…\nCtrl+Shift+S",
    "Save table as Parquet…",
    "Quit",
]


@pytest.mark.parametrize("desktop", [False])
def test_a_browser_page_has_no_title_bar(app_page: Page) -> None:
    """Served for a browser (`--port`), the page has no title bar."""
    expect(app_page.locator("#columns .column").first).to_be_visible()
    expect(app_page.locator("#titlebar")).to_have_count(0)
    assert app_page.title() == "ddviz"


def test_the_graphs_title_bar_shows_no_title_but_names_the_data_on_the_menu(menu_page: Page) -> None:
    """The graph's row shows no title text (its tabs take the place, Issue #765): the data's name stays in the OS window's title and in the title of `…`, and the row ends before the caption buttons at 800 px."""
    page = menu_page
    page.set_viewport_size({"width": 800, "height": 600})
    expect(page.locator("#titlebar .titlebar-title")).to_have_count(0)
    assert page.title() == f"ddviz - {LONG_NAME}"
    menu = page.locator("#titlebar .titlebar-menu")
    expect(menu).to_have_attribute("title", f"Menu - ddviz - {LONG_NAME}")
    expect(menu).to_have_attribute("aria-label", "Menu")
    tabs = page.locator("#titlebar .titlebar-tabs").bounding_box()
    box = menu.bounding_box()
    assert box["x"] + box["width"] <= tabs["x"]
    side = page.locator("#titlebar .titlebar-side").bounding_box()
    assert side["x"] + side["width"] <= 800 - BUTTONS


def test_the_page_is_first_drawn_with_the_windows_geometry(page: Page, app_page: Page) -> None:
    """Given the geometry when the document is created, the first frame drawn has the row's height, and the page does not move after (review of #173)."""
    page.add_init_script(GEOMETRY)
    page.add_init_script(FIRST_FRAME)
    page.reload()
    page.wait_for_function("window.firstFrame !== undefined")
    expect(page.locator("#columns .column").first).to_be_visible()
    nothing_happens_within(page, 1200)
    first = page.evaluate("window.firstFrame")
    now = page.evaluate(
        "[document.getElementById('titlebar').getBoundingClientRect().height,"
        " document.getElementById('app').getBoundingClientRect().top]"
    )
    assert first == [ROW, ROW]
    assert now == first


def test_without_the_geometry_the_page_shows_with_the_defaults(page: Page, app_page: Page) -> None:
    """A window that never tells the geometry gets the page drawn with the defaults after a second.

    The clock is paused: the reload of the E2E page, whose every request
    passes the test's route, can take over a second by itself.
    """
    page.clock.install(time=0)
    page.clock.pause_at(1000)
    page.reload()
    body = page.locator("body")
    page.clock.run_for(999)
    assert body.evaluate("(e) => getComputedStyle(e).visibility") == "hidden"
    page.clock.run_for(1)
    assert body.evaluate("(e) => getComputedStyle(e).visibility") == "visible"
    assert page.locator("#titlebar").evaluate("(e) => e.getBoundingClientRect().height") == 30


def test_the_menu_works_with_the_mouse(menu_page: Page) -> None:
    """`…` opens File, Edit, Data and Help; one submenu at a time; commands call the window."""
    page = menu_page
    button = page.locator("#titlebar .titlebar-menu")
    # The graph's screen names its data in the title (Issue #765).
    expect(button).to_have_attribute("title", f"Menu - ddviz - {LONG_NAME}")
    expect(button).to_have_attribute("aria-label", "Menu")
    button.click()
    assert popups(page) == [["File", "Edit", "Data", "Help"]]
    assert focused(page) == "File"
    page.locator(".titlebar-item").filter(has_text="Edit").click()
    assert popups(page) == [["File", "Edit", "Data", "Help"], ["Preferences…"]]
    page.locator(".titlebar-item").filter(has_text="Help").click()
    assert popups(page) == [["File", "Edit", "Data", "Help"], ["Version"]]
    page.locator(".titlebar-item").filter(has_text="File").click()
    # The drawing settings' saves (Issue #287, #759) are there, disabled
    # without a figure; Save table as Parquet… (Issue #634) below them.
    assert popups(page) == [["File", "Edit", "Data", "Help"], FILE_ITEMS]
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
    assert popups(page) == [["File", "Edit", "Data", "Help"], FILE_ITEMS]
    assert focused(page) == "New"
    # The drawing settings' saves are disabled without a figure: the arrows skip them.
    for label in ["Open files…", "Open folder…", "Open Recent", "Save table as Parquet…", "Quit", "New"]:
        keys.press("ArrowDown")
        assert focused(page) == label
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
    assert lines == ["This discards all tabs and returns to the Parquet file selection."]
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
    nothing_happens_within(page, 300)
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


# ---- File → Open…, Open Recent and the saves of the drawing settings (Issue #759) ----


def recent_entries(count: int) -> list[dict]:
    """Return `count` items of the recently opened list as the window answers them, the third not found."""
    return [
        {
            "kind": "folder",
            "paths": [f"\\\\server\\share\\lot{i}"],
            "recursive": i % 2 == 0,
            "opened_at": f"2026-12-{16 - i % 10:02d}T14:30:05+09:00",
            "missing": i == 2,
            "name": f"lot{i}" + (" (with subfolders)" if i % 2 == 0 else ""),
        }
        for i in range(count)
    ]


def with_recent(page: Page, entries: list[dict]) -> None:
    """Make the window answer `entries` as the recently opened list."""
    page.evaluate("(entries) => { window.recentEntries = entries; }", entries)


def test_open_recent_lists_the_newest_ten_in_a_third_level(menu_page: Page) -> None:
    """`Open Recent` opens a third level right of `File`: the ten newest items with their paths as titles, the one not found grayed, then a separator, `More…` and `Clear Recent`."""
    page = menu_page
    entries = recent_entries(12)
    with_recent(page, entries)
    open_item(page, "File", "Open Recent")
    expect(page.locator(".titlebar-popup")).to_have_count(3)
    third = page.locator(".titlebar-popup").nth(2)
    assert popups(page)[2] == [e["name"] for e in entries[:10]] + ["More…", "Clear Recent"]
    expect(third.locator("> *").nth(10)).to_have_attribute("role", "separator")
    items = third.locator(".titlebar-item")
    expect(items.nth(0)).to_have_attribute("title", "\\\\server\\share\\lot0")
    expect(items.nth(2)).to_have_class(re.compile(r"\bmissing\b"))
    expect(items.nth(2)).to_have_css("color", "rgb(160, 160, 160)")
    expect(items.nth(2)).to_be_enabled()
    assert items.nth(0).evaluate("(e) => getComputedStyle(e).color") != "rgb(160, 160, 160)"
    second, box = (page.locator(".titlebar-popup").nth(i).bounding_box() for i in (1, 2))
    assert box["x"] >= second["x"] + second["width"] - 1
    assert focused(page) == "lot0 (with subfolders)"


def test_open_recent_opens_on_the_left_without_room(menu_page: Page) -> None:
    """A third level too wide for the right of `File` opens on its left, from the window's left edge at most, as `File` does beside the menu."""
    page = menu_page
    page.set_viewport_size({"width": 800, "height": 600})
    entries = recent_entries(1)
    entries[0]["name"] = "W" * 60
    with_recent(page, entries)
    open_item(page, "File", "Open Recent")
    second, third = (page.locator(".titlebar-popup").nth(i).bounding_box() for i in (1, 2))
    assert third["x"] < second["x"]
    assert third["x"] >= 0


def test_open_recent_without_items_offers_nothing(menu_page: Page) -> None:
    """An empty list shows `No recently opened items`, `More…` and `Clear Recent`, all disabled."""
    page = menu_page
    open_item(page, "File", "Open Recent")
    third = page.locator(".titlebar-popup").nth(2)
    assert popups(page)[2] == ["No recently opened items", "More…", "Clear Recent"]
    for i in range(3):
        expect(third.locator(".titlebar-item").nth(i)).to_be_disabled()


def test_open_recent_works_with_the_keyboard(menu_page: Page) -> None:
    """→ opens the third level, ↑↓ go round its enabled items, ← and Escape close it back to `Open Recent`."""
    page = menu_page
    keys = page.keyboard
    with_recent(page, recent_entries(2))
    page.locator("#titlebar .titlebar-menu").click()
    keys.press("ArrowRight")
    assert focused(page) == "New"
    for _ in range(3):
        keys.press("ArrowDown")
    assert focused(page) == "Open Recent"
    keys.press("ArrowRight")
    expect(page.locator(".titlebar-popup")).to_have_count(3)
    assert focused(page) == "lot0 (with subfolders)"
    keys.press("ArrowUp")
    assert focused(page) == "Clear Recent"
    keys.press("ArrowUp")
    assert focused(page) == "More…"
    keys.press("ArrowLeft")
    expect(page.locator(".titlebar-popup")).to_have_count(2)
    assert focused(page) == "Open Recent"
    keys.press("ArrowRight")
    expect(page.locator(".titlebar-popup")).to_have_count(3)
    keys.press("Escape")
    expect(page.locator(".titlebar-popup")).to_have_count(2)
    assert focused(page) == "Open Recent"
    expect(page.locator(".titlebar-item").filter(has_text="Open Recent")).to_have_attribute("aria-expanded", "false")
    keys.press("Escape")
    keys.press("Escape")
    assert popups(page) == []
    assert calls(page) == []


@pytest.mark.parametrize("key", ["ArrowLeft", "Escape"])
def test_an_empty_open_recent_closes_one_level_with_the_keyboard(menu_page: Page, key: str) -> None:
    """With no item to focus, the empty third level has the focus itself: ← and Escape close it alone, back to `Open Recent`."""
    page = menu_page
    keys = page.keyboard
    page.locator("#titlebar .titlebar-menu").click()
    keys.press("ArrowRight")
    for _ in range(3):
        keys.press("ArrowDown")
    keys.press("ArrowRight")
    expect(page.locator(".titlebar-popup")).to_have_count(3)
    keys.press("ArrowDown")
    expect(page.locator(".titlebar-popup")).to_have_count(3)
    keys.press(key)
    expect(page.locator(".titlebar-popup")).to_have_count(2)
    assert focused(page) == "Open Recent"


def ask_dialog(page: Page) -> Locator:
    """Return the title bar's question."""
    return page.locator(".titlebar-dialog")


@pytest.mark.parametrize(("label", "kind"), [("Open files…", "file"), ("Open folder…", "folder")])
def test_open_from_the_graph_asks_before_leaving_it(menu_page: Page, label: str, kind: str) -> None:
    """What the window picked is asked about with the focus on Cancel and a red Discard and Open; Cancel and Esc forget it and keep the graph, Discard and Open opens it."""
    page = menu_page
    place(page, "x", "x")
    question = "This discards all tabs and opens lot42 (with subfolders)."
    page.evaluate("(text) => { window.pickAnswer = { confirm: text }; }", question)
    dialog = ask_dialog(page)

    open_item(page, "File", label)
    expect(dialog.locator("p")).to_have_text(question)
    assert dialog.get_by_role("button").all_inner_texts() == ["Discard and Open", "Cancel"]
    assert focused(page) == "Cancel"
    expect(dialog.get_by_role("button", name="Discard and Open")).to_have_class(re.compile(r"\bdanger\b"))
    dialog.get_by_role("button", name="Cancel").click()
    page.wait_for_function("window.desktopCalls.length === 2")

    open_item(page, "File", label)
    expect(dialog).to_be_visible()
    page.keyboard.press("Escape")
    page.wait_for_function("window.desktopCalls.length === 4")
    assert placed_names(page)["x"] == ["x"]

    open_item(page, "File", label)
    dialog.get_by_role("button", name="Discard and Open").click()
    page.wait_for_function("window.desktopCalls.length === 6")
    assert calls(page) == [f"pick_open:{kind}", "forget_picked"] * 2 + [f"pick_open:{kind}", "open_picked"]


def test_what_cannot_open_is_told_in_a_toast_and_the_graph_stays(menu_page: Page) -> None:
    """An error of the pick is a toast; nothing is asked, and a closed dialog does nothing at all."""
    page = menu_page
    place(page, "x", "x")
    open_item(page, "File", "Open files…")
    page.wait_for_function("window.desktopCalls.length === 1")
    expect(ask_dialog(page)).to_have_count(0)

    page.evaluate("window.pickAnswer = { error: 'No .parquet files in \"C:\\\\empty\".' }")
    open_item(page, "File", "Open folder…")
    expect(page.locator("#toasts .toast").last).to_contain_text('No .parquet files in "C:\\empty".')
    expect(ask_dialog(page)).to_have_count(0)
    assert calls(page) == ["pick_open:file", "pick_open:folder"]
    assert placed_names(page)["x"] == ["x"]


def test_an_item_of_open_recent_opens_from_the_graph(menu_page: Page) -> None:
    """An item pressed is picked with its paths, then asked about as the dialogs' picks are."""
    page = menu_page
    with_recent(page, recent_entries(3))
    page.evaluate("window.pickAnswer = { confirm: 'This discards all tabs and opens lot1.' }")
    open_item(page, "File", "Open Recent", "lot1")
    ask_dialog(page).get_by_role("button", name="Discard and Open").click()
    page.wait_for_function("window.desktopCalls.length === 2")
    assert calls(page) == ["pick_recent:\\\\server\\share\\lot1", "open_picked"]


def test_more_shows_every_item_filtered_by_name_or_path(menu_page: Page) -> None:
    """`More…` lists every item in a dialog; the box filters them; Escape, Cancel and a press outside close it; a row pressed closes it and opens the item from the graph."""
    page = menu_page
    entries = recent_entries(12)
    with_recent(page, entries)
    dialog = page.locator(".recent-dialog")

    open_item(page, "File", "Open Recent", "More…")
    expect(dialog.locator(".recent-title")).to_have_text("Recently opened")
    expect(dialog.locator(".recent-row .recent-name")).to_have_text([e["name"] for e in entries])
    expect(dialog.locator(".recent-row").nth(2)).to_have_class(re.compile(r"\bmissing\b"))
    expect(dialog.locator(".recent-filter")).to_be_focused()
    page.keyboard.type("LOT1")
    expect(dialog.locator(".recent-row:visible .recent-name")).to_have_text(["lot1", "lot10 (with subfolders)", "lot11"])
    page.keyboard.press("Escape")
    expect(dialog).to_have_count(0)

    open_item(page, "File", "Open Recent", "More…")
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_have_count(0)
    open_item(page, "File", "Open Recent", "More…")
    page.mouse.click(5, 300)
    expect(dialog).to_have_count(0)
    assert calls(page) == []

    open_item(page, "File", "Open Recent", "More…")
    dialog.locator(".recent-row").nth(11).click()
    expect(dialog).to_have_count(0)
    page.wait_for_function("window.desktopCalls.length === 1")
    assert calls(page) == ["pick_recent:\\\\server\\share\\lot11"]


def test_more_keeps_the_focus_inside_its_dialog(menu_page: Page) -> None:
    """Tab and Shift+Tab go round the box, the rows shown and Cancel, never to the page behind."""
    page = menu_page
    with_recent(page, recent_entries(2))
    open_item(page, "File", "Open Recent", "More…")
    dialog = page.locator(".recent-dialog")
    inside = "document.querySelector('.recent-dialog').contains(document.activeElement)"
    expect(dialog.locator(".recent-filter")).to_be_focused()
    page.keyboard.press("Shift+Tab")
    expect(dialog.get_by_role("button", name="Cancel")).to_be_focused()
    page.keyboard.press("Tab")
    expect(dialog.locator(".recent-filter")).to_be_focused()
    page.keyboard.type("lot1")
    seen = []
    for _ in range(3):
        page.keyboard.press("Tab")
        assert page.evaluate(inside)
        seen.append(page.evaluate("document.activeElement.textContent"))
    assert seen[0].startswith("lot1")
    assert seen[1:] == ["Cancel", ""]
    expect(dialog.locator(".recent-filter")).to_be_focused()


def test_clear_recent_asks_first(menu_page: Page) -> None:
    """`Clear Recent` asks with Cancel focused and a red Clear; only Clear calls the window."""
    page = menu_page
    with_recent(page, recent_entries(2))
    dialog = ask_dialog(page)
    open_item(page, "File", "Open Recent", "Clear Recent")
    expect(dialog.locator("p")).to_have_text("Clear the list of recently opened items?")
    assert dialog.get_by_role("button").all_inner_texts() == ["Clear", "Cancel"]
    assert focused(page) == "Cancel"
    expect(dialog.get_by_role("button", name="Clear")).to_have_class(re.compile(r"\bdanger\b"))
    dialog.get_by_role("button", name="Cancel").click()
    expect(dialog).to_have_count(0)
    assert calls(page) == []
    open_item(page, "File", "Open Recent", "Clear Recent")
    dialog.get_by_role("button", name="Clear").click()
    page.wait_for_function("window.desktopCalls.length === 1")
    assert calls(page) == ["clear_recent"]


# Records whether each Ctrl+S reached the end of the page's handlers with its
# default prevented (WebView2's own `Save page` not opening).
SAVE_KEYS_PREVENTED = """
window.saveKeysPrevented = [];
window.addEventListener("keydown", (e) => {
  if (e.ctrlKey && e.key.toLowerCase() === "s") window.saveKeysPrevented.push(e.defaultPrevented);
});
"""


def test_ctrl_s_saves_and_ctrl_shift_s_saves_as(menu_page: Page) -> None:
    """With a figure, Ctrl+S calls the window's `save_draw_file` and Ctrl+Shift+S its `save_draw_file_as`, each with the settings drawn; the toast tells the save."""
    page = menu_page
    page.evaluate(SAVE_KEYS_PREVENTED)
    place(page, "x", "x")
    place(page, "y", "y")
    page.wait_for_function("window.ddvizCanSaveDrawFile()")
    page.locator("body").click(position={"x": 5, "y": 500})
    page.keyboard.press("Control+s")
    page.wait_for_function("window.desktopCalls.length === 1")
    page.keyboard.press("Control+Shift+S")
    page.wait_for_function("window.desktopCalls.length === 2")
    assert calls(page) == ["save_draw_file", "save_draw_file_as"]
    assert page.evaluate("window.savedSettings.zones.encoding.x") == ["x"]
    expect(page.locator("#toasts .toast").last).to_contain_text("Saved the drawing settings (graph.ddviz.json)")
    assert page.evaluate("window.saveKeysPrevented") == [True, True]


def test_the_save_keys_do_nothing_without_a_figure_or_in_a_field(menu_page: Page) -> None:
    """Without a figure the keys save nothing but still keep the browser's save away; in the column search box they are left to the field."""
    page = menu_page
    page.evaluate(SAVE_KEYS_PREVENTED)
    page.locator("body").click(position={"x": 5, "y": 500})
    page.keyboard.press("Control+s")
    page.keyboard.press("Control+Shift+S")
    place(page, "x", "x")
    place(page, "y", "y")
    page.wait_for_function("window.ddvizCanSaveDrawFile()")
    page.locator(".column-search").focus()
    page.keyboard.press("Control+s")
    page.wait_for_function("window.saveKeysPrevented.length === 3")
    assert page.evaluate("window.saveKeysPrevented") == [True, True, False]
    assert calls(page) == []


def test_save_and_save_as_are_enabled_with_a_figure(menu_page: Page) -> None:
    """Both items are enabled once drawn, with their shortcuts beside them, and save through the window."""
    page = menu_page
    place(page, "x", "x")
    place(page, "y", "y")
    page.wait_for_function("window.ddvizCanSaveDrawFile()")
    open_item(page, "File")
    file_menu = page.locator(".titlebar-popup").nth(1)
    save = file_menu.locator(".titlebar-item").nth(4)
    save_as = file_menu.locator(".titlebar-item").nth(5)
    expect(save.locator(".titlebar-shortcut")).to_have_text("Ctrl+S")
    expect(save_as.locator(".titlebar-shortcut")).to_have_text("Ctrl+Shift+S")
    expect(save).to_be_enabled()
    expect(save_as).to_be_enabled()
    save_as.click()
    page.wait_for_function("window.desktopCalls.length === 1")
    open_item(page, "File", "Save drawing settings")
    page.wait_for_function("window.desktopCalls.length === 2")
    assert calls(page) == ["save_draw_file_as", "save_draw_file"]
