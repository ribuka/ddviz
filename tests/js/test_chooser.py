"""JS: the window's own pages, the chooser and the loading pages, in a page of their own (Issue #376).

The window's API is stood in for (`window.pywebview.api`), so no OS dialog
opens. Synthetic drag events do not go through the OS's drag and drop: they
check only whether the page highlights.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable, Iterator

import pytest
from playwright.sync_api import Browser, Page, Route, expect

from ddviz.desktop.pages import CHOOSER, CLOSING, LOADING
from tests.waits import nothing_happens_within

pytestmark = pytest.mark.js

ORIGIN = "http://desktop.test"
# The caption's geometry the window hands the title bar, and its API, which
# records the calls.
STUBS = """
window.ddvizCaption = [219, 33];
window.desktopCalls = [];
window.pywebview = { api: {} };
for (const name of ["choose", "forget_draw", "forget_join", "open_recent", "clear_recent", "new", "quit", "version"]) {
  window.pywebview.api[name] = async (...args) => { window.desktopCalls.push([name, ...args]); };
}
// The recently opened list the window answers, read by the chooser when it
// loads (`window.recentEntries`, empty by default) and not recorded.
window.pywebview.api.recent = async () => window.recentEntries ?? [];
"""
# Anything but ASCII and the ellipsis.
NOT_ENGLISH = re.compile(r"[^\x00-\x7f\u2026]")


@pytest.fixture
def open_page(browser: Browser) -> Iterator:
    """Return what opens one of the window's pages in a page of its own."""
    pages: list[Page] = []

    def open_html(html: str, script: str = "") -> Page:
        page = browser.new_page()
        pages.append(page)
        page.route(f"{ORIGIN}/**", lambda route: _fulfill(route, html))
        page.add_init_script(STUBS + script)
        page.goto(f"{ORIGIN}/")
        expect(page.locator("#titlebar")).to_be_visible()
        return page

    yield open_html
    for page in pages:
        page.close()


def _fulfill(route: Route, html: str) -> None:
    route.fulfill(body=html, content_type="text/html")


def _drag_enter(page: Page) -> bool:
    """Send `dragenter` with files to `#drop`; return whether it is highlighted, then end the drag."""
    return page.evaluate(
        """() => {
          const drop = document.getElementById("drop");
          const dataTransfer = new DataTransfer();
          dataTransfer.items.add(new File(["x"], "data.parquet"));
          drop.dispatchEvent(new DragEvent("dragenter", { bubbles: true, dataTransfer }));
          const highlighted = drop.classList.contains("dragging");
          document.dispatchEvent(new DragEvent("drop", { bubbles: true, dataTransfer }));
          return highlighted;
        }"""
    )


def test_the_chooser_lists_its_parts_in_order(open_page: Callable) -> None:
    """Heading, buttons, the subfolders' checkbox right below them, then the two notes; no drag and drop note, no cancel."""
    page = open_page(CHOOSER)
    children = page.evaluate(
        """() => [...document.querySelector("main").children].slice(0, 5).map((e) => [
          e.tagName, e.id, e.innerText.trim(),
        ])"""
    )
    assert children == [
        ["H1", "", "Open Parquet data"],
        ["DIV", "", "Open files…\nOpen folder…"],
        ["LABEL", "", "Include subfolders when opening a folder"],
        ["P", "", "You can select several files; they are stacked into one table."],
        ["P", "", "Opening drawing settings (.json) opens their data with the same settings."],
    ]
    assert page.evaluate("document.querySelector('main').children[1].querySelector('#file') !== null")
    assert page.evaluate("document.querySelector('main').children[2].querySelector('#recursive') !== null")
    expect(page.locator("#cancel")).to_have_count(0)
    text = page.locator("body").inner_text()
    assert "drag" not in text.lower()
    assert "ドラッグ" not in text
    assert page.locator("html").get_attribute("lang") == "en"


