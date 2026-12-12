"""JS: bandticks.js thins the labels of a categorical axis so that they read."""

from __future__ import annotations

import math
from itertools import pairwise

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

MONTHS = [f"{y}-{m:02d}" for y in range(1990, 2025) for m in range(1, 13)]
IDS = [f"L{i}" for i in range(10_000)]
LONG_LEVEL = "level_" + "x" * 100

# Returns the ticks of `levels` over all their bands on an axis `length`
# pixels long.
BAND_TICKS = """async ({ levels, length, across, room }) => {
  const { bandTicks } = await import("/static/js/bandticks.js");
  return bandTicks(levels, [-0.5, levels.length - 0.5], length, across, room);
}"""


def assert_readable(ticks: dict, levels: list[str], whole: bool) -> None:
    """Check that the labels name their levels (whole, or cut to "…"), evenly spaced and between 5 and 100."""
    at, texts = ticks["tickvals"], ticks["ticktext"]
    assert 5 <= len(at) <= 100
    assert len({b - a for a, b in pairwise(at)}) == 1
    for i, text in zip(at, texts, strict=True):
        if whole:
            assert text == levels[i]
        else:
            assert text == levels[i] or levels[i].startswith(text.removesuffix("…"))


@pytest.mark.parametrize("length", [300, 800])
def test_420_levels_on_y_tick_one_label_a_line(js_page: Page, length: int) -> None:
    """Months on Y draw with thinned labels a line of text apart."""
    ticks = js_page.evaluate(
        BAND_TICKS, {"levels": MONTHS, "length": length, "across": True, "room": 44}
    )
    assert_readable(ticks, MONTHS, whole=False)
    step = ticks["tickvals"][1] - ticks["tickvals"][0]
    assert step * length / len(MONTHS) >= 16


@pytest.mark.parametrize("length", [500, 1200])
def test_10000_levels_draw_with_tens_of_ticks(js_page: Page, length: int) -> None:
    """10,000 levels on X draw with whole labels at a step that fits them."""
    ticks = js_page.evaluate(
        BAND_TICKS, {"levels": IDS, "length": length, "across": False, "room": 0}
    )
    assert_readable(ticks, IDS, whole=True)


def test_worst_levels_tick_in_their_bands(js_page: Page) -> None:
    """A long level ends in "…" within its band, an empty one shows its placeholder, and markup is escaped for plotly."""
    result = js_page.evaluate(
        """async (long) => {
          const { bandTicks, fitText, plotlyText } = await import("/static/js/bandticks.js");
          const { levelText } = await import("/static/js/names.js");
          const ctx = document.createElement("canvas").getContext("2d");
          ctx.font = '12px "Open Sans", verdana, arial, sans-serif';
          const cut = fitText(long, 100);
          return {
            ticks: bandTicks([long, "", "<b>bold</b>"], [-0.5, 2.5], 600, false, 0),
            cut,
            cutWidth: ctx.measureText(cut).width,
            whole: fitText("short", 100),
            empty: levelText(""),
            markup: plotlyText("a & <b>bold</b>"),
          };
        }""",
        LONG_LEVEL,
    )
    assert result["ticks"]["tickvals"] == [0, 1, 2]
    long, empty, markup = result["ticks"]["ticktext"]
    assert long.endswith("…") and LONG_LEVEL.startswith(long.removesuffix("…"))
    assert empty == "(empty string)"
    assert markup == "&lt;b&gt;bold&lt;/b&gt;"
    assert result["cut"].endswith("…") and result["cutWidth"] <= 100
    assert result["whole"] == "short"
    assert result["empty"] == "(empty string)"
    assert result["markup"] == "a &amp; &lt;b&gt;bold&lt;/b&gt;"


# Returns the ticks of `levels` over all their bands, with the widths of
# their labels as the canvas measures them in plotly's font, and the ticks
# of the same call without a room set by hand.
HAND_TICKS = """async ({ levels, length, across, room, angle }) => {
  const { bandTicks } = await import("/static/js/bandticks.js");
  const range = [-0.5, levels.length - 0.5];
  const ctx = document.createElement("canvas").getContext("2d");
  ctx.font = '12px "Open Sans", verdana, arial, sans-serif';
  const widths = (ticks) => ticks.ticktext.map((t) => ctx.measureText(t).width);
  const hand = bandTicks(levels, range, length, across, room, angle);
  const plain = across ? bandTicks(levels, range, length, true, 44) : bandTicks(levels, range, length, false, 0);
  return { hand, plain, handWidths: widths(hand), plainWidths: widths(plain) };
}"""
HAND_LEVELS = [f"{i:03d}_" + "w" * 60 for i in range(40)]


