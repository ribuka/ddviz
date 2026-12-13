"""JS: barchart.js draws the bar charts on the image layers behind the points, and hover.js labels them (Issue #652)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# Paints the layers (layers.js) of two panels on a canvas of 200 × 100 CSS
# px. Each panel spans 3 levels at x positions -0.5..2.5 and y values
# -40..40, 1 CSS px a y unit: panel 0 spans x 10..90, panel 1 x 110..190,
# both y 10..90, the value 0 at y 50 (at y 50 too with `reversed`, the
# values then growing down). Series 0 is red and series 1 blue; the bar of
# level l and series s lies at x position l - 0.2 + 0.4 s, 0.32 wide
# (`span`, boxes.js): series 0 of level 0 at canvas x 13.7..22.3, series 1
# at 24.4..32.9, series 0 of level 1 at 40.4..48.9, series 0 of level 2 at
# 67.0..75.6, series 1 of level 1 at 151.0..159.6 (panel 1). `cover` puts
# an opaque green point layer of series 0 over the canvas x 10..30, y
# 30..50 of panel 0 (none elsewhere). `selection` and
# `inactive` (the legend's opacity of series 1) as in test_outliers.py.
# Returns the [r, g, b, a] of the pixels at the CSS px `samples`.
PAINT = """async ({ samples, reversed = false, cover = false, selection = null, inactive = 1 }) => {
  const { paintLayers } = await import("/static/js/layers.js");
  const { Composites } = await import("/static/js/composite.js");
  const canvas = document.createElement("canvas");
  canvas.width = 200;
  canvas.height = 100;
  const ctx = canvas.getContext("2d");
  const xaxis = (offset) => ({ _offset: offset, _length: 80, l2p: (v) => ((v + 0.5) * 80) / 3 });
  const yaxis = { _offset: 10, _length: 80, l2p: (v) => (reversed ? 40 + v : 40 - v) };
  const full = { xaxis: xaxis(10), xaxis2: xaxis(110), yaxis, yaxis2: yaxis };
  const image = (fill) => {
    const made = new OffscreenCanvas(160, 80);
    fill(made.getContext("2d"));
    return made;
  };
  const colors = ["#ff0000", "#0000ff"];
  const bitmaps = [
    image((ic) => {
      ic.fillStyle = "#00ff00";
      // Row 0 of a tile is the bottom bin: canvas y 30..50 is rows 40..60.
      if (cover) ic.fillRect(0, 40, 20, 20);
    }),
    image(() => {}),
  ];
  const panel = (xa, ya, bars) => ({
    x: 0, y: 0, xaxis: xa, yaxis: ya, points: true, smooths: [], boxes: [], hist: null, bars,
  });
  const meta = {
    hist_only: false,
    color: { kind: "levels", shapes: 1, column: "c" },
    series: ["u", "v"],
    colors,
    marker_size: 5,
    grid: { n_series: 2, width: 80, height: 80 },
    ncol: 2,
    x_ranges: [[-0.5, 2.5]],
    y_ranges: [reversed ? [40, -40] : [-40, 40]],
    y_log: [false],
    panels: [
      panel("x", "y", [[0, 0, 5, 20], [0, 1, 3, -10], [1, 0, 2, 30], [2, 0, 9, 100]]),
      panel("x2", "y2", [[1, 1, 7, -30]]),
    ],
  };
  const all = (n) => [...Array(n).keys()];
  const legend = {
    opacity: (s) => (s === 1 ? inactive : 1),
    colorOpacity: () => 1,
    order: all,
    lineOrder: all,
    pointOrder: all,
    inactive: new Set(),
  };
  const state = {
    meta,
    bitmaps,
    selection,
    legend,
    composites: new Composites(),
    histogram: () => ({ stat: "count", front: "points" }),
    smoothBand: () => "none",
  };
  paintLayers(ctx, full, new DOMMatrix([1, 0, 0, 1, 0, 0]), state);
  const { data } = ctx.getImageData(0, 0, 200, 100);
  return samples.map(([x, y]) => Array.from(data.slice((y * 200 + x) * 4, (y * 200 + x) * 4 + 4)));
}"""

BAR = 0.6 * 255
RED = [255, 0, 0, BAR]
BLUE = [0, 0, 255, BAR]
NONE = [0, 0, 0, 0]


def paint(page: Page, samples: list, **kwargs: object) -> list[list[int]]:
    """Return the pixels of `samples` after painting the layers with `PAINT`."""
    return page.evaluate(PAINT, {"samples": samples, **kwargs})


def test_the_bars_lie_in_the_slots_of_their_series_from_0_to_their_values(js_page: Page) -> None:
    """Each bar fills its series' slot of its level's band, from 0 up to its value, a negative one down, at 0.6 of its series' color; none spills out of it."""
    samples = {
        # Series 0 of level 0: 0..20 is canvas y 30..50.
        (18, 40): RED,
        (18, 31): RED,
        (18, 28): NONE,
        (18, 52): NONE,
        (14, 40): RED,
        (12, 40): NONE,
        (23, 40): NONE,
        # Series 1 of level 0, -10: canvas y 50..60.
        (28, 55): BLUE,
        (28, 45): NONE,
        (28, 62): NONE,
        # Series 0 of level 1, 30: canvas y 20..50.
        (44, 22): RED,
        (44, 18): NONE,
        # Series 1 of level 1 in panel 1, -30: canvas y 50..80.
        (155, 78): BLUE,
        (155, 82): NONE,
        (128, 70): NONE,
    }
    found = paint(js_page, list(samples))
    assert found == [pytest.approx(pixel, abs=2) for pixel in samples.values()]


