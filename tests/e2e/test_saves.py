"""E2E: the saves of the plot's data show their progress and end in a toast, with a cancel button, the file's actions and a history (Issue #194).

The page's side only: the export is held or answered by routes where its
timing matters; the server's cancel and its 409 of the table's pages are
tested in ``tests/server/test_app.py``. The window's transfer is played by
calling ``window.ddvizSaveProgress`` and ``window.ddvizSaved`` as
``ddviz.desktop.downloads`` does; WebView2 itself is not in these tests.
"""

from __future__ import annotations

import re
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Locator, Page, Route, expect

from tests.e2e.test_axis_freeze import add_filter as add_range_filter
from tests.e2e.test_axis_freeze import hold as hold_requests
from tests.e2e.test_axis_freeze import set_range
from tests.e2e.test_color_levels import add_filter as add_levels_filter
from tests.e2e.test_color_levels import box, tick
from tests.e2e.test_kept_ranges import settle, zoom
from tests.e2e.test_scatter import box_select, place, wait_idle
from tests.e2e.test_selection_table import selected_rows, table_index
from tests.waits import pump

pytestmark = pytest.mark.e2e

# The export of a plot's data (`POST /api/plot-data/{task}`), not its cancel.
PLOT_DATA = re.compile(r"/api/plot-data/\d+$")
# The plot bar's save button, whatever it saves (its title says which).
SAVE_BUTTON = '#plot-bar [title$="(CSV / Parquet)"]'


def open_menu(page: Page) -> Locator:
    """Open the save menu of the plot bar and return it: of the plot's rows, or of the selected rows while there is a selection (Issue #662).

    The toasts lie over the plot bar at the top right, a save's for as long
    as it runs: the click is dispatched to the button (`test_scatter.py`
    clicks it).
    """
    page.locator(SAVE_BUTTON).dispatch_event("click")
    menu = page.locator(".data-menu")
    expect(menu).to_be_visible()
    return menu


def draw(page: Page) -> None:
    """Draw y over x."""
    place(page, "x", "x")
    place(page, "y", "y")


def hold(page: Page) -> list[Route]:
    """Hold the exports: their routes are returned to be answered by the test."""
    held: list[Route] = []
    page.route(PLOT_DATA, lambda route: held.append(route))
    return held


def held_one(page: Page, held: list[Route]) -> Route:
    """Wait until an export is held and return it."""
    for _ in range(100):
        if held:
            return held.pop(0)
        pump(page, 50)
    raise AssertionError("no export was held")


def test_a_save_shows_its_progress_and_is_cancelled_from_its_toast(app_page: Page) -> None:
    """A format closes the menu and shows the save's toast instead of a cover; the graph can be used and no other save starts meanwhile; its cancel sends the export's token and ends the toast."""
    page = app_page
    draw(page)
    held = hold(page)
    menu = open_menu(page)
    with page.expect_request(PLOT_DATA) as started:
        menu.get_by_role("button", name="CSV").click()
    expect(menu).to_have_count(0)
    expect(page.locator("#exporting")).to_have_count(0)
    toast = page.locator("#toasts .toast-save")
    expect(toast).to_have_count(1)
    expect(toast).to_have_attribute("role", "status")
    expect(toast.locator(".save-name")).to_have_text("Exporting CSV")
    expect(toast.locator(".save-status")).to_have_text("Choosing the rows to write…")
    assert toast.locator("progress").get_attribute("value") is None
    token = started.value.post_data_json["export"]
    route = held_one(page, held)

    # The graph pans meanwhile.
    stage = page.locator("#stage").bounding_box()
    x, y = stage["x"] + stage["width"] / 3, stage["y"] + stage["height"] / 2
    with page.expect_request("**/api/view"):
        page.mouse.move(x, y)
        page.mouse.down()
        page.mouse.move(x + 60, y + 20, steps=5)
        page.mouse.up()

    # No other save while one is written.
    menu = open_menu(page)
    expect(menu.get_by_role("button", name="CSV")).to_be_disabled()
    expect(menu.get_by_role("button", name="Parquet")).to_be_disabled()
    expect(menu.locator(".data-menu-note")).to_have_text("You can save when the export ends")
    page.keyboard.press("Escape")

    with page.expect_request("**/api/plot-data/cancel") as cancelled:
        toast.get_by_role("button", name="Abort").click()
    assert cancelled.value.post_data_json == {"export": token}
    expect(toast.locator(".save-status")).to_have_text("Aborting…")
    expect(toast.get_by_role("button", name="Abort")).to_be_disabled()
    route.fulfill(status=409, content_type="application/json", body='{"cancelled": true}')
    expect(toast.locator(".save-status")).to_have_text("Aborted the save")
    expect(toast.locator("progress")).to_be_hidden()
    expect(toast).to_have_class(re.compile(r"\btoast-success\b"))
    page.unroute(PLOT_DATA)
    # Saves start again.
    expect(open_menu(page).get_by_role("button", name="CSV")).to_be_enabled()