def test_layouts_without_a_margin_by_hand_tick_as_before(js_page: Page) -> None:
    """Without a margin set by hand, a layout's categorical axes take the ticks of the room of 50 pixels (y) and of their bands (x), at an angle or not."""
    result = js_page.evaluate(
        """async (levels) => {
          const { bandTicks, withBandTicks } = await import("/static/js/bandticks.js");
          const range = [-0.5, levels.length - 0.5];
          const meta = {
            one_band: false,
            panels: [{ xaxis: "x", yaxis: "y", x: 0, y: 0 }],
            x_columns: ["a"], y_columns: ["b"],
            axis_levels: { a: levels, b: levels },
          };
          const layout = (angle) => ({
            width: 1000, height: 800, margin: { l: 250, r: 30, t: 54, b: 250 },
            xaxis: { range, domain: [0, 1], ...(angle === null ? {} : { tickangle: angle }) },
            yaxis: { range, domain: [0, 1], tickangle: 45 },
          });
          const pick = (l) => ({ x: [l.xaxis.tickvals, l.xaxis.ticktext], y: [l.yaxis.tickvals, l.yaxis.ticktext] });
          const want = {
            x: Object.values(bandTicks(levels, range, 720, false, 0)),
            y: Object.values(bandTicks(levels, range, 496, true, 44)),
          };
          return {
            want,
            plain: [null, 0, 90, -45].map((a) => pick(withBandTicks(layout(a), meta))),
            leftOnly: [null, 90].map((a) => pick(withBandTicks(layout(a), meta, { left: true })).x),
            zero: pick(withBandTicks(layout(0), meta, { left: true, bottom: true })).x,
          };
        }""",
        HAND_LEVELS,
    )
    for plain in result["plain"]:
        assert plain == result["want"]
    for x in result["leftOnly"]:
        assert x == result["want"]["x"]
    # A level x set by hand ticks as before too.
    assert result["zero"] == result["want"]["x"]


def test_a_y_room_by_hand_cuts_the_labels_to_it(js_page: Page) -> None:
    """A room of 200 pixels draws longer labels than 44 pixels do, none wider than 194 pixels, at the same step."""
    result = js_page.evaluate(
        HAND_TICKS,
        {"levels": HAND_LEVELS, "length": 600, "across": True, "room": 194, "angle": None},
    )
    hand, plain = result["hand"], result["plain"]
    assert hand["tickvals"] == plain["tickvals"]
    assert max(result["handWidths"]) <= 194
    assert max(result["plainWidths"]) <= 44
    for long, short in zip(hand["ticktext"], plain["ticktext"], strict=True):
        assert len(long) > len(short)


@pytest.mark.parametrize("angle", [90, 45, -45])
def test_an_x_at_an_angle_below_a_margin_by_hand(js_page: Page, angle: int) -> None:
    """At an angle, the labels below a margin of 200 pixels reach no lower than 194 pixels turned, at the smaller of the level step and the step that keeps them apart."""
    length = 1000
    result = js_page.evaluate(
        HAND_TICKS,
        {"levels": HAND_LEVELS, "length": length, "across": False, "room": 194, "angle": angle},
    )
    hand, plain = result["hand"], result["plain"]
    turn = math.radians(angle)
    per_band = length / len(HAND_LEVELS)
    level_step = plain["tickvals"][1] - plain["tickvals"][0]
    apart = max(1, math.ceil(16 / abs(math.sin(turn)) / per_band))
    step = hand["tickvals"][1] - hand["tickvals"][0]
    assert step == min(level_step, apart)
    assert hand["tickvals"][0] == 0
    for width in result["handWidths"]:
        assert width * abs(math.sin(turn)) + 16 * abs(math.cos(turn)) <= 194
    assert all(text.endswith("…") for text in hand["ticktext"])
    if angle == 90:
        # Longer than the widest an x label is cut to without it.
        assert max(result["handWidths"]) > 120
        assert max(result["handWidths"]) > max(result["plainWidths"])


def test_an_x_without_an_angle_ticks_as_before(js_page: Page) -> None:
    """Level (no angle, or 0), an x below a margin set by hand ticks as without it."""
    for angle in [None, 0]:
        result = js_page.evaluate(
            HAND_TICKS,
            {"levels": HAND_LEVELS, "length": 1000, "across": False, "room": 194, "angle": angle},
        )
        assert result["hand"] == result["plain"]