def test_a_bar_is_clipped_to_its_panel(js_page: Page) -> None:
    """A bar past the panel's range stops at the panel's edge."""
    found = paint(js_page, [(71, 11), (71, 8)])
    assert found == [pytest.approx(RED, abs=2), NONE]


def test_on_a_reversed_axis_the_bars_run_down_from_0(js_page: Page) -> None:
    """On a reversed y axis a bar still runs from 0 to its value in the axis's values: a positive one down, a negative one up."""
    found = paint(js_page, [(18, 60), (18, 40), (28, 45), (28, 55)], reversed=True)
    assert found == [pytest.approx(RED, abs=2), NONE, pytest.approx(BLUE, abs=2), NONE]


def test_the_points_lie_over_the_bars_unfaded(js_page: Page) -> None:
    """The points are drawn over the bars at their own opacity: the bars do not fade them."""
    found = paint(js_page, [(18, 40), (44, 40)], cover=True)
    assert found == [[0, 255, 0, 255], pytest.approx(RED, abs=2)]


def test_a_selection_fades_the_points_but_not_the_bars(js_page: Page) -> None:
    """While rows are selected the points fade, the bars stay at 0.6 of their series' opacity."""
    found = paint(js_page, [(44, 40), (28, 55)], selection={})
    assert found == [pytest.approx(RED, abs=2), pytest.approx(BLUE, abs=2)]


def test_the_bars_take_their_series_opacity_in_the_legend(js_page: Page) -> None:
    """A series at 0.5 in the legend draws its bars at 0.6 × 0.5."""
    found = paint(js_page, [(28, 55), (18, 40)], inactive=0.5)
    assert found == [pytest.approx([0, 0, 255, 0.3 * 255], abs=2), pytest.approx(RED, abs=2)]


# A meta of one panel of x column g (levels a, b, c) and y column price,
# two series of color column c, statistic `stat`; `extra` goes into it.
META = """(extra) => ({
  grid: { n_series: 2 },
  x_columns: ["g"],
  y_columns: ["price"],
  axis_levels: { g: ["a", "b", "c"] },
  one_band: false,
  color: { column: "c", kind: "levels", shapes: 1 },
  series: ["u", "v"],
  symbol: null,
  temporal: {},
  bar_stat: "mean",
  panels: [{ x: 0, y: 0, points: false, bars: [[0, 0, 5, 20], [1, 1, 3, -10]] }],
  ...extra,
})"""


def test_the_bar_under_the_cursor_is_found(js_page: Page) -> None:
    """`barStatAt` finds the bar whose slot and span from 0 hold the position, not one of a hidden series."""
    found = js_page.evaluate(
        f"""async () => {{
          const {{ barStatAt }} = await import("/static/js/barchart.js");
          const meta = ({META})({{}});
          return [
            barStatAt(meta, 0, -0.2, 10), barStatAt(meta, 0, -0.2, 25), barStatAt(meta, 0, -0.2, -1),
            barStatAt(meta, 0, 1.2, -5), barStatAt(meta, 0, 1.2, 5), barStatAt(meta, 0, 0.9, -5),
            barStatAt(meta, 0, 1.2, -5, new Set([1])),
          ];
        }}"""
    )
    assert found == [[0, 0, 5, 20], None, None, [1, 1, 3, -10], None, None, None]


@pytest.mark.parametrize(
    ("extra", "lines"),
    [
        ({}, ["g: b", "c: v", "Mean(price): -10", "Rows: 1,234"]),
        ({"one_band": True}, ["c: v", "Mean(price): -10", "Rows: 1,234"]),
        ({"bar_stat": "sum", "temporal": {"price": "duration"}}, ["g: b", "c: v", "Sum(price): -10", "Rows: 1,234"]),
        ({"bar_stat": "median", "color": {"column": None, "kind": "levels", "shapes": 1}}, ["g: b", "Median(price): -10", "Rows: 1,234"]),
    ],
    ids=["levels", "one-band", "duration", "no-color"],
)
def test_the_label_of_a_bar_names_its_group_statistic_and_rows(js_page: Page, extra: dict, lines: list) -> None:
    """The label of a bar names its x level (none in the one band), its series, its statistic of y as "Mean(price)" and its rows."""
    found = js_page.evaluate(
        f"""async (extra) => {{
          const {{ barStatLines }} = await import("/static/js/hover.js");
          return barStatLines(({META})(extra), 0, [1, 1, 1234, -10]);
        }}""",
        extra,
    )
    assert found == lines


def test_the_label_formats_a_fraction_as_the_box_label_does(js_page: Page) -> None:
    """A value with a fraction shows 6 digits, as the label of a box plot."""
    found = js_page.evaluate(
        f"""async () => {{
          const {{ barStatLines }} = await import("/static/js/hover.js");
          return barStatLines(({META})({{}}), 0, [0, 0, 5, 12.5]);
        }}"""
    )
    assert found == ["g: a", "c: u", "Mean(price): 12.5000", "Rows: 5"]
