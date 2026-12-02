"""E2E: the legend marks the levels without rows of the overview only on a result of its levels (Issue #449)."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.test_axis_freeze import add_filter, lock, set_range, whole_range
from tests.e2e.test_color_levels import EMPTY_ITEMS, zoom
from tests.e2e.test_kept_ranges import settle
from tests.e2e.test_scatter import apply_color_bins, place, watch_errors

pytestmark = pytest.mark.e2e

ROWS = 1001


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Serve x from 0 to 100 by 0.1, y = x, and v = x below 35, 100 from there: no v from 35 to 100."""
    xs = [i / 10 for i in range(ROWS)]
    path = tmp_path / "marks.parquet"
    pl.DataFrame(
        {"x": xs, "y": xs, "v": [x if x < 35 else 100.0 for x in xs]}
    ).write_parquet(path)
    return path


def test_a_view_of_other_intervals_takes_no_mark_of_the_overview(app_page: Page) -> None:
    """The overview's 5 intervals of v leave the 3rd and 4th without rows; a view of the same filter but of the intervals kept by the lock (those of v below 30) takes none of those marks."""
    page = app_page
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, "v", "color")
    apply_color_bins(page, page.locator("#legend .scale").first, "5")
    settle(page)
    empty = page.locator(EMPTY_ITEMS)
    expect(empty).to_have_count(2)
    zoom(page, 0, 10)
    expect(empty).to_have_count(2)
    # Another filter while zoomed: intervals of its own, which no mark tells.
    add_filter(page, "x")
    set_range(page, "x", "0", "30")
    expect(empty).to_have_count(0)
    # The lock keeps those intervals over the filter of the overview.
    lock(page)
    whole_range(page, "x")
    expect(empty).to_have_count(0)
    assert errors == []