def test_the_buttons_still_call_the_window(open_page: Callable) -> None:
    """`Open files…` and `Open folder…` (with the checkbox) call `choose`."""
    page = open_page(CHOOSER)
    page.locator("#file").click()
    page.locator("#recursive").check()
    page.locator("#folder").click()
    page.wait_for_function("window.desktopCalls.length === 2")
    assert page.evaluate("window.desktopCalls") == [["choose", "file", False], ["choose", "folder", True]]


@pytest.mark.parametrize("join", [False, True], ids=["data", "join"])
def test_the_chooser_shows_english_alone(open_page: Callable, join: bool) -> None:
    """What the chooser shows, with the error and the message that asks for data (and its links), is English."""
    page = open_page(CHOOSER)
    page.evaluate(
        """(join) => {
          window.ddvizDropError("Drop only .parquet files.");
          window.ddvizPendingDraw(
            'Data for the drawing settings "graph.json" was not found: C:\\\\data\\\\a.parquet. Choose the data.',
            join,
          );
        }""",
        join,
    )
    expect(page.locator("#pending")).to_be_visible()
    expect(page.locator("#forget-join")).to_be_visible(visible=join)
    shown = page.locator("#drop").inner_text()
    assert "Don't use the drawing settings" in shown
    assert ("Open without the join" in shown) is join
    assert NOT_ENGLISH.findall(shown) == []
    # The cover's text is English too, though hidden until an input opens.
    assert NOT_ENGLISH.findall(page.locator("#opening").text_content()) == []


@pytest.mark.parametrize(("html", "text"), [(LOADING, "Starting…"), (CLOSING, "Closing the previous data…")], ids=["starting", "closing"]
)
def test_the_loading_pages_show_a_spinner_above_english(open_page: Callable, html: str, text: str) -> None:
    """While starting and while `New` closes the data, a turning spinner is above the English text."""
    page = open_page(html)
    main = page.locator("main")
    assert main.inner_text().strip() == text
    assert NOT_ENGLISH.findall(main.inner_text()) == []
    spinner = main.locator(".spinner")
    expect(spinner).to_be_visible()
    assert spinner.evaluate("(e) => getComputedStyle(e).animationName") != "none"
    below = main.locator("span").bounding_box()
    above = spinner.bounding_box()
    assert above["y"] + above["height"] <= below["y"]


def test_opening_covers_the_chooser_and_stops_it(open_page: Callable) -> None:
    """Before `ddvizOpening` the page works and highlights dragged files; after it, the cover with the spinner and `Opening…` is there, and nothing works or highlights."""
    page = open_page(CHOOSER)
    expect(page.locator("#opening")).to_be_hidden()
    assert _drag_enter(page)

    page.evaluate("window.ddvizOpening()")
    cover = page.locator("#opening")
    expect(cover).to_be_visible()
    expect(cover.get_by_role("status")).to_have_text("Opening…")
    spinner = cover.locator(".spinner")
    expect(spinner).to_be_visible()
    assert spinner.evaluate("(e) => getComputedStyle(e).animationName") != "none"
    assert cover.evaluate("(e) => getComputedStyle(e).backgroundColor") == "rgba(246, 246, 246, 0.8)"
    # The cover is over all of `#drop` (inside its border of 3 px), below the title bar.
    box, drop = cover.bounding_box(), page.locator("#drop").bounding_box()
    assert [box[k] for k in ("x", "y")] == [drop[k] + 3 for k in ("x", "y")]
    assert [box[k] for k in ("width", "height")] == [drop[k] - 6 for k in ("width", "height")]
    assert box["y"] >= page.locator("#titlebar").bounding_box()["height"]
    assert page.evaluate("document.querySelector('main').inert")
    # Clicks reach nothing in `main`, even through the cover: it is inert.
    cover.evaluate("(e) => { e.style.pointerEvents = 'none'; }")
    page.evaluate("window.ddvizPendingDraw('x')")
    for target in ("#file", "#folder", "#recursive", "#forget"):
        box = page.locator(target).bounding_box()
        page.mouse.click(box["x"] + box["width"] / 2, box["y"] + box["height"] / 2)
    nothing_happens_within(page, 100)
    assert page.evaluate("window.desktopCalls") == []
    assert not page.locator("#recursive").is_checked()
    assert not _drag_enter(page)