def test_a_save_ends_in_its_toast(app_page: Page) -> None:
    """In a browser a save ends as its download starts; a failure turns its toast into an error; a toast closed while its save runs leaves the save going, which ends in a new toast."""
    page = app_page
    draw(page)
    with page.expect_download() as info:
        open_menu(page).get_by_role("button", name="CSV").click()
    name = info.value.suggested_filename
    started = page.locator("#toasts .toast-save").filter(has_text=f"Started the download ({name})")
    expect(started).to_have_count(1)
    expect(started.locator(".save-open")).to_be_hidden()
    expect(started.locator(".save-reveal")).to_be_hidden()

    page.route(
        PLOT_DATA,
        lambda route: route.fulfill(
            status=500, content_type="application/json", body='{"detail": "壊れた"}'
        ),
    )
    open_menu(page).get_by_role("button", name="CSV").click()
    failed = page.locator("#toasts .toast-save").filter(has_text="Could not save: 壊れた")
    expect(failed).to_have_count(1)
    expect(failed).to_have_class(re.compile(r"\bnotice-error\b"))
    expect(failed).to_have_attribute("role", "alert")
    page.unroute(PLOT_DATA)

    held = hold(page)
    open_menu(page).get_by_role("button", name="Parquet").click()
    running = page.locator("#toasts .toast-save").filter(has_text="Exporting Parquet")
    expect(running).to_have_count(1)
    running.get_by_role("button", name="Close").click()
    expect(running).to_have_count(0)
    route = held_one(page, held)
    with page.expect_download() as info:
        route.continue_()
    name = info.value.suggested_filename
    expect(
        page.locator("#toasts .toast-save").filter(has_text=f"Started the download ({name})")
    ).to_have_count(1)
    page.unroute(PLOT_DATA)


def test_the_table_waits_for_an_export(app_page: Page) -> None:
    """While the plot's data is written, the open table says it waits; once the export ends the note hides and the rows show (Issue #194)."""
    page = app_page
    draw(page)
    # The plot's rows: during a selection, the save button saves the
    # selected rows instead (Issue #662).
    held = hold(page)
    open_menu(page).get_by_role("button", name="CSV").click()
    route = held_one(page, held)
    box_select(page)
    wait = page.locator("#table .table-wait")
    # Folded, the table says nothing.
    expect(wait).to_be_hidden()
    page.locator("#table-open").click()
    expect(wait).to_be_visible()
    expect(wait).to_have_text(
        "The table cannot show while data is being exported. It shows when the export ends."
    )
    with page.expect_download():
        route.continue_()
    expect(wait).to_be_hidden()
    expect(page.locator("#table .dt-large-cell").first).to_be_visible()
    page.unroute(PLOT_DATA)


