"""E2E: the tabs of the window's title bar: the graph tabs (Issue #765) and the Table tab (Issue #796).

The page is served as the window serves it (`desktop`), with the window's
API replaced (`in_window`), as the favorites' tests do. Each graph tab keeps
its drawing settings, filters, undo and view; only the tab shown has a
figure and asks for aggregations. The Table tab, fixed first, shows the
table of every row passing its own filters over the whole builder.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Locator, Page, Request, expect

from ddviz.server.settings import PlotSettings, Settings
from tests.e2e.test_all_rows_table import expect_menu_off
from tests.e2e.test_app_menu import ask_dialog, calls, in_window, open_item
from tests.e2e.test_color_levels import box, tick
from tests.e2e.test_column_menu import item, open_menu
from tests.e2e.test_flag_columns import create, made
from tests.e2e.test_kept_ranges import shown, zoom
from tests.e2e.test_scatter import drop_on_filters, place, wait_idle, watch_errors
from tests.e2e.test_selection_table import drag_box
from tests.e2e.test_undo import FULL, chip_names, press, replace_y_held
from tests.e2e.test_zone_look import column

pytestmark = pytest.mark.e2e

# The requests that aggregate a figure.
AGGREGATING = ("/api/plot", "/api/view", "/api/overview")
TOAST = "#toasts .toast"


@pytest.fixture
def desktop() -> bool:
    """Serve the page as the window does: a browser has no tabs."""
    return True


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Write x, y and z around 0, w around 100, and a group g of three levels."""
    rng = np.random.default_rng(765)
    n = 3000
    frame = pl.DataFrame(
        {
            "x": rng.normal(0, 1, n),
            "y": rng.normal(0, 1, n),
            "z": rng.normal(0, 1, n),
            "w": rng.normal(100, 1, n),
            "g": rng.choice(["a", "b", "c"], n),
        }
    )
    path = tmp_path / "tabs.parquet"
    frame.write_parquet(path)
    return path


@pytest.fixture
def tabs_page(page: Page, app_page: Page) -> Page:
    """Return the page loaded as the window's, with its graph tabs and their limit read (`+` on)."""
    in_window(page)
    expect(tab_list(page)).to_have_count(1)
    expect(add_button(page)).to_be_enabled()
    return page


def tab_list(page: Page) -> Locator:
    """Return the graph tabs of the title bar, in their order (the Table tab is not one)."""
    return page.locator("#titlebar .titlebar-tab:not(.titlebar-tab-table)")


def tab_names(page: Page) -> list[str]:
    """Return the names of the graph tabs, in their order."""
    return page.locator("#titlebar .titlebar-tab-name").all_inner_texts()


def row_labels(page: Page) -> list[str]:
    """Return the labels of every tab of the row, the Table tab's first, in their order."""
    return page.locator('#titlebar [role="tab"]').evaluate_all("(tabs) => tabs.map((t) => t.getAttribute('aria-label'))")


def table_tab(page: Page) -> Locator:
    """Return the Table tab."""
    return tab(page, "Table")


def tab(page: Page, name: str) -> Locator:
    """Return the tab named `name`."""
    return page.locator("#titlebar").get_by_role("tab", name=name, exact=True)


def add_button(page: Page) -> Locator:
    """Return `+`."""
    return page.locator("#titlebar .titlebar-tab-add")


def show(page: Page, name: str) -> None:
    """Click the tab `name` and wait until it is shown and drawn."""
    tab(page, name).click()
    expect(tab(page, name)).to_have_attribute("aria-selected", "true")
    wait_idle(page)


def add_tab(page: Page) -> None:
    """Add a tab with `+`, which shows it."""
    count = tab_list(page).count()
    add_button(page).click()
    expect(tab_list(page)).to_have_count(count + 1)
    expect(tab_list(page).last).to_have_attribute("aria-selected", "true")
    wait_idle(page)


def aggregations(page: Page) -> list[tuple[str, dict[str, Any] | None]]:
    """Collect the requests that aggregate (`AGGREGATING`), with their bodies, from now on."""
    sent: list[tuple[str, dict[str, Any] | None]] = []

    def on_request(request: Request) -> None:
        path = request.url.split("?")[0]
        for name in AGGREGATING:
            if path.endswith(name):
                sent.append((name, request.post_data_json))

    page.on("request", on_request)
    return sent


def figures(page: Page) -> list[int]:
    """Return how many plotly figures (their containers; a purged one has none) and canvases of the series' images the page holds."""
    return page.evaluate(
        "() => [document.querySelectorAll('.js-plotly-plot .svg-container').length, document.querySelectorAll('#canvas canvas').length]"
    )


def two_graphs(page: Page) -> None:
    """Draw x by y on `Graph 1`, and x by w on a new `Graph 2`, which is shown."""
    place(page, "x", "x")
    place(page, "y", "y")
    add_tab(page)
    place(page, "x", "x")
    place(page, "w", "y")


def test_only_the_tab_shown_holds_a_figure_and_a_tab_drawn_aggregates_no_more(tabs_page: Page) -> None:
    """Three tabs with a figure each: switching draws the tab shown alone, with its own settings, from the result it kept: nothing is aggregated, and the page holds one figure."""
    page = tabs_page
    errors = watch_errors(page)
    two_graphs(page)
    add_tab(page)
    place(page, "x", "x")
    place(page, "z", "y")
    one = figures(page)
    assert one[0] == 1
    sent = aggregations(page)
    show(page, "Graph 1")
    assert chip_names(page, "y") == ["y"]
    assert figures(page) == one
    show(page, "Graph 2")
    assert chip_names(page, "y") == ["w"]
    assert figures(page) == one
    assert sent == []
    assert errors == []


def make_flag(page: Page, column: str, value: str) -> str:
    """Make a flag of `column` >= `value` from the column's menu; return its name once listed."""
    open_menu(page, column)
    item(page, "Create flag…").click()
    dialog = page.locator("#flag")
    dialog.locator(".flag-value").fill(value)
    name = dialog.locator(".flag-name").input_value()
    dialog.locator(".flag-create").click()
    expect(page.locator(TOAST).filter(has_text=f"Created flag column: {name}")).to_have_count(1)
    return name


