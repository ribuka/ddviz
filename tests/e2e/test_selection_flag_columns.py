"""E2E: the flags of the selected rows (Issue #464): made from the plot's menu after a box, placed on Color, then painted over from the table's bar, which plots the graph again with no step of undo."""

from __future__ import annotations

import re
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.test_app_menu import in_window
from tests.e2e.test_column_menu import item, open_menu
from tests.e2e.test_line_element import at
from tests.e2e.test_plot_image_copy import open_menu as open_plot_menu
from tests.e2e.test_scatter import wait_idle, watch_errors
from tests.e2e.test_undo import REDO, UNDO, plots, x_and_y

pytestmark = pytest.mark.e2e

LEGEND_NAMES = "#legend .legend-item .legend-name"
#: The side of the grid of points: x and y 0 to 19.
SIDE = 20


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Write the points of a 20 × 20 grid, one row each."""
    frame = pl.DataFrame({"x": [float(i % SIDE) for i in range(SIDE**2)], "y": [float(i // SIDE) for i in range(SIDE**2)]})
    path = tmp_path / "grid.parquet"
    frame.write_parquet(path)
    return path


def select(page: Page, corner: tuple[float, float], other: tuple[float, float]) -> int:
    """Select the rows in a box between two data points with Box Select; return the rows the table counts, once the server holds the layer."""
    page.evaluate("Plotly.relayout('plot', {dragmode: 'select'})")
    a, b = at(page, *corner), at(page, *other)
    with page.expect_response("**/api/selection"):
        page.mouse.move(a["x"], a["y"])
        page.mouse.down()
        page.mouse.move(b["x"], b["y"], steps=5)
        page.mouse.up()
    # Enabled once the layer came and the table shows its rows.
    expect(page.locator("#table .table-flag")).to_be_enabled()
    title = page.locator("#table .table-title")
    expect(title).to_have_text(re.compile(r"選んだ行：[\d,]+ 行"))
    return int(title.text_content().removeprefix("選んだ行：").removesuffix(" 行").replace(",", ""))


def summary(page: Page, column: str) -> dict[str, int]:
    """Return the rows of each value of `column` (the filter pane's summary)."""
    found = page.evaluate("async (c) => (await fetch(`/api/summary?column=${encodeURIComponent(c)}`)).json()", column)
    return dict(map(tuple, found["levels"]))


def dialog_done(page: Page, toast: str) -> None:
    """Wait for the dialog to close with the toast `toast`."""
    expect(page.locator("#selection-flag")).not_to_be_visible()
    expect(page.locator("#toasts .toast").filter(has_text=toast)).to_have_count(1)


def menu_entry(page: Page) -> Locator:
    """Return the item of the open plot's menu that makes a flag of the selected rows."""
    return page.locator(".plot-menu .scale-menu-item", has_text="Create flag from selection…")


def make_from_menu(page: Page) -> int:
    """Check the plot's menu off without a selection, select a box of 16 rows and make its flag from the menu with the defaults; return its rows."""
    open_plot_menu(page)
    expect(menu_entry(page)).to_be_disabled()
    expect(menu_entry(page)).to_have_attribute("title", "範囲選択がありません")
    page.keyboard.press("Escape")
    rows = select(page, (1.5, 1.5), (5.5, 5.5))
    assert rows == 16
    expect(page.locator("#table .table-flag")).to_have_attribute("title", "選んだ行からフラグ列を作る")
    open_plot_menu(page)
    expect(menu_entry(page)).to_be_enabled()
    menu_entry(page).click()
    root = page.locator("#selection-flag")
    expect(root).to_be_visible()
    root.get_by_role("textbox", name="選んだ行").press("Enter")
    dialog_done(page, "フラグ列を作りました：selection")
    row = page.locator("#columns .column").last
    expect(row).to_have_attribute("data-name", "selection")
    expect(row.locator(".flag")).to_have_attribute("title", "範囲選択（1 回）")
    return rows


@pytest.mark.parametrize("desktop", [True])
def test_a_flag_of_a_box_colors_and_painting_over_plots_again(app_page: Page) -> None:
    """The plot's menu makes the flag of a box, which colors the graph with the box's rows; another box painted over from the table's bar plots the graph once, with a third level and the buttons of undo as they were."""
    page = app_page
    # The buttons of undo, redo and the favorites are the window's (Issue #521).
    in_window(page)
    errors = watch_errors(page)
    x_and_y(page)
    first = make_from_menu(page)
    flag = page.locator("#table .table-flag")
    root = page.locator("#selection-flag")
    row = page.locator("#columns .column").last

    with page.expect_response("**/api/plot"):
        open_menu(page, "selection")
        item(page, "Add to Color").click()
    wait_idle(page)
    expect(page.locator(LEGEND_NAMES)).to_have_text(["selected", "unselected"])
    assert summary(page, "selection") == {"selected": first, "unselected": SIDE**2 - first}

    second = select(page, (10.5, 10.5), (14.5, 13.5))
    assert second == 12
    undo, redo = (page.get_by_role("button", name=name) for name in (UNDO, REDO))
    before = [undo.is_disabled(), redo.is_disabled()]
    flag.click()
    expect(root).to_be_visible()
    root.get_by_role("textbox", name="Name").fill("selection")
    expect(root.locator(".selection-flag-merge")).to_have_text("selection に塗り重ねます")
    expect(root.get_by_role("textbox", name="選ばなかった行")).to_be_disabled()
    root.get_by_role("textbox", name="選んだ行").fill("B")
    sent = plots(page)
    with page.expect_response("**/api/plot"):
        root.get_by_role("button", name="Merge").click()
    dialog_done(page, "フラグ列に塗り重ねました：selection")
    wait_idle(page)
    expect(page.locator(LEGEND_NAMES)).to_have_text(["B", "selected", "unselected"])
    assert len(sent) == 1
    assert sent[0]["encoding"]["color"] == "selection"
    assert [undo.is_disabled(), redo.is_disabled()] == before
    assert summary(page, "selection") == {"B": second, "selected": first, "unselected": SIDE**2 - first - second}
    expect(row.locator(".flag")).to_have_attribute("title", "範囲選択（2 回）")
    # The plot dropped the selection: the item is off again.
    open_plot_menu(page)
    expect(menu_entry(page)).to_be_disabled()
    page.keyboard.press("Escape")
    assert errors == []
