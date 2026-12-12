"""E2E: the flags of duplicates (Issue #538): made from the column menu of an input of 2 files with a column added in the dialog, marked in the column list, placed on Color, in a filter card and in the selection's table, and made again from the file of the drawing settings."""

from __future__ import annotations

from pathlib import Path

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Page, expect

from ddviz.server.settings_store import SettingsStore
from tests.e2e.test_column_menu import item, open_menu
from tests.e2e.test_draw_file import drawn_file, opened_with
from tests.e2e.test_flag_columns import LEGEND_NAMES, color_by, listed
from tests.e2e.test_scatter import box_select, wait_idle, watch_errors
from tests.e2e.test_undo import chip_names, x_and_y

pytestmark = pytest.mark.e2e

#: The rows of each file of the input.
ROWS = 150


def _frame() -> pl.DataFrame:
    """Return the rows of both files: x and y, a lot of few values and an id of many, so that some pairs repeat, within a file and across the two."""
    rng = np.random.default_rng(538)
    n = 2 * ROWS
    return pl.DataFrame(
        {
            "x": rng.normal(0, 1, n),
            "y": rng.normal(0, 1, n),
            "lot": rng.choice(["L1", "L2", "L3"], n),
            "id": rng.integers(0, 40, n),
        }
    )


#: The rows whose ``lot`` and ``id`` another row holds, by polars apart.
DUPLICATED = int(_frame().select(pl.struct("lot", "id").is_duplicated().sum()).item())


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Write the rows in 2 files of a folder."""
    folder = tmp_path / "lots"
    folder.mkdir()
    frame = _frame()
    frame[:ROWS].write_parquet(folder / "a.parquet")
    frame[ROWS:].write_parquet(folder / "b.parquet")
    return folder


def make(page: Page) -> None:
    """Open `Flag duplicates…` of ``lot``, add ``id`` in a second row and make the flag with the defaults."""
    open_menu(page, "lot")
    item(page, "Flag duplicates…").click()
    dialog = page.locator("#duplicate-flag")
    expect(dialog).to_be_visible()
    fields = dialog.locator(".join-key-input")
    expect(fields).to_have_count(1)
    expect(fields).to_have_value("lot")
    dialog.locator(".duplicate-flag-add").click()
    fields.nth(1).fill("id")
    dialog.locator('.join-candidate[data-name="id"]').click()
    expect(fields.nth(1)).to_have_value("id")
    dialog.locator(".flag-create").click()
    expect(dialog).not_to_be_visible()
    expect(page.locator("#toasts .toast").filter(has_text="Created flag column: duplicated")).to_have_count(1)
    expect(listed(page).last).to_have_attribute("data-name", "duplicated")


def test_a_flag_of_duplicates_colors_filters_and_shows_in_the_table(app_page: Page) -> None:
    """The flag made from the column menu is marked with its columns, colors the graph with its 2 levels, keeps the rows duplicated in a filter card, and shows in the selection's table."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    make(page)
    mark = listed(page).last.locator(".flag")
    expect(mark).to_have_text("")
    expect(mark.locator("svg")).to_have_count(1)
    expect(mark).to_have_attribute("title", "Duplicates: lot, id")
    color_by(page, "duplicated")
    expect(page.locator(LEGEND_NAMES)).to_have_text(["duplicated", "unique"])
    status = page.locator("#status")
    expect(status).to_contain_text(f"{2 * ROWS:,} rows")
    open_menu(page, "duplicated")
    item(page, "Add to Local filter").click()
    card = page.locator(".filter-card")
    level = card.locator(".filter-level").filter(has=page.get_by_text("duplicated", exact=True))
    expect(level).to_be_visible()
    level.locator("input").check()
    assert 0 < DUPLICATED < 2 * ROWS
    expect(status).to_contain_text(f"{DUPLICATED:,} rows (filtered)")
    box_select(page)
    page.locator("#table-open").click()
    expect(page.locator('#table .dt-large-colhead[title="duplicated"]')).to_be_visible()
    assert errors == []


def test_a_flag_of_duplicates_is_made_again_from_the_file(
    page: Page, app_page: Page, tmp_path: Path, scatter_path: Path, settings_store: SettingsStore
) -> None:
    """The file keeps the flag's columns, values and name; opened, the flag is made again and colors the first plot with the same legend."""
    x_and_y(app_page)
    make(app_page)
    color_by(app_page, "duplicated")
    content = drawn_file(app_page)
    assert content["source"]["flags"] == [
        {"kind": "duplicate", "columns": ["lot", "id"], "labels": ["duplicated", "unique"], "name": "duplicated"}
    ]
    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        with page.expect_request("**/api/plot") as request:
            page.goto(url)
        assert request.value.post_data_json["encoding"]["color"] == "duplicated"
        wait_idle(page)
        assert chip_names(page, "color") == ["duplicated"]
        expect(page.locator(LEGEND_NAMES)).to_have_text(["duplicated", "unique"])