def legend_items(page: Page) -> Locator:
    """Return the items of the legend."""
    return page.locator("#legend .legend-item")


def test_each_tab_keeps_its_own_state_and_shares_the_data(tabs_page: Page) -> None:
    """Two tabs of other zones, filters, zoom, legend, selection and table: each comes back as it was left; undo goes back in its own tab; a flag made in one is listed in the other; the left pane stays."""
    page = tabs_page
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    g = page.locator("#columns .column").filter(has=page.get_by_text("g", exact=True))
    drop_on_filters(page, g, 1)
    tick(page, "g", ["a"])
    zoom(page, {"xaxis.range": [-0.5, 0.5], "yaxis.range": [-0.4, 0.4]})
    pane = page.locator("#filters").get_attribute("class")
    left = page.locator("#left").bounding_box()["width"]

    add_tab(page)
    expect(page.locator(".filter-card")).to_have_count(0)
    assert chip_names(page, "x") == []
    place(page, "x", "x")
    place(page, "w", "y")
    place(page, "g", "color")
    legend_items(page).filter(has_text="b").click()
    expect(legend_items(page).filter(has_text="b")).to_have_class(re.compile(r"\binactive\b"))
    rows = drag_box(page, -60, -60, 120)
    flag = make_flag(page, "x", "0")

    show(page, "Graph 1")
    assert (chip_names(page, "x"), chip_names(page, "y"), chip_names(page, "color")) == (["x"], ["y"], [])
    expect(page.locator(".filter-card")).to_have_count(1)
    expect(box(page, "g", "a")).to_be_checked()
    expect(box(page, "g", "b")).not_to_be_checked()
    page.wait_for_function(f"() => Math.abs({FULL}.xaxis.range[1] - 0.5) < 1e-6")
    assert shown(page, "xaxis") == pytest.approx([-0.5, 0.5])
    assert shown(page, "yaxis") == pytest.approx([-0.4, 0.4])
    expect(legend_items(page)).to_have_count(0)
    expect(page.locator("#table")).to_be_hidden()
    expect(page.locator(f'#columns .column[data-name="{flag}"]')).to_have_count(1)
    assert page.locator("#filters").get_attribute("class") == pane
    assert page.locator("#left").bounding_box()["width"] == left

    show(page, "Graph 2")
    assert (chip_names(page, "y"), chip_names(page, "color")) == (["w"], ["g"])
    expect(page.locator(".filter-card")).to_have_count(0)
    expect(legend_items(page).filter(has_text="b")).to_have_class(re.compile(r"\binactive\b"))
    expect(legend_items(page).filter(has_text="a")).not_to_have_class(re.compile(r"\binactive\b"))
    expect(page.locator("#table .table-title")).to_have_text(re.compile(rf"^{rows:,} rows? selected"))

    # Undo in Graph 2 takes back its own last step: g off Color.
    assert press(page, "Control+z")["encoding"]["color"] is None
    assert chip_names(page, "y") == ["w"]
    show(page, "Graph 1")
    assert press(page, "Control+z")["encoding"]["y"] == ["y"]
    assert errors == []


def menu_item(page: Page, label: str) -> Locator:
    """Return the item `label` of the open right-click menu of a tab."""
    return page.locator(".tab-menu").get_by_role("menuitem", name=label, exact=True)


def open_tab_menu(page: Page, name: str) -> Locator:
    """Right-click the tab `name` and return its menu."""
    tab(page, name).click(button="right")
    menu = page.locator(".tab-menu")
    expect(menu).to_be_visible()
    return menu


def test_duplicate_copies_the_settings_and_the_view_without_the_steps(tabs_page: Page) -> None:
    """The menu of a tab is `Rename`, `Duplicate`, a separator and `Close`, off for the last tab. `Duplicate` adds a tab right of it with its settings and zoom and no step to undo; × shows on the tab shown and on the one hovered."""
    page = tabs_page
    errors = watch_errors(page)
    assert tab_list(page).locator(".titlebar-tab-close").count() == 0
    open_tab_menu(page, "Graph 1")
    assert page.locator(".tab-menu .scale-menu-item").all_inner_texts() == ["Rename", "Duplicate", "Close"]
    expect(page.locator(".tab-menu .scale-menu-separator")).to_have_count(1)
    expect(menu_item(page, "Close")).to_be_disabled()
    expect(menu_item(page, "Duplicate")).to_be_enabled()
    page.keyboard.press("Escape")
    place(page, "x", "x")
    place(page, "y", "y")
    zoom(page, {"xaxis.range": [-0.5, 0.5], "yaxis.range": [-0.4, 0.4]})
    add_tab(page)
    open_tab_menu(page, "Graph 1")
    menu_item(page, "Duplicate").click()
    assert tab_names(page) == ["Graph 1", "Graph 3", "Graph 2"]
    expect(tab(page, "Graph 3")).to_have_attribute("aria-selected", "true")
    wait_idle(page)
    page.wait_for_function(f"() => Math.abs({FULL}.xaxis.range[1] - 0.5) < 1e-6")
    assert chip_names(page, "y") == ["y"]
    assert shown(page, "yaxis") == pytest.approx([-0.4, 0.4])
    expect(page.locator("#titlebar").get_by_role("button", name="Undo (Ctrl+Z)")).to_be_disabled()
    first_close = tab(page, "Graph 1").locator(".titlebar-tab-close")
    expect(tab(page, "Graph 3").locator(".titlebar-tab-close")).to_be_visible()
    page.mouse.move(0, 300)
    expect(first_close).to_be_hidden()
    tab(page, "Graph 1").hover()
    expect(first_close).to_be_visible()
    assert errors == []