def test_the_history_in_a_browser(app_page: Page) -> None:
    """The save menu's last item opens the history once a save started: the browser's downloads, newest first; Esc and a click outside close it."""
    page = app_page
    draw(page)
    menu = open_menu(page)
    expect(menu.get_by_role("button", name="Save history…")).to_be_disabled()
    page.keyboard.press("Escape")
    names = []
    for format in ("CSV", "Parquet"):
        with page.expect_download() as info:
            open_menu(page).get_by_role("button", name=format).click()
        names.append(info.value.suggested_filename)

    open_menu(page).get_by_role("button", name="Save history…").click()
    expect(page.locator(".data-menu")).to_have_count(0)
    panel = page.get_by_role("dialog", name="Save history")
    expect(panel).to_be_visible()
    rows = panel.locator(".save-row")
    expect(rows.locator(".save-name")).to_have_text(names[::-1])
    for status in rows.locator(".save-status").all_text_contents():
        assert re.fullmatch(r"Browser download · \d\d:\d\d", status)
    expect(rows.locator(".save-open")).to_have_count(2)
    expect(rows.locator(".save-open").first).to_be_hidden()
    page.keyboard.press("Escape")
    expect(panel).to_have_count(0)

    open_menu(page).get_by_role("button", name="Save history…").click()
    expect(panel).to_be_visible()
    page.locator("#columns").click()
    expect(panel).to_have_count(0)


def save_in_window(page: Page, format: str) -> str:
    """Save as the window's page does, up to the start of the transfer, and return the file's id."""
    with page.expect_response(PLOT_DATA) as response, page.expect_download():
        open_menu(page).get_by_role("button", name=format).click()
    return response.value.json()["file"]


@pytest.mark.parametrize("desktop", [True])
def test_the_windows_saves(app_page: Page) -> None:
    """In the window: the title bar's button shows from the first save, left of the right column's button, which is 8px left of the OS buttons; the transfer's progress fills the bar past 90%; a saved file opens and shows in its folder; a file gone says so; the history lists every end."""
    page = app_page
    draw(page)
    button = page.locator("#titlebar .titlebar-saves")
    expect(button).to_be_hidden()
    acted: list[str] = []

    def act(route: Route) -> None:
        acted.append(route.request.url.split("/api/saves/")[1])
        route.fulfill(status=204)

    page.route("**/api/saves/**", act)
    file = save_in_window(page, "CSV")
    expect(button).to_be_visible()
    gaps = page.evaluate(
        """() => {
          const bar = document.getElementById("titlebar");
          const right = bar.getBoundingClientRect().right - parseFloat(getComputedStyle(bar).paddingRight);
          const side = document.querySelector("#titlebar .titlebar-side").getBoundingClientRect();
          const saves = document.querySelector("#titlebar .titlebar-saves").getBoundingClientRect();
          return [right - side.right, side.left - saves.right];
        }"""
    )
    # The right column's button is next to the OS buttons, the history next
    # to it, with the row's gap between them.
    assert gaps == [pytest.approx(8, abs=0.5), pytest.approx(4, abs=0.5)]

    toast = page.locator("#toasts .toast-save").first
    expect(toast.locator(".save-status")).to_have_text("Saving…")
    page.evaluate(
        "(file) => window.ddvizSaveProgress({file, received: 500000, total: 1400000})", file
    )
    expect(toast.locator(".save-status")).to_have_text("Saving (0.5 / 1.4 MB)")
    value = float(toast.locator("progress").get_attribute("value"))
    assert 90 < value < 100
    expect(button).to_have_attribute("data-percent", str(round(value)))
    ring = button.locator(".saves-ring")
    expect(ring).to_be_visible()
    dash = ring.locator(".saves-ring-value").evaluate(
        "e => parseFloat(getComputedStyle(e).strokeDasharray)"
    )
    assert dash == pytest.approx(value, abs=0.01)

    with page.expect_request("**/api/saves/*/cancel"):
        toast.get_by_role("button", name="Abort").click()
    page.evaluate("(file) => window.ddvizSaved({file, saved: 'a.csv', size: 1234})", file)
    expect(toast.locator(".save-status")).to_have_text("Saved to Downloads (a.csv)")
    expect(toast.locator("progress")).to_be_hidden()
    with page.expect_request("**/api/saves/*/open"):
        toast.get_by_role("button", name="Open file").click()
    with page.expect_request("**/api/saves/*/reveal"):
        toast.get_by_role("button", name="Show in folder").click()
    assert acted == [f"{file}/cancel", f"{file}/open", f"{file}/reveal"]

    page.unroute("**/api/saves/**")
    page.route(
        "**/api/saves/**",
        lambda route: route.fulfill(
            status=404, content_type="application/json", body='{"detail": "missing"}'
        ),
    )
    toast.get_by_role("button", name="Open file").click()
    expect(
        page.locator("#toasts .toast").filter(
            has_text="File not found. It was moved or deleted (a.csv)"
        )
    ).to_have_count(1)
    expect(toast.locator(".save-open")).to_be_hidden()

    second = save_in_window(page, "Parquet")
    page.evaluate("(file) => window.ddvizSaved({file, error: 'x'})", second)
    third = save_in_window(page, "CSV")
    page.evaluate("(file) => window.ddvizSaved({file, cancelled: true})", third)
    button.click()
    expect(button).to_have_attribute("aria-expanded", "true")
    panel = page.get_by_role("dialog", name="Save history")
    expect(panel.locator(".save-row .save-status")).to_have_text(
        ["Aborted", "Failed: x", "Moved or deleted"]
    )
    button.click()
    expect(panel).to_have_count(0)


