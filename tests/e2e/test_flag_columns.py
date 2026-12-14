"""E2E: the flag columns (Issue #387, #403): made from the column menu, placed as any column, removed with the settings that use them, and taken out of the steps of undo and the favorites applied after."""

from __future__ import annotations

import json
from datetime import date, timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Locator, Page, expect

from tests.e2e.test_all_rows_table import press_table
from tests.e2e.test_app_menu import in_window
from tests.e2e.test_column_menu import item, open_menu
from tests.e2e.test_favorites import close_menu, rows, save
from tests.e2e.test_favorites import open_menu as open_favorites
from tests.e2e.test_scatter import place, wait_idle, watch_errors
from tests.e2e.test_selection_table import expect_table_columns
from tests.e2e.test_undo import chip_names, plots, x_and_y

pytestmark = pytest.mark.e2e

FLAG = "Temperature_ge_10"
LEGEND_NAMES = "#legend .legend-item .legend-name"


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Write x and y, a temperature on both sides of 10, a label and a day."""
    rng = np.random.default_rng(0)
    n = 400
    frame = pl.DataFrame(
        {
            "x": rng.normal(0, 1, n),
            "y": rng.normal(0, 1, n),
            "Temperature": rng.uniform(0, 20, n),
            "label": rng.choice(["a", "b"], n),
            "day": [date(2026, 1, 1) + timedelta(days=i % 30) for i in range(n)],
        }
    )
    path = tmp_path / "flags.parquet"
    frame.write_parquet(path)
    return path


def dialog(page: Page) -> Locator:
    """Return the dialog that makes a flag."""
    return page.locator("#flag")


def create(page: Page, column: str, value: str, *, enter: bool = True) -> None:
    """Open `Create flag…` of `column`, keep `>=` and enter `value`; Enter or Create sends it."""
    open_menu(page, column)
    item(page, "Create flag…").click()
    expect(dialog(page)).to_be_visible()
    field = dialog(page).locator(".flag-value")
    field.fill(value)
    if enter:
        field.press("Enter")
    else:
        dialog(page).locator(".flag-create").click()


def listed(page: Page) -> Locator:
    """Return the rows of the column list."""
    return page.locator("#columns .column")


def made(page: Page, name: str) -> None:
    """Wait for the flag `name` to be made and listed last."""
    expect(dialog(page)).not_to_be_visible()
    expect(page.locator("#toasts .toast").filter(has_text=f"Created flag column: {name}")).to_have_count(1)
    expect(listed(page).last).to_have_attribute("data-name", name)


def test_a_flag_is_made_listed_and_colors_the_graph(app_page: Page) -> None:
    """The name field is the name made; the flag comes last with its mark, among the categorical columns and alone on the flag tab; on Color its levels are the conditions; a value that is no number and the same flag again are refused in the dialog."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    open_menu(page, "Temperature")
    item(page, "Create flag…").click()
    root = dialog(page)
    expect(root.locator(".flag-op")).to_have_value("ge")
    root.locator(".flag-value").fill("abc")
    expect(root.locator(".flag-value-error")).to_have_text("Enter a number")
    expect(root.locator(".flag-create")).to_be_disabled()
    root.locator(".flag-value").fill("10")
    expect(root.locator(".flag-name")).to_have_value(FLAG)
    root.locator(".flag-value").press("Enter")
    made(page, FLAG)
    mark = listed(page).last.locator(".flag")
    # The flag icon of the tab of the added columns, faint and without a frame (Issue #676).
    expect(mark).to_have_text("")
    expect(mark.locator("svg")).to_have_count(1)
    tab = page.locator('.column-kinds [data-kind="added"] svg path')
    expect(mark.locator("svg path")).to_have_attribute("d", tab.get_attribute("d"))
    expect(mark).to_have_css("border-top-style", "none")
    faint = page.evaluate("() => getComputedStyle(document.documentElement).getPropertyValue('--text-faint').trim()")
    expect(mark).to_have_css("color", page.evaluate(
        "(c) => { const e = document.createElement('span'); e.style.color = c; document.body.append(e);"
        " const v = getComputedStyle(e).color; e.remove(); return v; }",
        faint,
    ))
    expect(mark).to_have_attribute("title", "Flag: Temperature >= 10")
    page.locator("#columns [data-kind]").filter(has_text="Categorical").click()
    expect(listed(page).filter(has=page.get_by_text("x", exact=True))).to_have_count(0)
    expect(listed(page).filter(has_text=FLAG)).to_have_count(1)
    page.locator('#columns [data-kind="added"]').click()
    expect(listed(page)).to_have_count(1)
    expect(listed(page)).to_have_attribute("data-name", FLAG)
    page.locator("#columns [data-kind]").filter(has_text="All").click()
    # The numeric columns are listed again before the flag is right-clicked.
    expect(listed(page).filter(has=page.get_by_text("x", exact=True))).to_have_count(1)

    with page.expect_response("**/api/plot"):
        open_menu(page, FLAG)
        item(page, "Add to Color").click()
    wait_idle(page)
    expect(page.locator(LEGEND_NAMES)).to_have_text(["< 10", ">= 10"])

    create(page, "Temperature", "10.0", enter=False)
    expect(root.locator(".flag-error")).to_have_text(f"The same flag already exists: {FLAG}")
    expect(root).to_be_visible()
    page.keyboard.press("Escape")
    expect(root).not_to_be_visible()
    assert errors == []