def duplicate(page: Page, name: str, copy: str) -> None:
    """Copy the tab `name` from its menu, and wait until the copy `copy` is shown and drawn."""
    open_tab_menu(page, name)
    menu_item(page, "Duplicate").click()
    expect(tab(page, copy)).to_have_attribute("aria-selected", "true")
    wait_idle(page)


def test_duplicating_a_tab_not_shown_keeps_the_tab_shown(tabs_page: Page) -> None:
    """Copying a tab other than the one shown keeps the tab shown as it was left: its zoom, and its edit in flight, which it plots once shown again."""
    page = tabs_page
    errors = watch_errors(page)
    two_graphs(page)
    zoom(page, {"xaxis.range": [-0.5, 0.5], "yaxis.range": [99.5, 100.5]})
    duplicate(page, "Graph 1", "Graph 3")
    assert chip_names(page, "y") == ["y"]
    show(page, "Graph 2")
    page.wait_for_function(f"() => Math.abs({FULL}.xaxis.range[1] - 0.5) < 1e-6")
    assert shown(page, "yaxis") == pytest.approx([99.5, 100.5])

    held = replace_y_held(page)
    duplicate(page, "Graph 1", "Graph 4")
    held[0].continue_()
    wait_idle(page)
    page.unroute("**/api/plot")
    assert chip_names(page, "y") == ["y"]
    show(page, "Graph 2")
    assert chip_names(page, "y") == ["z"]
    assert press(page, "Control+z")["encoding"]["y"] == ["w"]
    assert errors == []


@pytest.mark.parametrize("settings", [Settings(plot=PlotSettings(max_tabs=3))])
def test_plus_and_close_follow_the_limit_and_the_last_tab(tabs_page: Page) -> None:
    """`+` adds `Graph <n>` until `plot.max_tabs`, then is off with the limit as its title, and so is `Duplicate`; closing the tab shown shows the one right of it, else the one left; the last tab has no × and a number is not given again."""
    page = tabs_page
    errors = watch_errors(page)
    plus = add_button(page)
    expect(plus).to_have_attribute("title", "New tab")
    place(page, "x", "x")
    place(page, "y", "y")
    add_tab(page)
    show(page, "Graph 1")
    add_tab(page)
    assert tab_names(page) == ["Graph 1", "Graph 2", "Graph 3"]
    expect(plus).to_be_disabled()
    expect(plus).to_have_attribute("title", "Up to 3 tabs (plot.max_tabs)")
    open_tab_menu(page, "Graph 1")
    expect(menu_item(page, "Duplicate")).to_be_disabled()
    expect(menu_item(page, "Close")).to_be_enabled()
    page.keyboard.press("Escape")
    show(page, "Graph 2")
    tab(page, "Graph 2").locator(".titlebar-tab-close").click()
    expect(tab_list(page)).to_have_count(2)
    expect(tab(page, "Graph 3")).to_have_attribute("aria-selected", "true")
    wait_idle(page)
    expect(plus).to_be_enabled()
    open_tab_menu(page, "Graph 3")
    menu_item(page, "Close").click()
    expect(tab_list(page)).to_have_count(1)
    expect(tab(page, "Graph 1")).to_have_attribute("aria-selected", "true")
    wait_idle(page)
    assert chip_names(page, "y") == ["y"]
    assert tab_list(page).locator(".titlebar-tab-close").count() == 0
    add_tab(page)
    assert tab_names(page) == ["Graph 1", "Graph 4"]
    assert errors == []


def rename_box(page: Page) -> Locator:
    """Return the box of a tab's name being edited."""
    return page.locator("#titlebar .titlebar-tab-input")


def test_a_tab_is_renamed_in_place(tabs_page: Page) -> None:
    """A double click or `Rename` edits the name in the tab: Enter takes it, Escape and a blank name leave it, and it is cut at 40 characters with the whole in its title."""
    page = tabs_page
    tab(page, "Graph 1").dblclick()
    expect(rename_box(page)).to_be_focused()
    expect(rename_box(page)).to_have_value("Graph 1")
    rename_box(page).fill("Before")
    rename_box(page).press("Escape")
    assert tab_names(page) == ["Graph 1"]
    tab(page, "Graph 1").dblclick()
    rename_box(page).fill("   ")
    rename_box(page).press("Enter")
    assert tab_names(page) == ["Graph 1"]
    open_tab_menu(page, "Graph 1")
    menu_item(page, "Rename").click()
    long_name = "Temperature by pressure, filtered to lot A"
    assert len(long_name) > 40
    rename_box(page).press_sequentially(long_name)
    rename_box(page).press("Enter")
    assert tab_names(page) == [long_name[:40]]
    named = tab(page, long_name[:40])
    expect(named).to_have_attribute("title", long_name[:40])
    expect(named).to_be_focused()


def drag_tab(page: Page, name: str, dx: float, dy: float = 0) -> None:
    """Press on the tab `name`, move by (`dx`, `dy`) in steps and let go."""
    box = tab(page, name).bounding_box()
    x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + dx, y + dy, steps=8)
    page.mouse.up()


def onto_table(page: Page, name: str) -> float:
    """Return how far left the middle of the tab `name` is from the Table tab's left quarter, where a drop is left of every middle."""
    table, dragged = table_tab(page).bounding_box(), tab(page, name).bounding_box()
    return table["x"] + table["width"] / 4 - (dragged["x"] + dragged["width"] / 2)