def save_filtered_rows(page: Page) -> list[int]:
    """Save `All filtered rows` as a CSV from the plot bar and return the row indices of the file."""
    menu = open_menu(page)
    menu.locator('[aria-labelledby="data-menu-rows"] [data-value="filtered"]').click()
    with page.expect_download() as info:
        menu.get_by_role("button", name="CSV").click()
    return pl.read_csv(info.value.path())["index"].to_list()


def indices(frame: pl.DataFrame, *conditions: pl.Expr) -> list[int]:
    """Return the row numbers of the rows of `frame` that meet `conditions`, in the order a file of a plot of X x holds them: by x, then by row number, rows without an x last."""
    x = pl.col("x")
    missing = x.is_null() | ~x.is_finite()
    return (
        frame.with_row_index()
        .filter(*conditions)
        .sort([missing, pl.when(~missing).then(x), pl.col("index")], nulls_last=True)["index"]
        .to_list()
    )


def test_a_save_takes_a_filter_changed_while_zoomed(
    app_page: Page, scatter_frame: pl.DataFrame
) -> None:
    """A filter changed while zoomed is aggregated as a view and leaves the overview of the older filter: the save still takes it (Issue #438)."""
    page = app_page
    draw(page)
    add_levels_filter(page, "color")
    tick(page, "color", ["a"])
    zoom(page, {"xaxis.range": [-1, 1]})
    add_range_filter(page, "y")
    set_range(page, "y", "0", "100")
    expected = indices(scatter_frame, pl.col("color") == "a", pl.col("y") >= 0)
    assert save_filtered_rows(page) == expected


def test_a_save_takes_a_filter_whose_overview_has_not_come(
    app_page: Page, scatter_frame: pl.DataFrame
) -> None:
    """A save asked before the overview of a new filter comes, as when a typed bound is committed by the click on the save button, takes the new filter (Issue #438)."""
    page = app_page
    draw(page)
    add_levels_filter(page, "color")
    release = hold_requests(page, "**/api/overview")
    with page.expect_request("**/api/overview"):
        box(page, "color", "a").check()
    try:
        saved = save_filtered_rows(page)
    finally:
        release()
    settle(page)
    assert saved == indices(scatter_frame, pl.col("color") == "a")


# The export of the selected rows (`POST /api/plot-data/selection`).
SELECTION_DATA = "**/api/plot-data/selection"
# The items of the menu of the selected rows, in a browser.
SELECTED_MENU = ["Save selected rows", "Columns", "Drawn columns", "All columns", "CSV", "Parquet", "Save history…"]


def end_selection(page: Page) -> None:
    """Click beside the box of `box_select` to end the selection, and wait until the table hides."""
    stage = page.locator("#stage").bounding_box()
    with page.expect_request(lambda r: "/api/selection" in r.url and r.method == "DELETE"):
        page.mouse.click(stage["x"] + stage["width"] / 2 - 120, stage["y"] + stage["height"] / 2)
    expect(page.locator("#table")).to_be_hidden()


