"""E2E: a flag of a range of datetimes with their times (Issue #403): made in its dialog from text and the slider, colors the graph, and is made again from the file of the drawing settings."""

from __future__ import annotations

from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import polars as pl
import pytest
from playwright.sync_api import Page, expect

from ddviz.server.settings_store import SettingsStore
from tests.e2e.test_draw_file import drawn_file, opened_with
from tests.e2e.test_flag_columns import LEGEND_NAMES, color_by, made, open_dialog
from tests.e2e.test_scatter import wait_idle, watch_errors
from tests.e2e.test_undo import chip_names, x_and_y

pytestmark = pytest.mark.e2e

NAME = "at_between_2026-01-02 06:00_2026-01-03 18:30"
INSIDE = "in [2026-01-02 06:00, 2026-01-03 18:30]"
OUTSIDE = "not in [2026-01-02 06:00, 2026-01-03 18:30]"


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Write x and y with a datetime an hour apart from 2026-01-01 00:00, for 5 days."""
    rng = np.random.default_rng(0)
    n = 120
    frame = pl.DataFrame(
        {
            "x": rng.normal(0, 1, n),
            "y": rng.normal(0, 1, n),
            "at": [datetime(2026, 1, 1) + timedelta(hours=i) for i in range(n)],  # noqa: DTZ001 - a column without a zone
        }
    )
    path = tmp_path / "dates.parquet"
    frame.write_parquet(path)
    return path


def make_range(page: Page) -> None:
    """Make the flag of ``at`` from 2026-01-02 06:00 to 2026-01-03 18:30, the upper end moved on the slider first."""
    root = open_dialog(page, "at")
    root.locator(".flag-op").select_option("between")
    fields = root.locator(".flag-value")
    thumbs = root.locator(".flag-slider input[type=range]")
    expect(thumbs).to_have_count(2)
    thumbs.nth(1).evaluate("(thumb) => { thumb.value = thumb.max; thumb.dispatchEvent(new Event('input')); }")
    expect(fields.nth(1)).to_have_value("2026-01-05 23:00:00.000000")
    fields.nth(0).fill("2026-01-02 06:00")
    fields.nth(1).fill("2026-01-03 18:30")
    expect(root.locator(".flag-name")).to_have_value(NAME)
    expect(root.locator(".flag-held")).to_have_value(INSIDE)
    root.locator(".flag-create").click()
    made(page, NAME)


def test_a_range_of_datetimes_colors_the_graph(app_page: Page) -> None:
    """The range from 06:00 of the 2nd to 18:30 of the 3rd colors the graph by its two sides."""
    page = app_page
    errors = watch_errors(page)
    x_and_y(page)
    make_range(page)
    color_by(page, NAME)
    expect(page.locator(LEGEND_NAMES)).to_have_text([INSIDE, OUTSIDE])
    assert errors == []


def test_a_range_of_datetimes_is_made_again_from_the_file(
    page: Page, app_page: Page, tmp_path: Path, scatter_path: Path, settings_store: SettingsStore
) -> None:
    """The file keeps the range in milliseconds; opened, the flag is made again under its name and colors the first plot."""
    x_and_y(app_page)
    make_range(app_page)
    color_by(app_page, NAME)
    content = drawn_file(app_page)
    epoch = datetime(1970, 1, 1)  # noqa: DTZ001 - the column's wall-clock times
    lo = (datetime(2026, 1, 2, 6) - epoch) / timedelta(milliseconds=1)  # noqa: DTZ001 - as above
    hi = (datetime(2026, 1, 3, 18, 30) - epoch) / timedelta(milliseconds=1)  # noqa: DTZ001 - as above
    assert content["source"]["flags"] == [
        {
            "kind": "condition",
            "column": "at",
            "op": "between",
            "value": [lo, hi],
            "labels": [INSIDE, OUTSIDE],
            "name": NAME,
        }
    ]
    with opened_with(page, content, tmp_path, scatter_path, settings_store) as url:
        with page.expect_request("**/api/plot") as request:
            page.goto(url)
        assert request.value.post_data_json["encoding"]["color"] == NAME
        wait_idle(page)
        assert chip_names(page, "color") == [NAME]
        expect(page.locator(LEGEND_NAMES)).to_have_text([INSIDE, OUTSIDE])