def test_a_drag_moves_a_tab_and_a_drop_off_the_row_leaves_it(tabs_page: Page) -> None:
    """A tab dragged past the next one's middle goes after it, without showing it; let go under the row, it goes back; a press that moves less than 5px is a click."""
    page = tabs_page
    add_tab(page)
    add_tab(page)
    show(page, "Graph 1")
    width = tab(page, "Graph 1").bounding_box()["width"]
    drag_tab(page, "Graph 1", width * 1.6)
    assert tab_names(page) == ["Graph 2", "Graph 1", "Graph 3"]
    expect(tab(page, "Graph 1")).to_have_attribute("aria-selected", "true")
    drag_tab(page, "Graph 3", -width * 2, dy=200)
    assert tab_names(page) == ["Graph 2", "Graph 1", "Graph 3"]
    drag_tab(page, "Graph 3", 3)
    assert tab_names(page) == ["Graph 2", "Graph 1", "Graph 3"]
    expect(tab(page, "Graph 3")).to_have_attribute("aria-selected", "true")
    # Let go on the Table tab, a tab goes first among the graph tabs.
    drag_tab(page, "Graph 3", onto_table(page, "Graph 3"))
    assert row_labels(page) == ["Table", "Graph 3", "Graph 2", "Graph 1"]
    for name in ("Graph 1", "Graph 3"):
        assert tab(page, name).evaluate("(e) => getComputedStyle(e).appRegion") == "no-drag"


def test_ctrl_tab_goes_round_the_tabs_but_not_from_a_text_field(tabs_page: Page) -> None:
    """Ctrl+Tab shows the tab right of the one shown and Ctrl+Shift+Tab the one left of it, round from end to end, the Table tab first in the row; in a text field the keys are the field's."""
    page = tabs_page
    add_tab(page)
    selected = page.locator('#titlebar [role="tab"][aria-selected="true"]')
    page.evaluate("document.activeElement?.blur()")
    for key, expected in [
        ("Control+Tab", "Table"),
        ("Control+Tab", "Graph 1"),
        ("Control+Tab", "Graph 2"),
        ("Control+Shift+Tab", "Graph 1"),
        ("Control+Shift+Tab", "Table"),
        ("Control+Shift+Tab", "Graph 2"),
    ]:
        page.keyboard.press(key)
        expect(selected).to_have_attribute("aria-label", expected)
        wait_idle(page)
    page.locator("#columns .column-search").focus()
    page.keyboard.press("Control+Tab")
    page.wait_for_function("() => document.activeElement !== null")
    expect(selected).to_have_attribute("aria-label", "Graph 2")


def test_the_overlay_of_a_conversion_blocks_the_tabs(tabs_page: Page) -> None:
    """While the conversion's overlay shows, the tabs take nothing even when the events reach them past it: a click, `+`, Ctrl+Tab, ×, a drag, and the menu's `Duplicate` and `Close`."""
    page = tabs_page
    add_tab(page)
    page.evaluate("document.getElementById('converting').hidden = false")
    expect(add_button(page)).to_be_disabled()
    tab(page, "Graph 1").dispatch_event("click")
    page.keyboard.press("Control+Tab")
    tab(page, "Graph 2").locator(".titlebar-tab-close").dispatch_event("click")
    drag_tab(page, "Graph 2", -200)
    tab(page, "Graph 1").dispatch_event("contextmenu", {"clientX": 300, "clientY": 10})
    expect(page.locator(".tab-menu")).to_be_visible()
    expect(menu_item(page, "Duplicate")).to_be_disabled()
    expect(menu_item(page, "Close")).to_be_disabled()
    page.keyboard.press("Escape")
    assert tab_names(page) == ["Graph 1", "Graph 2"]
    expect(tab(page, "Graph 2")).to_have_attribute("aria-selected", "true")
    page.evaluate("document.getElementById('converting').hidden = true")
    expect(add_button(page)).to_be_enabled()


def test_five_tabs_leave_room_to_grab_the_window_at_800px(tabs_page: Page) -> None:
    """At the window's least width, with the caption's buttons of 150 %, five tabs, `+` and the room of 48px or more that drags the window fit left of the history and the right column's buttons; a long name ends in … with the whole in its title."""
    page = tabs_page
    page.set_viewport_size({"width": 800, "height": 600})
    for _ in range(4):
        add_tab(page)
    tab(page, "Graph 5").dblclick()
    rename_box(page).fill("W" * 40)
    rename_box(page).press("Enter")
    room = page.evaluate(
        """() => {
          const bar = document.getElementById("titlebar");
          const space = bar.querySelector(".titlebar-tab-space").getBoundingClientRect();
          const plus = bar.querySelector(".titlebar-tab-add").getBoundingClientRect();
          const side = bar.querySelector(".titlebar-side").getBoundingClientRect();
          const tabs = [...bar.querySelectorAll(".titlebar-tab:not(.titlebar-tab-table)")].map((t) => t.getBoundingClientRect());
          const name = bar.querySelector(".titlebar-tab:last-child .titlebar-tab-name");
          return {
            space: space.width, spaceLeft: space.left, spaceRight: space.right, plusRight: plus.right,
            sideLeft: side.left, widths: tabs.map((t) => t.width), lastRight: tabs.at(-1).right, plusLeft: plus.left,
            region: getComputedStyle(bar.querySelector(".titlebar-tab-space")).appRegion,
            plusRegion: getComputedStyle(bar.querySelector(".titlebar-tab-add")).appRegion,
            cut: name.scrollWidth > name.clientWidth,
          };
        }"""
    )
    assert room["space"] >= 48
    assert room["region"] == "drag"
    assert room["plusRegion"] == "no-drag"
    assert room["plusRight"] <= room["spaceLeft"] + 0.5
    assert room["spaceRight"] <= room["sideLeft"] + 0.5
    assert room["lastRight"] <= room["plusLeft"] + 0.5
    assert all(56 <= w <= 160 for w in room["widths"])
    assert max(room["widths"]) - min(room["widths"]) < 1
    assert room["cut"]
    expect(tab_list(page).last).to_have_attribute("title", "W" * 40)


def first_tab_offset(page: Page) -> float:
    """Return how far the first tab's left edge is right of the graph's column's (`#builder`)."""
    return page.evaluate(
        """() => document.querySelector("#titlebar .titlebar-tab").getBoundingClientRect().left
          - document.getElementById("builder").getBoundingClientRect().left"""
    )