# The recently opened list as the window answers it (`_App.recent`).
RECENT = [
    {
        "kind": "folder",
        "paths": ["\\\\server\\share\\lot42"],
        "recursive": True,
        "opened_at": "2026-12-16T14:30:05+09:00",
        "missing": False,
        "name": "lot42 (with subfolders)",
    },
    {
        "kind": "files",
        "paths": ["C:\\data\\a.parquet", "C:\\data\\b.parquet", "C:\\data\\c.parquet"],
        "recursive": False,
        "opened_at": "2026-12-15T09:12:44+09:00",
        "missing": False,
        "name": "a.parquet and 2 more",
    },
    {
        "kind": "draw",
        "paths": ["C:\\work\\Lot42.ddviz.json"],
        "recursive": False,
        "opened_at": "2026-12-14T17:01:10+09:00",
        "missing": True,
        "name": "Lot42.ddviz.json",
    },
]


def _with_recent(open_page: Callable, entries: list[dict]) -> Page:
    """Open the chooser with `entries` as the recently opened list."""
    return open_page(CHOOSER, f"window.recentEntries = {json.dumps(entries)};")


def test_the_recent_list_is_below_the_notes_with_every_item(open_page: Callable) -> None:
    """Below the notes, the heading, the filter box and one row per item: its name, then its path (the first of several and how many more) and when it was last opened."""
    page = _with_recent(open_page, RECENT)
    recent = page.locator("#recent")
    expect(recent).to_be_visible()
    expect(recent.locator("h2")).to_have_text("Recently opened")
    expect(recent.locator(".recent-filter")).to_have_attribute("placeholder", "Filter by name or path")
    rows = recent.locator(".recent-row")
    expect(rows.locator(".recent-name")).to_have_text(["lot42 (with subfolders)", "a.parquet and 2 more", "Lot42.ddviz.json"])
    expect(rows.locator(".recent-path")).to_have_text(
        ["\\\\server\\share\\lot42", "C:\\data\\a.parquet and 2 more", "C:\\work\\Lot42.ddviz.json"]
    )
    expect(rows.locator(".recent-time")).to_have_text(["2026-12-16 14:30", "2026-12-15 09:12", "2026-12-14 17:01"])
    expect(rows.nth(1)).to_have_attribute("title", "C:\\data\\a.parquet\nC:\\data\\b.parquet\nC:\\data\\c.parquet")
    notes = page.locator("main > p").nth(1).bounding_box()
    assert recent.bounding_box()["y"] >= notes["y"] + notes["height"]
    assert NOT_ENGLISH.findall(page.locator("#drop").inner_text()) == []


def test_an_item_not_found_is_grayed(open_page: Callable) -> None:
    """The item marked not found is gray, the others are not."""
    page = _with_recent(open_page, RECENT)
    rows = page.locator(".recent-row")
    expect(rows.nth(2)).to_have_class(re.compile(r"\bmissing\b"))
    expect(rows.nth(2).locator(".recent-name")).to_have_css("color", "rgb(160, 160, 160)")
    expect(rows.nth(0)).not_to_have_class(re.compile(r"\bmissing\b"))
    assert rows.nth(0).locator(".recent-name").evaluate("(e) => getComputedStyle(e).color") != "rgb(160, 160, 160)"


