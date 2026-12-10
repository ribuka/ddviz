"""JS: the Viewer's title bar (Issue #577): its `…` menu (the keys, the items off while a transform runs or for a reason, the window's items only in the window, the start screen's items, the item of the .parquet association), the title shortened to fit, the right-click menu of a column, and the lines the index adds to an added column."""

from __future__ import annotations

from collections.abc import Iterator

import pytest
from playwright.sync_api import Browser, Page, Route, expect

from ddviewer.desktop.window import start_page

pytestmark = pytest.mark.js

ASSOCIATE = "Open .parquet files with ddviewer by default"
DISSOCIATE = "Stop opening .parquet files with ddviewer"

# Mounts the `…` menu in a row like the page's, with `items` (made from
# `window.__items(window.__opened)`) and `desktop`; the handle is
# `window.__menu`.
MOUNT = """async ([desktop, title]) => {
  const { mountAppMenu } = await import("/static/app_menu.js");
  document.title = title;
  const bar = document.createElement("header");
  bar.id = "titlebar";
  bar.innerHTML = '<button type="button" class="titlebar-menu" aria-label="Menu">…</button><span class="titlebar-title"></span>';
  bar.style.cssText = "display:flex;width:400px;font:12px sans-serif";
  bar.querySelector(".titlebar-title").style.cssText = "flex:1;min-width:0;overflow:hidden;white-space:nowrap";
  document.body.append(bar);
  window.__opened = [];
  const item = (name, text, more = {}) => ({ name, text, open: () => window.__opened.push(name), ...more });
  window.__menu = mountAppMenu(bar, [
    item("open-file", "Open file…", { windowOnly: true }),
    "separator",
    item("a", "First…", { runs: true }),
    item("b", "Second…", { runs: true }),
    "separator",
    item("c", "Third…"),
    "separator",
    item("window", "Window only", { windowOnly: true }),
  ], desktop);
}"""


def _mount(page: Page, desktop: bool = True, title: str = "ddviewer - C:\\data\\t.parquet") -> None:
    """Mount the `…` menu of `MOUNT` on the Viewer's blank page."""
    page.evaluate(MOUNT, [desktop, title])


def _items(page: Page) -> list[str]:
    """Return the open menu's items and separators (``—``), in their order."""
    return page.evaluate(
        """() => [...document.querySelector(".titlebar-popup").children].map((e) =>
          e.getAttribute("role") === "separator" ? "—" : e.textContent)"""
    )


def test_opening_focuses_the_first_item_escape_and_a_press_outside_close(viewer_js_page: Page) -> None:
    """The first item on takes the focus; Escape closes and gives the focus back to `…`; a press outside closes; Enter picks."""
    page = viewer_js_page
    _mount(page)
    button = page.get_by_role("button", name="Menu")
    button.click()
    expect(page.get_by_role("menuitem", name="Open file…")).to_be_focused()
    expect(button).to_have_attribute("aria-expanded", "true")
    page.keyboard.press("Escape")
    expect(page.get_by_role("menu")).to_have_count(0)
    expect(button).to_be_focused()
    expect(button).to_have_attribute("aria-expanded", "false")
    button.click()
    page.mouse.click(300, 300)
    expect(page.get_by_role("menu")).to_have_count(0)
    button.click()
    page.get_by_role("menuitem", name="Second…").press("Enter")
    expect(page.get_by_role("menu")).to_have_count(0)
    assert page.evaluate("() => window.__opened") == ["b"]


def test_the_menu_s_items_are_off_while_a_transform_runs(viewer_js_page: Page) -> None:
    """While running, the items that run a transform or a save are off, the others on; the open menu follows."""
    page = viewer_js_page
    _mount(page)
    page.evaluate("() => window.__menu.setRunning(true)")
    page.get_by_role("button", name="Menu").click()
    expect(page.get_by_role("menuitem", name="First…")).to_be_disabled()
    expect(page.get_by_role("menuitem", name="Second…")).to_be_disabled()
    expect(page.get_by_role("menuitem", name="Third…")).to_be_enabled()
    page.evaluate("() => window.__menu.setRunning(false)")
    expect(page.get_by_role("menuitem", name="First…")).to_be_enabled()