def test_the_first_tab_starts_at_the_graph_column_and_follows_the_left_pane(tabs_page: Page) -> None:
    """The first tab's left edge is the left pane's right edge, at its default width and dragged wider; folded, the tabs come right after the favorites, and the room before them drags the window."""
    page = tabs_page
    assert abs(first_tab_offset(page)) < 0.5
    assert page.locator("#titlebar .titlebar-tab-lead").evaluate("e => getComputedStyle(e).appRegion") == "drag"
    before = page.locator("#left").bounding_box()["width"]
    handle = page.locator(".left-resize").bounding_box()
    x, y = handle["x"] + handle["width"] / 2, handle["y"] + 100
    page.mouse.move(x, y)
    page.mouse.down()
    page.mouse.move(x + 120, y, steps=5)
    page.mouse.up()
    assert page.locator("#left").bounding_box()["width"] > before + 100
    page.wait_for_function(
        """() => Math.abs(document.querySelector("#titlebar .titlebar-tab").getBoundingClientRect().left
          - document.getElementById("builder").getBoundingClientRect().left) < 0.5"""
    )

    page.locator(".activity-columns").click()
    expect(page.locator("#left")).to_be_hidden()
    page.wait_for_function(
        """() => Math.abs(document.querySelector("#titlebar .titlebar-tab").getBoundingClientRect().left
          - document.querySelector("#titlebar .titlebar-tabs").getBoundingClientRect().left) < 0.5"""
    )
    assert first_tab_offset(page) > 0


def test_a_tab_with_filter_conditions_shows_no_funnel(tabs_page: Page) -> None:
    """A graph tab whose graph has filter conditions shows no funnel, shown or not (Issue #796): the filter pane and the status bar tell the filter."""
    page = tabs_page
    place(page, "x", "x")
    place(page, "y", "y")
    drop_on_filters(page, column(page, "g"), 1)
    tick(page, "g", ["a"])
    add_tab(page)
    expect(page.locator("#titlebar .titlebar-tab-filter")).to_have_count(0)


def filter_action(page: Page) -> Locator:
    """Open the filter pane's ⋮ menu and return its item `Apply filters to all tabs`."""
    page.locator("#filters .filter-menu").click()
    return page.locator(".filter-actions").get_by_role("menuitem", name="Apply filters to all tabs")


def test_the_filters_of_one_tab_go_to_all_tabs(tabs_page: Page) -> None:
    """`Apply filters to all tabs` puts the filters of the graph tab shown on the two other graph tabs without aggregating; each is aggregated once when shown, and its undo goes back to its own filters. With one graph tab the item is on: the Table tab takes them."""
    page = tabs_page
    errors = watch_errors(page)
    expect(filter_action(page)).to_be_enabled()
    page.keyboard.press("Escape")
    place(page, "x", "x")
    place(page, "y", "y")
    add_tab(page)
    place(page, "x", "x")
    place(page, "w", "y")
    z = page.locator("#columns .column").filter(has=page.get_by_text("z", exact=True))
    drop_on_filters(page, z, 1)
    add_tab(page)
    place(page, "x", "x")
    place(page, "z", "y")
    show(page, "Graph 1")
    g = page.locator("#columns .column").filter(has=page.get_by_text("g", exact=True))
    drop_on_filters(page, g, 1)
    tick(page, "g", ["a", "c"])
    sent = aggregations(page)
    filter_action(page).click()
    expect(page.locator(TOAST).filter(has_text="Applied the filters to 3 tabs")).to_have_count(1)
    wait_idle(page)
    assert sent == []

    show(page, "Graph 2")
    assert [name for name, _ in sent] == ["/api/plot"]
    assert sent[0][1]["encoding"]["y"] == ["w"]
    assert [c["column"] for c in sent[0][1]["filters"]] == ["g"]
    expect(page.locator(".filter-card")).to_have_count(1)
    expect(box(page, "g", "a")).to_be_checked()
    expect(box(page, "g", "b")).not_to_be_checked()
    expect(box(page, "g", "c")).to_be_checked()
    # Undo goes back to its own card of z, without a condition.
    body = press(page, "Control+z")
    assert body["encoding"]["y"] == ["w"]
    assert body["filters"] == []
    expect(page.locator(".filter-card .filter-card-name")).to_have_text(["z"])
    show(page, "Graph 3")
    expect(page.locator(".filter-card .filter-card-name")).to_have_text(["g"])
    assert errors == []


@pytest.mark.parametrize("desktop", [False])
def test_a_browser_has_no_tabs(app_page: Page) -> None:
    """Served for a browser (`--port`), the graph has no tabs and the filter pane's ⋮ menu has no item of the tabs."""
    page = app_page
    expect(page.locator(".titlebar-tab")).to_have_count(0)
    page.locator("#filters .filter-menu").click()
    expect(page.locator(".filter-actions .scale-menu-item")).to_have_text(["Add expression filter…"])


def test_a_tab_left_while_plotting_draws_its_edit_once_shown(tabs_page: Page) -> None:
    """A tab left while its edit is plotted keeps the edit: its late answer draws nothing in the next tab, and shown again it plots the edit as a step of its own, which undo takes back.

    The held plot's answer is awaited once let go (Issue #781): without it,
    the checks of the next tab could end before the answer comes, and
    `Graph 1` shown again while the server still converts z would be
    refused (409) and sent again, so more than one `/api/plot`.
    """
    page = tabs_page
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    held = replace_y_held(page)
    add_tab(page)
    with page.expect_response(lambda response: response.url.split("?")[0].endswith("/api/plot")):
        held[0].continue_()
    wait_idle(page)
    page.unroute("**/api/plot")
    assert chip_names(page, "y") == []
    assert figures(page)[0] == 0
    sent = aggregations(page)
    show(page, "Graph 1")
    assert chip_names(page, "y") == ["z"]
    assert [body["encoding"]["y"] for name, body in sent if name == "/api/plot"] == [["z"]]
    assert press(page, "Control+z")["encoding"]["y"] == ["y"]
    assert chip_names(page, "y") == ["y"]
    assert errors == []