def place_flag(page: Page) -> None:
    """Draw x and y with the flag on Color and in a filter card."""
    x_and_y(page)
    create(page, "Temperature", "10")
    made(page, FLAG)
    with page.expect_response("**/api/plot"):
        open_menu(page, FLAG)
        item(page, "Add to Color").click()
    wait_idle(page)
    open_menu(page, FLAG)
    item(page, "Add to Local filter").click()
    expect(page.locator("#filters .filter-card")).to_have_count(1)


def test_a_flag_in_use_is_removed_once_confirmed(app_page: Page) -> None:
    """The confirmation names Color and Local filter; Cancel changes nothing; Delete takes the flag out of both and draws again; a flag in no place goes without asking."""
    page = app_page
    errors = watch_errors(page)
    place_flag(page)
    confirm = page.locator("#flag-delete")
    open_menu(page, FLAG)
    item(page, "Delete flag").click()
    expect(confirm.locator(".flag-delete-text")).to_have_text(
        f"Deleting {FLAG} also removes it from these settings that use it: Color, Local filter"
    )
    confirm.locator(".flag-delete-cancel").click()
    expect(confirm).not_to_be_visible()
    assert chip_names(page, "color") == [FLAG]
    expect(listed(page).filter(has_text=FLAG)).to_have_count(1)

    open_menu(page, FLAG)
    item(page, "Delete flag").click()
    with page.expect_request("**/api/plot") as request:
        confirm.locator(".flag-delete").click()
    assert request.value.post_data_json["encoding"].get("color") is None
    wait_idle(page)
    assert chip_names(page, "color") == []
    expect(page.locator("#filters .filter-card")).to_have_count(0)
    expect(listed(page).filter(has_text=FLAG)).to_have_count(0)

    create(page, "Temperature", "5")
    made(page, "Temperature_ge_5")
    open_menu(page, "Temperature_ge_5")
    item(page, "Delete flag").click()
    expect(listed(page).filter(has_text="Temperature_ge_5")).to_have_count(0)
    expect(confirm).not_to_be_visible()
    assert errors == []


def test_the_table_shown_follows_a_flag_made_and_removed(loaded_page: Page) -> None:
    """With the table of every row Load opens shown, a flag made comes last in it and a flag removed leaves it, without opening the table again (Issue #730)."""
    page = loaded_page
    errors = watch_errors(page)
    expect_table_columns(page, 5, "day")
    create(page, "Temperature", "10")
    made(page, FLAG)
    expect_table_columns(page, 6, FLAG)

    open_menu(page, FLAG)
    item(page, "Delete flag").click()
    expect(listed(page).filter(has_text=FLAG)).to_have_count(0)
    expect_table_columns(page, 5, "day")
    assert errors == []


