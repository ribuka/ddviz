"""JS: countaxis.js, the range and the name of the counts' axis of a figure of X alone for each height, way of putting the bars together and kind (Issue #476)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

from tests.js.test_hist import PANEL_0, PANEL_1

pytestmark = pytest.mark.js

# The meta's largest layered bars (`hist_max`), unlike the counts', so that
# a range from them shows.
HIST_MAX = {"count": 40, "ratio": 60, "ratio_panel": 20}


def count_range(page: Page, stat: str, multiple: str, kind: str = "hist") -> list:
    """Return `countRange` of a figure of X alone of `PANEL_0` and `PANEL_1` for the settings."""
    return page.evaluate(
        """async ({ panels, histogram, kind, hist_max }) => {
          const { countRange } = await import("/static/js/countaxis.js");
          const meta = { hist_only: true, hist_kind: kind, hist_max, panels: panels.map((hist) => ({ hist })) };
          return countRange(meta, histogram);
        }""",
        {
            "panels": [PANEL_0, PANEL_1],
            "histogram": {"stat": stat, "multiple": multiple},
            "kind": kind,
            "hist_max": HIST_MAX,
        },
    )


@pytest.mark.parametrize(
    ("stat", "multiple", "kind", "top"),
    [
        # Layered bars: the meta's largest bar of the height.
        ("ratio_panel", "layer", "hist", 20),
        # Stacked: the highest stack, 3 + 4 rows of bin 2 of panel 1.
        ("count", "stack", "hist", 7),
        # Dodged: the largest bar, 4 rows.
        ("count", "dodge", "hist", 4),
        # 25 + 12.5 % of bin 0 of panel 0.
        ("ratio_panel", "stack", "hist", 37.5),
        # An ECDF: the largest line's last value, 12 rows of level 2 of
        # panel 1, its 60 % of the panel, or 100 %.
        ("count", "layer", "ecdf", 12),
        ("ratio", "fill", "ecdf", 100),
        ("ratio_panel", "layer", "ecdf", 60),
    ],
)
def test_the_range_runs_to_the_largest_value_drawn(js_page: Page, stat: str, multiple: str, kind: str, top: float) -> None:
    """The counts' axis runs from 0 to the largest value drawn times 1.05: the stacked height, the largest bar or the largest line's end."""
    assert count_range(js_page, stat, multiple, kind) == pytest.approx([0, top * 1.05])


def test_bars_filled_to_100_take_the_range_0_to_100(js_page: Page) -> None:
    """Filled bars run from 0 to 100 exactly, whatever the height."""
    assert count_range(js_page, "count", "fill") == [0, 100]
    assert count_range(js_page, "ratio", "fill") == [0, 100]


@pytest.mark.parametrize(
    ("stat", "multiple", "ecdf", "name"),
    [
        ("ratio", "layer", False, "Ratio (%)"),
        ("ratio_panel", "stack", False, "Ratio of panel (%)"),
        ("count", "dodge", False, "Count"),
        ("ratio_panel", "fill", False, "Share (%)"),
        ("ratio", "fill", True, "Cumulative ratio (%)"),
        ("ratio_panel", "layer", True, "Cumulative ratio of panel (%)"),
        ("count", "stack", True, "Cumulative count"),
    ],
)
def test_the_name_follows_the_height_the_fill_and_the_ecdf(
    js_page: Page, stat: str, multiple: str, ecdf: bool, name: str
) -> None:
    """The axis is named after the height, "Share (%)" for filled bars, and after "Cumulative " for an ECDF, which fills nothing."""
    found = js_page.evaluate(
        """async ([histogram, ecdf]) => {
          const { countAxisName } = await import("/static/js/countaxis.js");
          return countAxisName(histogram, ecdf);
        }""",
        [{"stat": stat, "multiple": multiple}, ecdf],
    )
    assert found == name
