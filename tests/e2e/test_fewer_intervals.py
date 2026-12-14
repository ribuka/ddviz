"""E2E: fewer color intervals than asked for put a warning mark on the legend's title (Issue #720)."""

from __future__ import annotations

from pathlib import Path

import polars as pl
import pytest
from playwright.sync_api import Page, expect

from tests.e2e.test_kept_ranges import settle
from tests.e2e.test_scatter import apply_color_bins, place, watch_errors
from tests.e2e.test_worst import inside, overflows

pytestmark = pytest.mark.e2e

# Far wider than the side pane with any font.
LONG = "tied_values_of_a_very_long_column_name_" * 3 + "end"
# 0 on 60 rows, 1 on 20, 2 on 10 and 3 to 12 on one each: cut at the rows'
# quantiles into 5, the breaks are 0, 1 and 12.
TIED = [0] * 60 + [1] * 20 + [2] * 10 + list(range(3, 13))
TIP = "Only 2 of 5 intervals: tied values"


@pytest.fixture
def scatter_path(tmp_path: Path) -> Path:
    """Serve x and y over 100 rows and the tied values under a long name."""
    path = tmp_path / "tied.parquet"
    pl.DataFrame(
        {
            "x": [float(i) for i in range(len(TIED))],
            "y": [float(i % 7) for i in range(len(TIED))],
            LONG: TIED,
        }
    ).write_parquet(path)
    return path


def test_tied_values_cut_into_fewer_intervals_show_the_warning_mark(app_page: Page) -> None:
    """Cut at the rows' quantiles into 5, tied values leave 2 intervals: the title's mark tells so in its tooltip, stays visible beside a long name ending in "…", keeps the title's height, and opens the scale's menu on a right click; cut by widths into 5, the mark goes."""
    page = app_page
    errors = watch_errors(page)
    place(page, "x", "x")
    place(page, "y", "y")
    place(page, LONG, "color")
    legend = page.locator("#legend")
    bar = legend.locator(".colorbar")
    expect(bar).to_be_visible()
    menu = page.locator(".scale-menu")
    bar.click(button="right")
    menu.get_by_text("Equal row counts", exact=True).click()
    expect(menu).to_have_count(0)
    apply_color_bins(page, bar, "5")
    settle(page)
    expect(legend.locator(".legend-name")).to_have_text(["[0, 1)", "[1, 12]"])

    title = legend.locator(".legend-title")
    mark = title.locator(".legend-warning")
    expect(mark).to_be_visible()
    expect(mark).to_have_attribute("title", TIP)
    expect(mark).to_have_attribute("aria-label", TIP)
    assert overflows(title.locator(".legend-title-name"))
    assert inside(mark, title)
    assert inside(mark, page.locator("#side"))
    box = mark.bounding_box()
    assert box is not None and box["width"] > 0
    warned = title.bounding_box()
    assert warned is not None

    mark.click(button="right")
    expect(menu.get_by_label("Intervals")).to_have_value("5")
    menu.get_by_text("Equal value widths", exact=True).click()
    expect(menu).to_have_count(0)
    settle(page)
    expect(legend.locator(".legend-item")).to_have_count(5)
    expect(mark).to_have_count(0)
    plain = title.bounding_box()
    assert plain is not None
    assert abs(warned["height"] - plain["height"]) <= 0.5
    assert errors == []