def test_a_flag_made_while_the_table_is_hidden_reads_it_once_shown(app_page: Page) -> None:
    """With the table hidden, a flag made sends no request of the table; the table opened next has the flag last (Issue #730)."""
    page = app_page
    asked: list[str] = []
    page.on("request", lambda request: asked.append(request.url) if "/api/table/" in request.url else None)
    create(page, "Temperature", "10")
    made(page, FLAG)
    # The page follows the flag made once the column list is read again,
    # before the next frame.
    page.evaluate("() => new Promise((done) => requestAnimationFrame(() => done()))")
    assert asked == []

    press_table(page)
    expect_table_columns(page, 6, FLAG)


@pytest.mark.parametrize("desktop", [True])
def test_steps_and_favorites_with_a_flag_removed_go_without_it(app_page: Page) -> None:
    """Undo to a step of the flag removed, and a favorite of it, draw without it and tell so in a toast."""
    page = app_page
    # The buttons of undo, redo and the favorites are the window's (Issue #521).
    in_window(page)
    x_and_y(page)
    create(page, "Temperature", "10")
    made(page, FLAG)
    with page.expect_response("**/api/plot"):
        open_menu(page, FLAG)
        item(page, "Add to Color").click()
    wait_idle(page)
    save(page)
    close_menu(page)
    open_menu(page, FLAG)
    item(page, "Delete flag").click()
    with page.expect_response("**/api/plot"):
        page.locator("#flag-delete .flag-delete").click()
    wait_idle(page)
    told = page.locator("#toasts .toast").filter(has_text=f"Removed the deleted flag columns: {FLAG}")
    bodies = plots(page)

    # Both draw what is shown: x and y without Color, with nothing to plot again.
    page.evaluate("document.activeElement?.blur()")
    page.keyboard.press("Control+z")
    expect(told).to_have_count(1)
    wait_idle(page)
    assert chip_names(page, "color") == []
    assert all(body["encoding"].get("color") is None for body in bodies)
    told.get_by_role("button", name="Close").click()
    expect(told).to_have_count(0)

    # Another step first: the favorite is not the step shown.
    place(page, "label", "symbol")
    open_favorites(page)
    rows(page).first.click()
    expect(told).to_have_count(1)
    wait_idle(page)
    assert chip_names(page, "color") == []
    assert chip_names(page, "symbol") == []
    assert all(body["encoding"].get("color") is None for body in bodies)