def test_pressing_an_item_calls_the_window_and_reads_the_list_again(open_page: Callable) -> None:
    """A row pressed calls `open_recent` with its item; the list read again afterwards shows the window's new answer."""
    page = _with_recent(open_page, RECENT)
    page.evaluate(f"window.recentEntries = {json.dumps([{**RECENT[0], 'missing': True}])}")
    page.locator(".recent-row").nth(0).click()
    page.wait_for_function("window.desktopCalls.length === 1")
    assert page.evaluate("window.desktopCalls") == [["open_recent", RECENT[0]]]
    expect(page.locator(".recent-row")).to_have_count(1)
    expect(page.locator(".recent-row")).to_have_class(re.compile(r"\bmissing\b"))


@pytest.mark.parametrize(
    ("text", "names"),
    [
        ("LOT42", ["lot42 (with subfolders)", "Lot42.ddviz.json"]),
        ("b.parquet", ["a.parquet and 2 more"]),
        ("share", ["lot42 (with subfolders)"]),
        ("nothing", []),
        ("", ["lot42 (with subfolders)", "a.parquet and 2 more", "Lot42.ddviz.json"]),
    ],
    ids=["name-any-case", "a-later-path", "a-path", "none", "empty"],
)
def test_the_filter_keeps_items_by_name_or_path(open_page: Callable, text: str, names: list[str]) -> None:
    """Typing in the box keeps the items whose name or any path has the text, whatever the case, without calling the window."""
    page = _with_recent(open_page, RECENT)
    page.locator(".recent-filter").fill("x")
    page.locator(".recent-filter").fill(text)
    expect(page.locator(".recent-row:visible .recent-name")).to_have_text(names)
    assert page.evaluate("window.desktopCalls") == []


def test_without_items_the_list_is_not_shown(open_page: Callable) -> None:
    """An empty list shows neither the heading nor the box."""
    page = _with_recent(open_page, [])
    expect(page.locator("#recent")).to_be_hidden()
    assert "Recently opened" not in page.locator("#drop").inner_text()


def _menu(page: Page, *labels: str) -> None:
    """Click `…` and then each item of `labels`, in the menu and its submenus."""
    page.locator("#titlebar .titlebar-menu").click()
    for depth, label in enumerate(labels):
        page.locator(".titlebar-popup").nth(depth).locator(".titlebar-item").filter(
            has_text=re.compile(f"^{re.escape(label)}(Ctrl|$)")
        ).click()


def test_the_menus_open_items_work_as_the_choosers_own(open_page: Callable) -> None:
    """On the chooser, `File → Open files…` and `Open folder…` call `choose` as its buttons do, with the subfolders' checkbox as it is, and ask nothing."""
    page = _with_recent(open_page, RECENT)
    file_menu = page.locator(".titlebar-popup").nth(1)
    _menu(page, "File")
    expect(file_menu.locator(".titlebar-item").filter(has_text="New")).to_be_disabled()
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    _menu(page, "File", "Open files…")
    page.locator("#recursive").check()
    _menu(page, "File", "Open folder…")
    page.wait_for_function("window.desktopCalls.length === 2")
    assert page.evaluate("window.desktopCalls") == [["choose", "file", False], ["choose", "folder", True]]
    expect(page.locator(".titlebar-dialog")).to_have_count(0)


def test_the_menus_recent_items_open_as_the_list_does(open_page: Callable) -> None:
    """On the chooser, an item of `Open Recent` calls `open_recent`, and `Clear Recent`, once confirmed, empties the list shown."""
    page = _with_recent(open_page, RECENT)
    _menu(page, "File", "Open Recent", "a.parquet and 2 more")
    page.wait_for_function("window.desktopCalls.length === 1")
    assert page.evaluate("window.desktopCalls") == [["open_recent", RECENT[1]]]

    _menu(page, "File", "Open Recent", "Clear Recent")
    page.evaluate("window.recentEntries = []")
    page.locator(".titlebar-dialog").get_by_role("button", name="Clear").click()
    page.wait_for_function("window.desktopCalls.length === 2")
    assert page.evaluate("window.desktopCalls")[1] == ["clear_recent"]
    expect(page.locator("#recent")).to_be_hidden()