def test_join_is_off_in_the_menu_while_a_join_is_listed(viewer_js_page: Page) -> None:
    """`setOff` turns the item off with its reason as the title, and on again with null; `joinOff` gives the reason while a join is listed."""
    page = viewer_js_page
    _mount(page)
    reasons = page.evaluate(
        """async () => {
          const { joinOff } = await import("/static/join_dialog.js");
          const off = joinOff([{ kind: "expression" }, { kind: "join" }]);
          window.__menu.setOff("b", off);
          return [off, joinOff([{ kind: "expression" }])];
        }"""
    )
    assert reasons == ["Remove the current join first.", None]
    page.get_by_role("button", name="Menu").click()
    item = page.get_by_role("menuitem", name="Second…")
    expect(item).to_be_disabled()
    expect(item).to_have_attribute("title", "Remove the current join first.")
    expect(page.get_by_role("menuitem", name="First…")).to_be_enabled()
    page.evaluate("() => window.__menu.setOff('b', null)")
    expect(item).to_be_enabled()
    expect(item).not_to_have_attribute("title", "Remove the current join first.")


@pytest.mark.parametrize(
    ("desktop", "items"),
    [
        (True, ["Open file…", "—", "First…", "Second…", "—", "Third…", "—", "Window only"]),
        (False, ["First…", "Second…", "—", "Third…"]),
    ],
    ids=["window", "browser"],
)
def test_the_window_s_items_show_only_in_the_window(viewer_js_page: Page, desktop: bool, items: list[str]) -> None:
    """Outside the window its items are left out, with the separators that would then stand at an end."""
    page = viewer_js_page
    _mount(page, desktop)
    page.get_by_role("button", name="Menu").click()
    assert _items(page) == items


def test_separators_never_stand_at_an_end_or_twice(viewer_js_page: Page) -> None:
    """`shownItems` drops a separator first, last, or after another, once items are left out."""
    found = viewer_js_page.evaluate(
        """async () => {
          const { shownItems } = await import("/static/app_menu.js");
          const w = { name: "w", windowOnly: true };
          const a = { name: "a" };
          const names = (items) => items.map((item) => item === "separator" ? "—" : item.name);
          return [
            names(shownItems(["separator", w, "separator", "separator", a, "separator", w], false)),
            names(shownItems(["separator", w, "separator", "separator", a, "separator", w], true)),
            names(shownItems([], false)),
          ];
        }"""
    )
    assert found == [["a"], ["w", "—", "a", "—", "w"], []]


# --- the title


@pytest.mark.parametrize(
    ("title", "width", "shown"),
    [
        ("ddviewer - C:\\data\\t.parquet", 100, "ddviewer - C:\\data\\t.parquet"),
        ("ddviewer - C:\\data\\a\\b\\t.parquet", 27, "ddviewer - C:\\…\\b\\t.parquet"),
        ("ddviewer - C:\\data\\a\\b\\t.parquet", 23, "ddviewer - C:\\…\\t.parquet"),
        ("ddviewer - C:\\data\\a\\b\\t.parquet", 5, "ddviewer - C:\\…\\t.parquet"),
        ("ddviewer - \\\\server\\share\\d\\t.parquet", 30, "ddviewer - \\\\server\\share\\…\\t.parquet"),
        ("ddviewer - /home/u/d/t.parquet", 26, "ddviewer - /…/d/t.parquet"),
        ("ddviewer", 3, "ddviewer"),
    ],
    ids=["fits", "one-folder-kept", "name-only", "too-narrow", "share", "posix", "start-screen"],
)
def test_a_long_title_loses_folders_in_the_middle(viewer_js_page: Page, title: str, width: int, shown: str) -> None:
    """With a row `width` characters wide: the whole title when it fits, else the drive (or share), `…` and as many of the last folders as fit with the name; the drive, `…` and the name at least."""
    found = viewer_js_page.evaluate(
        """async ([title, width]) => {
          const { shortenTitle } = await import("/static/app_menu.js");
          return shortenTitle(title, (text) => text.length <= width);
        }""",
        [title, width],
    )
    assert found == shown


def test_the_row_shows_the_title_shortened_and_the_whole_title_as_its_tooltip(viewer_js_page: Page) -> None:
    """A path too long for the row loses folders in the middle; the tooltip holds it whole; a wider row shows it whole."""
    page = viewer_js_page
    title = "ddviewer - C:\\" + "\\".join(f"folder{k}" for k in range(30)) + "\\table.parquet"
    _mount(page, title=title)
    span = page.locator(".titlebar-title")
    expect(span).to_have_attribute("title", title)
    shown = span.text_content()
    assert shown is not None
    assert shown.startswith("ddviewer - C:\\…\\")
    assert shown.endswith("\\table.parquet")
    assert span.evaluate("(s) => s.scrollWidth <= s.clientWidth")
    page.evaluate("() => { document.getElementById('titlebar').style.width = '4000px'; }")
    expect(span).to_have_text(title)


# --- the item of the .parquet association