def test_the_plot_bars_save_saves_the_selected_rows_during_a_selection(
    app_page: Page, scatter_path: Path
) -> None:
    """While there is a selection, the plot bar's save button saves the selected rows: no radios of the rows, the columns picked, a format downloads every selected row; once the selection ends, the menu of the plot's rows comes back with the rows picked before (Issue #662)."""
    page = app_page
    draw(page)
    menu = open_menu(page)
    menu.get_by_role("radio", name="All filtered rows").click()
    page.keyboard.press("Escape")
    box_select(page)
    expect(page.locator(SAVE_BUTTON)).to_have_attribute("title", "Save selected rows (CSV / Parquet)")
    # Folded, the table hides with its bar: open it (Issue #474).
    page.locator("#table-open").click()
    rows = selected_rows(page)
    assert rows > 0
    shown = {n for n, _ in table_index(page)}

    menu = open_menu(page)
    expect(menu.locator(".scale-menu-heading, .scale-menu-item")).to_have_text(SELECTED_MENU)
    for absent in ("Drawn rows", "All filtered rows"):
        expect(menu.get_by_role("radio", name=absent)).to_have_count(0)
    menu.get_by_role("radio", name="All columns").click()
    expect(menu.get_by_role("radio", name="All columns")).to_have_attribute("aria-checked", "true")
    with page.expect_download() as info:
        menu.get_by_role("button", name="Parquet").click()
    expect(menu).to_have_count(0)
    name = info.value.suggested_filename
    assert re.search(r"_selected_\d{8}-\d{6}\.parquet$", name)
    saved = pl.read_parquet(info.value.path())
    # Every selected row, once each: the rows the table counts, and those it
    # shows among them by their numbers.
    assert saved.height == rows
    assert saved["index"].n_unique() == rows
    assert shown <= set(saved["index"].to_list())
    assert saved.columns == ["index", *pl.read_parquet_schema(scatter_path)]
    expect(
        page.locator("#toasts .toast-save").filter(has_text=f"Started the download ({name})")
    ).to_have_count(1)

    end_selection(page)
    expect(page.locator(SAVE_BUTTON)).to_have_attribute("title", "Save data (CSV / Parquet)")
    menu = open_menu(page)
    expect(menu.locator(".scale-menu-heading").first).to_have_text("Save data")
    expect(menu.get_by_role("radio", name="All filtered rows")).to_have_attribute("aria-checked", "true")
    expect(menu.get_by_role("radio", name="All columns")).to_have_attribute("aria-checked", "true")


def test_a_selection_of_no_rows_cannot_be_saved(app_page: Page) -> None:
    """A selection whose panel a filter has taken away has no rows: the plot bar's menu of the selected rows keeps its columns, its formats off, and says why (Issue #662)."""
    page = app_page
    draw(page)
    place(page, "color", "col")
    wait_idle(page)
    # The box in the middle of the stage lies in the middle panel, `b`.
    box_select(page)
    assert selected_rows(page) > 0
    add_levels_filter(page, "color")
    with page.expect_response("**/api/selection"):
        tick(page, "color", ["a"])
    expect(page.locator("#table .table-title")).to_have_text("0 rows selected")
    wait_idle(page)
    menu = open_menu(page)
    expect(menu.locator(".scale-menu-heading, .scale-menu-item")).to_have_text(SELECTED_MENU)
    expect(menu.get_by_role("button", name="CSV")).to_be_disabled()
    expect(menu.get_by_role("button", name="Parquet")).to_be_disabled()
    expect(menu.locator(".data-menu-note")).to_have_text("No selected rows")