def test_a_failed_plot_of_a_tab_shown_keeps_its_own_zones(tabs_page: Page) -> None:
    """When the plot of a tab shown again fails, the error is told and the tab keeps its own zones, not those of the tab left.

    The server is made to have lost the tab's result (its images are gone),
    so that the tab is aggregated again.
    """
    page = tabs_page
    two_graphs(page)
    page.route("**/api/images/*", lambda route: route.fulfill(status=404, body="stale"))
    page.route("**/api/plot", lambda route: route.fulfill(status=500, body="boom"))
    tab(page, "Graph 1").click()
    expect(page.locator("#status")).to_contain_text("boom")
    wait_idle(page)
    assert (chip_names(page, "x"), chip_names(page, "y")) == (["x"], ["y"])
    page.unroute("**/api/plot")
    page.unroute("**/api/images/*")
    show(page, "Graph 2")
    assert chip_names(page, "y") == ["w"]
    show(page, "Graph 1")
    assert chip_names(page, "y") == ["y"]


# ---- the files of the drawing settings (Issue #765, PR 4) ----


def save_key(page: Page, keys: str) -> list[str | None]:
    """Press `keys` (Ctrl+S or Ctrl+Shift+S) with nothing focused; return the tab's files the window's saves were given, once this one was."""
    count = len(page.evaluate("window.savedPaths"))
    page.evaluate("document.activeElement?.blur()")
    page.keyboard.press(keys)
    page.wait_for_function(f"window.savedPaths.length === {count + 1}")
    return page.evaluate("window.savedPaths")


def test_ctrl_s_writes_the_file_of_the_tab_shown_and_a_copy_has_none(page: Page, app_page: Page) -> None:
    """The first tab's file is the one the input opened with; Ctrl+S writes the file of the tab shown. A copy has no file: its Ctrl+S asks where, and the file saved is the copy's from then on (Save as too), while the first tab keeps its own."""
    page.add_init_script("window.openedDrawFile = 'C:/g/first.ddviz.json';")
    in_window(page)
    expect(add_button(page)).to_be_enabled()
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    first = "C:/g/first.ddviz.json"
    assert save_key(page, "Control+s") == [first]
    duplicate(page, "Graph 1", "Graph 2")
    # The window's dialog writes `window.savePath`, by default this one.
    picked = "C:/graphs/graph.ddviz.json"
    assert save_key(page, "Control+s")[-1] is None
    assert save_key(page, "Control+s")[-1] == picked
    page.evaluate("window.savePath = 'C:/g/two.json'")
    assert save_key(page, "Control+Shift+s")[-1] == picked
    assert save_key(page, "Control+s")[-1] == "C:/g/two.json"
    show(page, "Graph 1")
    assert save_key(page, "Control+s")[-1] == first
    expect(page.locator(TOAST).last).to_contain_text("Saved the drawing settings (first.ddviz.json)")
    assert errors == []


# A flag of the file of the drawing settings that the data lacks.
FILE_FLAG = {"kind": "condition", "column": "x", "op": "ge", "value": 0, "labels": [">= 0", "< 0"], "name": "x_ge_0"}


def file_tab(page: Page) -> dict:
    """Return what the window answers for a file of the drawing settings of the graph's data, of x by y drawn now on the tab shown, with a flag the data lacks (`_App.pick_open`'s ``tab``)."""
    content = json.loads(page.evaluate("window.ddvizDrawFile()"))
    return {
        "settings": content["settings"],
        "columns": content["columns"],
        "flags": [FILE_FLAG],
        "name": "saved",
        "path": "C:/g/saved.ddviz.json",
        "file": "saved.ddviz.json",
    }


def test_a_file_of_the_same_data_opens_in_a_new_tab(tabs_page: Page) -> None:
    """The window is told the graph's data and that the tabs are not full; a file of the same data opens without a question in a new tab at the end, named after it, with its graph as its first step and its flag made for every tab; Ctrl+S writes that file."""
    page = tabs_page
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    answer = file_tab(page)
    add_tab(page)
    page.evaluate("(answer) => { window.pickAnswer = { tab: answer }; }", answer)
    with page.expect_request("**/api/plot"):
        open_item(page, "File", "Open files…")
    expect(tab_list(page)).to_have_count(3)
    expect(tab(page, "saved")).to_have_attribute("aria-selected", "true")
    wait_idle(page)
    assert tab_names(page) == ["Graph 1", "Graph 2", "saved"]
    assert chip_names(page, "x") == ["x"]
    assert chip_names(page, "y") == ["y"]
    expect(page.locator("#titlebar").get_by_role("button", name="Undo (Ctrl+Z)")).to_be_disabled()
    expect(page.locator('#columns .column[data-name="x_ge_0"]')).to_have_count(1)
    expect(ask_dialog(page)).to_have_count(0)
    here = page.evaluate("window.pickHere")
    assert here["full"] is False
    assert here["source"]["paths"][0].endswith("tabs.parquet")
    assert (here["source"]["recursive"], here["source"]["join"], here["source"]["flags"]) == (False, None, [])
    assert save_key(page, "Control+s")[-1] == "C:/g/saved.ddviz.json"
    assert calls(page) == ["pick_open:file", "save_draw_file"]
    # The flag is the data's: the other tabs list it too.
    show(page, "Graph 2")
    expect(page.locator('#columns .column[data-name="x_ge_0"]')).to_have_count(1)
    assert errors == []


def test_a_flag_removed_and_made_again_by_a_file_is_applied(tabs_page: Page) -> None:
    """A file whose flag was removed on the page makes it again, and its new tab holds the flag where the file placed it."""
    page = tabs_page
    errors = watch_errors(page)
    create(page, "x", "0")
    made(page, "x_ge_0")
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "x_ge_0", "color")
    answer = file_tab(page)
    open_menu(page, "x_ge_0")
    item(page, "Delete flag").click()
    with page.expect_request("**/api/plot"):
        page.locator("#flag-delete .flag-delete").click()
    wait_idle(page)
    expect(page.locator('#columns .column[data-name="x_ge_0"]')).to_have_count(0)
    page.evaluate("(answer) => { window.pickAnswer = { tab: answer }; }", answer)
    open_item(page, "File", "Open files…")
    expect(tab(page, "saved")).to_have_attribute("aria-selected", "true")
    wait_idle(page)
    expect(page.locator('#columns .column[data-name="x_ge_0"]')).to_have_count(1)
    assert chip_names(page, "color") == ["x_ge_0"]
    assert errors == []