@pytest.mark.parametrize(
    ("state", "entry"),
    [
        ({"unavailable": None, "associated": False, "other_choice": None}, {"text": ASSOCIATE, "off": False, "title": None}),
        ({"unavailable": None, "associated": True, "other_choice": None}, {"text": DISSOCIATE, "off": False, "title": None}),
        (
            {"unavailable": "Available only in ddviewer.exe", "associated": False, "other_choice": None},
            {"text": ASSOCIATE, "off": True, "title": "Available only in ddviewer.exe"},
        ),
        (None, {"text": ASSOCIATE, "off": True, "title": None}),
    ],
    ids=["not-associated", "associated", "development", "unread"],
)
def test_the_association_s_item_follows_the_state(viewer_js_page: Page, state: dict | None, entry: dict) -> None:
    """One item: associating when not associated, removing when associated; off with the reason in development, off when the state cannot be read."""
    found = viewer_js_page.evaluate(
        """async (state) => {
          const { associationEntry } = await import("/static/app_menu.js");
          return associationEntry(state);
        }""",
        state,
    )
    assert found == entry


# --- the start screen

# The window's API as the start screen sees it, its calls in `window.fakeApi.calls`.
FAKE_API = """() => {
  window.fakeApi = { calls: [] };
  window.pywebview = { api: {
    choose: (kind) => window.fakeApi.calls.push(`choose ${kind}`),
    association_state: async () => ({ unavailable: null, associated: false, other_choice: null }),
    associate: async () => { window.fakeApi.calls.push("associate"); return { error: null, other_choice: null }; },
  } };
}"""


@pytest.fixture
def start_screen(browser: Browser) -> Iterator[Page]:
    """Open the start screen (the page the window shows without a server) on a page of its own, with the fake API."""
    page = browser.new_page()
    html = start_page()

    def fulfill(route: Route) -> None:
        route.fulfill(body=html, content_type="text/html")

    page.route("http://start.test/**", fulfill)
    page.goto("http://start.test/")
    page.evaluate(FAKE_API)
    yield page
    page.close()


def test_the_start_screen_s_menu_opens_a_dataset_and_associates(start_screen: Page) -> None:
    """Its items: `Open file…`, `Open folder…` and the association, no transform nor save; each calls the window."""
    page = start_screen
    menu = page.get_by_role("button", name="Menu")
    menu.click()
    assert _items(page) == ["Open file…", "Open folder…", "—", ASSOCIATE]
    expect(page.get_by_role("menuitem", name=ASSOCIATE)).to_be_enabled()
    page.get_by_role("menuitem", name="Open folder…").click()
    menu.click()
    page.get_by_role("menuitem", name=ASSOCIATE).click()
    expect(page.locator(".viewer-menu-message")).to_have_text(".parquet files now open in ddviewer.")
    assert page.evaluate("() => window.fakeApi.calls") == ["choose folder", "associate"]


# --- the right-click menu of a column and the added columns


# Mounts the menu of a column on a header cell of `n` (position 0), an index
# item of `m` (1) and a header cell whose name is not known yet (2): `m` was
# added by the transform 3. What the items call back is noted in
# `window.__removed` and `window.__transformed`.
MOUNT_COLUMN_MENU = """async () => {
  const { mountColumnMenu } = await import("/static/column_menu.js");
  const area = document.createElement("div");
  area.innerHTML = '<div class="dt-large-colhead" data-column="0">n</div>' +
    '<div class="dt-large-index-item" data-column="1">m</div>' +
    '<div class="dt-large-colhead" data-column="2">?</div>';
  document.body.append(area);
  window.__removed = [];
  window.__transformed = [];
  const added = { id: 3, columns: ["m"] };
  mountColumnMenu([area], {
    nameOf: (position) => ["n", "m"][position],
    transformOf: (position) => (position === 1 ? added : null),
    transformColumn: (name) => window.__transformed.push(name),
    remove: (transform) => window.__removed.push(transform.id),
  });
}"""


def test_the_column_s_menu_offers_remove_for_an_added_column_only(viewer_js_page: Page) -> None:
    """A right-click on an element with `data-column` opens the menu; `Remove` calls back with the column's transform, and is off with the reason for another column."""
    page = viewer_js_page
    page.evaluate(MOUNT_COLUMN_MENU)
    page.locator(".dt-large-colhead").first.click(button="right")
    remove = page.get_by_role("menuitem", name="Remove")
    expect(remove).to_be_disabled()
    expect(remove).to_have_attribute("title", "Only added or transformed columns can be removed.")
    page.keyboard.press("Escape")
    expect(page.get_by_role("menu")).to_have_count(0)
    page.locator(".dt-large-index-item").click(button="right")
    expect(remove).to_be_enabled()
    remove.click()
    expect(page.get_by_role("menu")).to_have_count(0)
    assert page.evaluate("() => window.__removed") == [3]