def test_the_save_of_the_selected_rows_waits_for_an_export_and_says_a_lost_selection(
    app_page: Page,
) -> None:
    """While the plot's rows are written, the menu of the selected rows disables its formats and says why, its radios still picked; a selection gone by the time it is asked for ends in an error toast."""
    page = app_page
    draw(page)
    held = hold(page)
    open_menu(page).get_by_role("button", name="CSV").click()
    route = held_one(page, held)
    box_select(page)
    menu = open_menu(page)
    expect(menu.locator(".scale-menu-heading").first).to_have_text("Save selected rows")
    expect(menu.get_by_role("button", name="CSV")).to_be_disabled()
    expect(menu.get_by_role("button", name="Parquet")).to_be_disabled()
    expect(menu.locator(".data-menu-note")).to_have_text("You can save when the export ends")
    menu.get_by_role("radio", name="All columns").click()
    expect(menu.get_by_role("radio", name="All columns")).to_have_attribute("aria-checked", "true")
    page.keyboard.press("Escape")
    with page.expect_download():
        route.continue_()
    page.unroute(PLOT_DATA)
    expect(open_menu(page).get_by_role("button", name="CSV")).to_be_enabled()

    page.route(
        SELECTION_DATA,
        lambda route: route.fulfill(
            status=409, content_type="application/json", body='{"detail": "no selection"}'
        ),
    )
    page.locator(".data-menu").get_by_role("button", name="CSV").click()
    lost = page.locator("#toasts .toast-save").filter(
        has_text="Could not save: The selection was cleared"
    )
    expect(lost).to_have_count(1)
    expect(lost).to_have_class(re.compile(r"\bnotice-error\b"))
    page.unroute(SELECTION_DATA)


# The items of the menu of the statistics, in a browser: no radios.
STATISTICS_MENU = ["Save statistics", "CSV", "Parquet", "Save history…"]


def test_the_save_of_a_box_plot_writes_its_statistics(
    app_page: Page, scatter_frame: pl.DataFrame
) -> None:
    """A plot of box plots saves a row of statistics for each box, from a menu without radios; a selection saves its rows, and the points alone save theirs again (Issue #750)."""
    page = app_page
    place(page, "color", "x")
    place(page, "y", "y")
    expect(page.locator(SAVE_BUTTON)).to_have_attribute("title", "Save data (CSV / Parquet)")
    element = page.locator('#elements .element[data-element="box"]')
    element.click()
    expect(element).to_have_attribute("aria-pressed", "true")
    wait_idle(page)
    expect(page.locator(SAVE_BUTTON)).to_have_attribute("title", "Save statistics (CSV / Parquet)")
    expect(page.locator(SAVE_BUTTON)).to_have_attribute("aria-label", "Save statistics (CSV / Parquet)")
    menu = open_menu(page)
    expect(menu.locator(".scale-menu-heading, .scale-menu-item")).to_have_text(STATISTICS_MENU)
    expect(menu.get_by_role("radio")).to_have_count(0)
    with page.expect_download() as info:
        menu.get_by_role("button", name="CSV").click()
    name = info.value.suggested_filename
    assert re.search(r"_statistics_\d{8}-\d{6}\.csv$", name)
    saved = pl.read_csv(info.value.path())
    assert saved.columns == [
        "color",
        "y_column",
        "n",
        "outliers",
        "min",
        "whisker_low",
        "q1",
        "median",
        "q3",
        "whisker_high",
        "max",
        "mean",
    ]
    rows = scatter_frame.filter(pl.col("color").is_not_null(), pl.col("y").is_finite())
    counts = rows.group_by("color").agg(pl.len(), pl.col("y").median()).sort("color")
    assert saved.select("color", "n").rows() == counts.select("color", "len").rows()
    assert saved["median"].to_list() == pytest.approx(counts["y"].to_list(), rel=1e-12)
    assert set(saved["y_column"]) == {"y"}

    box_select(page)
    expect(page.locator(SAVE_BUTTON)).to_have_attribute("title", "Save selected rows (CSV / Parquet)")
    expect(open_menu(page).locator(".scale-menu-heading").first).to_have_text("Save selected rows")
    page.keyboard.press("Escape")
    end_selection(page)
    expect(page.locator(SAVE_BUTTON)).to_have_attribute("title", "Save statistics (CSV / Parquet)")

    element.click()
    expect(element).to_have_attribute("aria-pressed", "false")
    wait_idle(page)
    expect(page.locator(SAVE_BUTTON)).to_have_attribute("title", "Save data (CSV / Parquet)")
    expect(open_menu(page).locator(".scale-menu-heading").first).to_have_text("Save data")