@pytest.mark.parametrize("settings", [Settings(plot=PlotSettings(max_tabs=2))])
def test_a_file_of_the_same_data_at_the_limit_of_tabs_does_not_open(tabs_page: Page) -> None:
    """At the limit, the window is told the tabs are full; a file of the same data opens no tab, and the page tells to close one."""
    page = tabs_page
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    answer = file_tab(page)
    add_tab(page)
    page.evaluate("(answer) => { window.pickAnswer = { tab: answer }; }", answer)
    open_item(page, "File", "Open files…")
    expect(page.locator(TOAST).last).to_contain_text('Close a tab first to open "saved.ddviz.json".')
    assert page.evaluate("window.pickHere.full") is True
    assert tab_names(page) == ["Graph 1", "Graph 2"]
    expect(page.locator('#columns .column[data-name="x_ge_0"]')).to_have_count(0)
    assert errors == []


# ---- the Table tab (Issue #796) ----


def table_registrations(page: Page) -> list[list[dict[str, Any]]]:
    """Collect the filters of each registration of the table of every row (`POST /api/table/all`) from now on."""
    sent: list[list[dict[str, Any]]] = []
    page.on("request", lambda r: sent.append(r.post_data_json["filters"]) if r.url.endswith("/api/table/all") else None)
    return sent


def tick_table(page: Page, column: str, levels: list[str]) -> None:
    """Tick levels of a card on the Table tab (in one commit) and wait until its table registers them and shows its rows."""
    with page.expect_response("**/api/table/all"):
        for level in levels:
            box(page, column, level).check()
    expect(page.locator("#table .dt-large-cell").first).to_be_visible()


def show_table(page: Page) -> None:
    """Click the Table tab and wait until its table of every row is read."""
    table_tab(page).click()
    expect(table_tab(page)).to_have_attribute("aria-selected", "true")
    expect(page.locator("#table .dt-large-cell").first).to_be_visible()


def rect(locator: Locator) -> list[float]:
    """Return the left, top, width and height of `locator`, rounded to 0.5px."""
    box = locator.bounding_box()
    return [round(box[key] * 2) / 2 for key in ("x", "y", "width", "height")]


def test_the_table_tab_is_first_and_neither_closes_nor_renames_nor_moves(tabs_page: Page) -> None:
    """The first tab is the Table tab: its icon alone, without ×; a right click opens no menu and a double click no box; a graph tab dragged to the far left goes right of it."""
    page = tabs_page
    add_tab(page)
    first = page.locator('#titlebar [role="tab"]').first
    expect(first).to_have_attribute("aria-label", "Table")
    expect(first).to_have_attribute("title", "Table")
    assert first.inner_text() == ""
    expect(first.locator("svg")).to_have_count(1)
    expect(first.locator(".titlebar-tab-close")).to_have_count(0)
    first.click(button="right")
    first.dblclick()
    expect(page.locator(".tab-menu")).to_have_count(0)
    expect(page.locator("#titlebar .titlebar-tab-input")).to_have_count(0)
    drag_tab(page, "Graph 2", onto_table(page, "Graph 2"))
    assert row_labels(page) == ["Table", "Graph 2", "Graph 1"]


def test_load_in_the_window_starts_on_the_table_tab(loaded_page: Page) -> None:
    """Loaded in the window, the page shows the Table tab, `Graph 1` right of it, and the table of every row over the whole builder; the bar has no table button nor the line above it."""
    page = loaded_page
    expect(table_tab(page)).to_have_attribute("aria-selected", "true")
    expect(tab(page, "Graph 1")).to_have_attribute("aria-selected", "false")
    assert row_labels(page) == ["Table", "Graph 1"]
    expect(page.locator("#table .dt-large-cell").first).to_be_visible()
    assert rect(page.locator("#table")) == rect(page.locator("#builder"))
    expect(page.locator("#activity .activity-table")).to_be_hidden()
    expect(page.locator("#activity .activity-separator")).to_be_hidden()


def test_the_table_tab_shows_every_row_over_the_builder_without_aggregating(tabs_page: Page) -> None:
    """One click on the Table tab shows the table of every row over the whole builder, without ▲ nor ▼, and nothing is aggregated until the graph is shown again."""
    page = tabs_page
    place(page, "x", "x")
    place(page, "y", "y")
    sent = aggregations(page)
    show_table(page)
    table = page.locator("#table")
    assert rect(table) == rect(page.locator("#builder"))
    expect(table.locator(".table-up")).to_be_hidden()
    expect(table.locator(".table-down")).to_be_hidden()
    expect_menu_off(page)
    assert sent == []
    show(page, "Graph 1")
    expect(table).to_be_hidden()
    assert chip_names(page, "y") == ["y"]


def test_the_table_tab_keeps_its_own_filters_and_its_registration(tabs_page: Page) -> None:
    """The Table tab's filters are its own: its table registers them alone, each tab shows its own cards again, and the Table tab shown again with the same filters registers nothing."""
    page = tabs_page
    place(page, "x", "x")
    place(page, "y", "y")
    drop_on_filters(page, column(page, "g"), 1)
    tick(page, "g", ["a"])
    show_table(page)
    expect(page.locator(".filter-card")).to_have_count(0)
    registered = table_registrations(page)
    drop_on_filters(page, column(page, "z"), 1)
    drop_on_filters(page, column(page, "g"), 2)
    tick_table(page, "g", ["b"])
    assert registered[-1] == [{"column": "g", "levels": ["b"]}]

    show(page, "Graph 1")
    expect(page.locator(".filter-card .filter-card-name")).to_have_text(["g"])
    expect(box(page, "g", "a")).to_be_checked()
    expect(box(page, "g", "b")).not_to_be_checked()
    count = len(registered)
    show_table(page)
    expect(page.locator(".filter-card .filter-card-name")).to_have_text(["z", "g"])
    expect(box(page, "g", "b")).to_be_checked()
    expect(box(page, "g", "a")).not_to_be_checked()
    assert len(registered) == count