def test_the_column_s_menu_transforms_any_column_by_its_name(viewer_js_page: Page) -> None:
    """`Transform column…` comes first and calls back with the column's name, for a column of the dataset and an added one; it is off while the name is not known."""
    page = viewer_js_page
    page.evaluate(MOUNT_COLUMN_MENU)
    for target in [page.locator(".dt-large-colhead").first, page.locator(".dt-large-index-item")]:
        target.click(button="right")
        item = page.get_by_role("menuitem", name="Transform column…")
        expect(item).to_be_focused()
        item.click()
    assert page.evaluate("() => window.__transformed") == ["n", "m"]
    page.locator(".dt-large-colhead").nth(1).click(button="right")
    expect(page.get_by_role("menuitem", name="Transform column…")).to_be_disabled()


def test_a_right_click_elsewhere_keeps_the_browser_s_own(viewer_js_page: Page) -> None:
    """Outside a header cell or an index item, the menu does not open and the event is left alone."""
    page = viewer_js_page
    prevented = page.evaluate(
        """async () => {
          const { mountColumnMenu } = await import("/static/column_menu.js");
          const area = document.createElement("div");
          area.innerHTML = '<div class="dt-large-cell">x</div>';
          document.body.append(area);
          mountColumnMenu([area], { transformOf: () => null, remove: () => {} });
          const event = new MouseEvent("contextmenu", { bubbles: true, cancelable: true });
          area.firstChild.dispatchEvent(event);
          return event.defaultPrevented;
        }"""
    )
    assert prevented is False
    expect(page.get_by_role("menu")).to_have_count(0)


@pytest.mark.parametrize(
    ("transform", "line"),
    [
        ({"kind": "expression", "expr": 'pl.col("n") * 2'}, 'Expression: pl.col("n") * 2'),
        ({"kind": "duplicate", "subset": ["n", "s"], "labels": ["duplicated", "unique"]}, "Duplicates: n, s (duplicated / unique)"),
        (
            {"kind": "join", "path": "D:/j", "by": "key", "keys": [{"left": "n", "right": "k"}, {"left": "s", "right": "t"}]},
            "Join: D:/j (by keys: n = k, s = t)",
        ),
        ({"kind": "join", "path": "D:/j", "by": "rows", "keys": []}, "Join: D:/j (by rows)"),
        ({"kind": "replace", "column": "n", "expr": 'pl.col("n") * 2'}, 'Transformed: pl.col("n") * 2'),
    ],
    ids=["expression", "duplicates", "join-by-keys", "join-by-rows", "replace"],
)
def test_an_added_column_s_index_item_tells_its_transform(viewer_js_page: Page, transform: dict, line: str) -> None:
    """The line is the kind and what made it: the expression; the columns and the two values; the joined table's path and its keys, or by rows."""
    found = viewer_js_page.evaluate(
        """async (transform) => {
          const { describeTransform } = await import("/static/added_columns.js");
          return describeTransform({ id: 1, columns: ["c"], ...transform });
        }""",
        transform,
    )
    assert found == line


def test_each_added_column_names_its_transform(viewer_js_page: Page) -> None:
    """Every column of a transform (all of a join's) maps to it; none maps the dataset's columns."""
    found = viewer_js_page.evaluate(
        """async () => {
          const { transformsByColumn } = await import("/static/added_columns.js");
          const map = transformsByColumn([{ id: 1, columns: ["m"] }, { id: 2, columns: ["x", "y", "_joined"] }]);
          return [["m", "x", "y", "_joined", "n"].map((name) => map.get(name)?.id ?? null), transformsByColumn([]).size];
        }"""
    )
    assert found == [[1, 2, 2, 2, None], 0]


def test_a_replaced_column_names_its_last_replacement(viewer_js_page: Page) -> None:
    """A column replaced maps to the last transform that replaced it (the one `Remove` removes first), a column of the dataset too."""
    found = viewer_js_page.evaluate(
        """async () => {
          const { transformsByColumn } = await import("/static/added_columns.js");
          const map = transformsByColumn([
            { id: 1, kind: "expression", columns: ["m"] },
            { id: 2, kind: "replace", columns: ["n"] },
            { id: 3, kind: "replace", columns: ["m"] },
            { id: 4, kind: "replace", columns: ["n"] },
          ]);
          return ["m", "n", "x"].map((name) => map.get(name)?.id ?? null);
        }"""
    )
    assert found == [3, 4, None]
