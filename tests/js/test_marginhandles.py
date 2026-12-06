"""JS: marginhandles.js keeps a margin set by hand between the least its other labels need and the most the area leaves."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# Returns the margins and the drag bounds of the left and bottom margins.
MARGINS = """async ({ byHand, needed, size }) => {
  const m = await import("/static/js/marginhandles.js");
  return {
    left: m.leftMarginOf(byHand, needed, size),
    bottom: m.bottomMarginOf(byHand, needed, size),
    leftLimits: m.leftLimits(needed, size),
    bottomLimits: m.bottomLimits(needed, size),
  };
}"""


def margins(page: Page, by_hand: float | None, needed: float, size: float) -> dict:
    """Return the left and bottom margins of an area `size` pixels wide and high."""
    return page.evaluate(MARGINS, {"byHand": by_hand, "needed": needed, "size": size})


@pytest.mark.parametrize(
    ("by_hand", "left", "bottom"),
    [
        # Below the least the other labels need: that least.
        (40, 80, 80),
        # Between the bounds: the size set by hand.
        (250, 250, 250),
        # Above the most the area leaves (1000 - 30 - 17 - 1, 1000 - 30 - 17 - 1).
        (2000, 952, 952),
    ],
)
def test_a_size_by_hand_stays_within_the_bounds(
    js_page: Page, by_hand: float, left: float, bottom: float
) -> None:
    """A size set by hand below, between and above the bounds gives the bound, itself and the bound."""
    shown = margins(js_page, by_hand, 80, 1000)
    assert (shown["left"], shown["bottom"]) == (left, bottom)
    assert shown["leftLimits"] == {"least": 80, "most": 952}
    assert shown["bottomLimits"] == {"least": 80, "most": 952}


def test_without_a_size_by_hand_the_margin_is_measured(js_page: Page) -> None:
    """With none set by hand, the margins are those measured, at least 50 and 30 pixels."""
    assert margins(js_page, None, 80, 1000)["left"] == 80
    shown = margins(js_page, None, 0, 1000)
    assert (shown["left"], shown["bottom"]) == (50, 30)
    assert shown["leftLimits"]["least"] == 50
    assert shown["bottomLimits"]["least"] == 30


def test_a_narrower_area_lowers_the_most_and_keeps_the_size(js_page: Page) -> None:
    """A narrower area caps a size set by hand; wide again, the size set comes back."""
    assert margins(js_page, 400, 50, 300)["left"] == 252
    assert margins(js_page, 400, 50, 300)["bottom"] == 252
    assert margins(js_page, 400, 50, 1000)["left"] == 400
    # The least the labels need wins over a size set by hand below it.
    assert margins(js_page, 60, 120, 300)["left"] == 120


def test_clamp_keeps_a_drag_within_its_bounds(js_page: Page) -> None:
    """A drag's size stays between the bounds."""
    result = js_page.evaluate(
        """async () => {
          const { clamp } = await import("/static/js/marginhandles.js");
          const bounds = { least: 50, most: 300 };
          return [clamp(10, bounds), clamp(120, bounds), clamp(900, bounds)];
        }"""
    )
    assert result == [50, 120, 300]
