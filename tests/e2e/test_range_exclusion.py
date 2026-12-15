"""E2E: the rows of a box left out of the automatic ranges and put back (Issue #493): from the table's ⋮ menu (Issue #662), then the flag deleted."""

from __future__ import annotations

import re
from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Page, Route, expect

from tests.e2e.test_column_menu import item, open_menu
from tests.e2e.test_kept_ranges import settle, shown, zoom
from tests.e2e.test_plot_image_copy import open_menu as open_plot_menu
from tests.e2e.test_scatter import wait_idle, watch_errors
from tests.e2e.test_selection_flag_columns import dialog_done, menu_entry, select
from tests.e2e.test_selection_table import selection_item
from tests.e2e.test_undo import plots, x_and_y

pytestmark = pytest.mark.e2e

OUTLIER = 1000.0
# The box around the outlier, and around the other points.
AROUND_OUTLIER = ((45.0, 950.0), (55.0, 1010.0))
AROUND_THE_REST = ((-0.5, -0.1), (99.5, 9.1))
AGGREGATING = re.compile(r"/api/(overview|view)\b")


def padded(lo: float, hi: float) -> list[float]:
    """Return the automatic range of values from `lo` to `hi` (`ddviz.compute.foundranges.padded`)."""
    pad = (hi - lo) * 0.02
    return [lo - pad, hi + pad]


WHOLE = padded(0.0, OUTLIER)
NARROWED = padded(0.0, 9.0)


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Write 100 points of x 0 to 99 and y 0 to 9, and one of y 1000 at x 50."""
    frame = pl.DataFrame({"x": [*[float(i) for i in range(100)], 50.0], "y": [*[float(i % 10) for i in range(100)], OUTLIER]})
    path = tmp_path / "outlier.parquet"
    frame.write_parquet(path)
    return path


def toast(page: Page, text: str) -> None:
    """Wait for one toast of `text`."""
    expect(page.locator("#toasts .toast").filter(has_text=text)).to_have_count(1)


def exclude_from_the_table(page: Page, box: tuple[tuple[float, float], tuple[float, float]] = AROUND_OUTLIER) -> int:
    """Select the rows of `box` (the outlier) and leave them out with `Exclude selection from auto range` of the table's ⋮ menu, which plots the graph again once; return the rows selected."""
    rows = select(page, *box)
    button = selection_item(page, "Exclude selection from auto range")
    expect(button).to_be_enabled()
    sent = plots(page)
    with page.expect_response("**/api/plot"):
        button.click()
    wait_idle(page)
    assert len(sent) == 1
    assert sent[0]["range_exclude"] is True
    return rows


def test_the_outlier_is_left_out_put_back_and_deleted(app_page: Page) -> None:
    """Exclude narrows y to the other points, which all stay; Include widens it again; deleting the flag too; both from the table's ⋮ menu."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    assert shown(page, "yaxis") == pytest.approx(WHOLE)

    assert exclude_from_the_table(page) == 1
    toast(page, "Excluded the selected rows from the automatic ranges")
    assert shown(page, "yaxis") == pytest.approx(NARROWED)
    row = page.locator("#columns .column").last
    expect(row).to_have_attribute("data-name", "range_excluded")
    # Every point but the outlier is still drawn, and selected by a box.
    assert select(page, *AROUND_THE_REST) == 100

    # Zoomed out to see it, the outlier is put back from the ⋮ menu.
    zoom(page, {"yaxis.range": [-10.0, 1015.0]})
    assert select(page, *AROUND_OUTLIER) == 1
    include = selection_item(page, "Include selection in auto range")
    expect(include).to_be_enabled()
    with page.expect_response("**/api/plot"):
        include.click()
    toast(page, "Returned the selected rows to the automatic ranges")
    settle(page)
    open_plot_menu(page)
    page.locator(".plot-menu").get_by_role("button", name="Reset axes").click()
    settle(page)
    assert shown(page, "yaxis") == pytest.approx(WHOLE)

    # Left out again, then the flag deleted: no setting refers to it, and
    # the figure is aggregated again without it.
    assert exclude_from_the_table(page) == 1
    assert shown(page, "yaxis") == pytest.approx(NARROWED)
    with page.expect_request(AGGREGATING):
        open_menu(page, "range_excluded")
        item(page, "Delete flag").click()
    settle(page)
    assert shown(page, "yaxis") == pytest.approx(WHOLE)
    expect(page.locator("#columns .column").last).not_to_have_attribute("data-name", "range_excluded")
    assert errors == []


def test_the_dialog_making_or_painting_over_the_flag_plots_again(app_page: Page) -> None:
    """The flag of the rows left out made from the flag dialog plots the graph again and narrows y; another value painted over the outlier from the dialog puts it back in the automatic range."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    root = page.locator("#selection-flag")

    assert select(page, *AROUND_OUTLIER) == 1
    menu_entry(page).click()
    expect(root).to_be_visible()
    root.get_by_role("textbox", name="Name").fill("range_excluded")
    root.get_by_role("textbox", name="Other rows").fill("included")
    root.get_by_role("textbox", name="Selected rows").fill("excluded")
    sent = plots(page)
    with page.expect_response("**/api/plot"):
        root.get_by_role("textbox", name="Selected rows").press("Enter")
    dialog_done(page, "Created flag column: range_excluded")
    settle(page)
    assert len(sent) == 1
    assert shown(page, "yaxis") == pytest.approx(NARROWED)

    zoom(page, {"yaxis.range": [-10.0, 1015.0]})
    assert select(page, *AROUND_OUTLIER) == 1
    menu_entry(page).click()
    expect(root).to_be_visible()
    root.get_by_role("textbox", name="Name").fill("range_excluded")
    expect(root.locator(".selection-flag-merge")).to_have_text("Paints over range_excluded")
    root.get_by_role("textbox", name="Selected rows").fill("B")
    with page.expect_response("**/api/plot"):
        root.get_by_role("button", name="Merge").click()
    dialog_done(page, "Painted over flag column: range_excluded")
    settle(page)
    assert len(sent) == 2
    open_plot_menu(page)
    page.locator(".plot-menu").get_by_role("button", name="Reset axes").click()
    settle(page)
    assert shown(page, "yaxis") == pytest.approx(WHOLE)
    assert errors == []


def test_a_table_read_reaching_the_server_after_the_new_plot_logs_no_error(app_page: Page) -> None:
    """The server forgets the selection when the new plot is made, before the page hides the table: a read the table sent just before and that arrives then is dropped without a console error (not 409)."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    held: list[Route] = []
    page.route("**/api/table/read*", lambda route: held.append(route))
    with page.expect_request("**/api/table/read*"):
        assert select(page, *AROUND_OUTLIER) == 1
    menu_entry(page).click()
    root = page.locator("#selection-flag")
    root.get_by_role("textbox", name="Name").fill("range_excluded")
    root.get_by_role("textbox", name="Other rows").fill("included")
    root.get_by_role("textbox", name="Selected rows").fill("excluded")
    with page.expect_response("**/api/plot"):
        root.get_by_role("textbox", name="Selected rows").press("Enter")
    assert held
    answered = [route.fetch() for route in held]
    assert [r.status for r in answered] == [200] * len(held)
    assert all(r.json().get("cancelled") for r in answered)
    for route, response in zip(held, answered, strict=True):
        route.fulfill(response=response)
    dialog_done(page, "Created flag column: range_excluded")
    settle(page)
    assert errors == []