def test_steps_applied_without_a_flag_keep_the_steps_after_them(app_page: Page) -> None:
    """Undo past a step drawn again without the flag removed leaves the history as it was: redo goes back to the steps after it."""
    page = app_page
    x_and_y(page)
    create(page, "Temperature", "10")
    made(page, FLAG)
    with page.expect_response("**/api/plot"):
        open_menu(page, FLAG)
        item(page, "Add to Color").click()
    wait_idle(page)
    place(page, "label", "symbol")
    open_menu(page, FLAG)
    item(page, "Delete flag").click()
    with page.expect_response("**/api/plot"):
        page.locator("#flag-delete .flag-delete").click()
    wait_idle(page)
    assert (chip_names(page, "color"), chip_names(page, "symbol")) == ([], ["label"])

    page.evaluate("document.activeElement?.blur()")
    # The step of label on Symbol, without the flag: what is drawn.
    page.keyboard.press("Control+z")
    wait_idle(page)
    # The step of the flag on Color alone, drawn again with neither.
    with page.expect_request("**/api/plot"):
        page.keyboard.press("Control+z")
    wait_idle(page)
    assert (chip_names(page, "color"), chip_names(page, "symbol")) == ([], [])
    # The drawing settings saved are those shown, without the flag the step keeps.
    saved = json.loads(page.evaluate("window.ddvizDrawFile()"))
    assert saved["settings"]["zones"]["encoding"]["color"] is None
    assert FLAG not in saved["columns"]
    # Made again, the flag does not come back into what is shown and saved.
    create(page, "Temperature", "10")
    made(page, FLAG)
    assert chip_names(page, "color") == []
    saved = json.loads(page.evaluate("window.ddvizDrawFile()"))
    assert saved["settings"]["zones"]["encoding"]["color"] is None

    page.evaluate("document.activeElement?.blur()")
    with page.expect_request("**/api/plot") as request:
        page.keyboard.press("Control+y")
    assert request.value.post_data_json["encoding"]["symbol"] == "label"
    wait_idle(page)
    # The flag made again: the step after takes it back on Color.
    assert (chip_names(page, "color"), chip_names(page, "symbol")) == ([FLAG], ["label"])
    # Back to the step drawn without the flag before: applied as it is now,
    # it shows and saves the flag made again.
    with page.expect_request("**/api/plot"):
        page.keyboard.press("Control+z")
    wait_idle(page)
    assert chip_names(page, "color") == [FLAG]
    saved = json.loads(page.evaluate("window.ddvizDrawFile()"))
    assert saved["settings"]["zones"]["encoding"]["color"] == FLAG


# ---- other columns, ranges, values and names (Issue #403) ----


def open_dialog(page: Page, column: str) -> Locator:
    """Open `Create flag…` of `column` and return the dialog."""
    open_menu(page, column)
    item(page, "Create flag…").click()
    expect(dialog(page)).to_be_visible()
    return dialog(page)


def color_by(page: Page, name: str) -> None:
    """Put the column `name` on Color and wait for the plot."""
    with page.expect_response("**/api/plot"):
        open_menu(page, name)
        item(page, "Add to Color").click()
    wait_idle(page)


def test_a_date_range_by_text_and_slider_and_a_label_by_its_candidate(app_page: Page) -> None:
    """A date column takes a range typed as text and moved on its slider, and opens the browser's picker; a categorical column takes a level among its candidates, with values and a name typed in; each colors the graph."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    page.evaluate("HTMLInputElement.prototype.showPicker = function () { window.picked = this.type; }")
    root = open_dialog(page, "day")
    root.locator(".flag-op").select_option("between")
    fields = root.locator(".flag-value")
    fields.nth(0).fill("2026-01-05")
    root.locator(".flag-picker").first.click()
    assert page.evaluate("window.picked") == "date"
    thumbs = root.locator(".flag-slider input[type=range]")
    expect(thumbs).to_have_count(2)
    thumbs.nth(1).evaluate("(thumb) => { thumb.value = thumb.max; thumb.dispatchEvent(new Event('input')); }")
    expect(fields.nth(1)).to_have_value("2026-01-30")
    name = "day_between_2026-01-05_2026-01-30"
    expect(root.locator(".flag-name")).to_have_value(name)
    root.locator(".flag-create").click()
    made(page, name)
    color_by(page, name)
    expect(page.locator(LEGEND_NAMES)).to_have_text(["in [2026-01-05, 2026-01-30]", "not in [2026-01-05, 2026-01-30]"])

    root = open_dialog(page, "label")
    expect(root.locator(".flag-op")).to_have_value("eq")
    root.locator(".flag-value").fill("a")
    root.locator(".flag-candidate").filter(has_text="a").click()
    expect(root.locator(".flag-name")).to_have_value("label_eq_a")
    root.locator(".flag-held").fill("mine")
    root.locator(".flag-other").fill("others")
    root.locator(".flag-name").fill("is_mine")
    root.locator(".flag-name").press("Enter")
    made(page, "is_mine")
    expect(listed(page).last.locator(".flag")).to_have_attribute("title", "Flag: label mine")
    color_by(page, "is_mine")
    expect(page.locator(LEGEND_NAMES)).to_have_text(["mine", "others"])
    assert errors == []