def test_the_table_tab_has_no_undo_favorites_save_nor_elements(tabs_page: Page) -> None:
    """On the Table tab, a filter card is no step: undo, redo, the favorites and the graph's elements are off, Ctrl+Z leaves the card, and `Save drawing settings` is off and Ctrl+S saves nothing."""
    page = tabs_page
    place(page, "x", "x")
    place(page, "y", "y")
    show_table(page)
    drop_on_filters(page, column(page, "g"), 1)
    titlebar = page.locator("#titlebar")
    expect(titlebar.get_by_role("button", name="Undo (Ctrl+Z)")).to_be_disabled()
    expect(titlebar.get_by_role("button", name="Redo (Ctrl+Y)")).to_be_disabled()
    expect(page.get_by_role("button", name="Favorites", exact=True)).to_be_disabled()
    elements = page.locator("#elements button")
    for i in range(elements.count()):
        expect(elements.nth(i)).to_be_disabled()
    page.evaluate("document.activeElement?.blur()")
    page.keyboard.press("Control+z")
    page.keyboard.press("Control+s")
    expect(page.locator(".filter-card")).to_have_count(1)
    open_item(page, "File")
    popup = page.locator(".titlebar-popup").nth(1)
    expect(popup.locator(".titlebar-item").filter(has_text=re.compile(r"^Save drawing settings(Ctrl|$)"))).to_be_disabled()
    page.keyboard.press("Escape")
    page.keyboard.press("Escape")
    assert "save_draw_file" not in calls(page)

    show(page, "Graph 1")
    expect(titlebar.get_by_role("button", name="Undo (Ctrl+Z)")).to_be_enabled()
    expect(page.locator('#elements button[data-element="points"]')).to_be_enabled()


@pytest.mark.parametrize("settings", [Settings(plot=PlotSettings(max_tabs=3))])
def test_the_table_tab_does_not_count_toward_the_limit(tabs_page: Page) -> None:
    """With `plot.max_tabs` of 3, three graph tabs are made beside the Table tab before `+` turns off."""
    page = tabs_page
    add_tab(page)
    add_tab(page)
    expect(add_button(page)).to_be_disabled()
    expect(add_button(page)).to_have_attribute("title", "Up to 3 tabs (plot.max_tabs)")
    assert row_labels(page) == ["Table", "Graph 1", "Graph 2", "Graph 3"]


def steps_shown(page: Page) -> int:
    """Return how many steps undo can go back from the graph tab shown, by pressing Undo until it turns off and Redo as many times back."""
    undo = page.locator("#titlebar").get_by_role("button", name="Undo (Ctrl+Z)")
    redo = page.locator("#titlebar").get_by_role("button", name="Redo (Ctrl+Y)")
    count = 0
    while undo.is_enabled():
        undo.click()
        wait_idle(page)
        count += 1
    for _ in range(count):
        redo.click()
        wait_idle(page)
    return count


def test_the_filters_of_the_table_tab_go_to_the_graph_tabs(tabs_page: Page) -> None:
    """From the Table tab, `Apply filters to all tabs` puts its filters on the two graph tabs, a step of each; from a graph tab, they replace the Table tab's, which registers them once shown."""
    page = tabs_page
    place(page, "x", "x")
    place(page, "y", "y")
    add_tab(page)
    place(page, "x", "x")
    place(page, "w", "y")
    before = [steps_shown(page)]
    show(page, "Graph 1")
    before.insert(0, steps_shown(page))
    show_table(page)
    drop_on_filters(page, column(page, "g"), 1)
    tick_table(page, "g", ["c"])
    filter_action(page).click()
    expect(page.locator(TOAST).filter(has_text="Applied the filters to 2 tabs")).to_have_count(1)
    for name, steps in zip(("Graph 1", "Graph 2"), before, strict=True):
        show(page, name)
        expect(box(page, "g", "c")).to_be_checked()
        expect(box(page, "g", "a")).not_to_be_checked()
        assert steps_shown(page) == steps + 1

    # From Graph 2, the filters of g = a replace the Table tab's.
    page.locator(TOAST).first.wait_for(state="detached")
    box(page, "g", "c").uncheck()
    tick(page, "g", ["a"])
    filter_action(page).click()
    expect(page.locator(TOAST).filter(has_text="Applied the filters to 2 tabs")).to_have_count(1)
    registered = table_registrations(page)
    show_table(page)
    expect(box(page, "g", "a")).to_be_checked()
    expect(box(page, "g", "c")).not_to_be_checked()
    assert registered == [[{"column": "g", "levels": ["a"]}]]


def test_the_graph_tabs_table_shows_the_selected_rows_only(tabs_page: Page) -> None:
    """In the window, a graph tab's drawer shows a box's selected rows and hides once it is cleared; the bar has no table button to show every row there."""
    page = tabs_page
    expect(page.locator("#activity .activity-table")).to_be_hidden()
    expect(page.locator("#activity .activity-separator")).to_be_hidden()
    place(page, "x", "x")
    place(page, "y", "y")
    drag_box(page, -60, -60, 120)
    expect(page.locator("#table")).to_be_visible()
    stage = page.locator("#stage").bounding_box()
    with page.expect_request(lambda r: "/api/selection" in r.url and r.method == "DELETE"):
        page.mouse.click(stage["x"] + stage["width"] / 2 - 150, stage["y"] + stage["height"] / 2 - 100)
    expect(page.locator("#table")).to_be_hidden()
