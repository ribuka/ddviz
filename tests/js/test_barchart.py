"""JS: barchart.js draws the bar charts on the image layers behind the points, side by side or stacked, and hover.js labels them (Issues #652, #653); a box on bars alone selects bars and fades the others (Issue #654); the error bars lie over the points (Issue #657); the value labels lie over every layer (Issue #658)."""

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
# `position` is the meta's `bar_position`, `bars` (when given) the bars of
# panel 0 and `nSeries` the series (series 2 yellow); `points` whether the
# panels draw the points (their facet levels are "a" and "b"). `shift`
# moves panel 0 and its points right by that many CSS px. `labels` turns
# the value labels on, in the tick labels' font of 12 px and the figure's
# font color magenta.
# Returns the [r, g, b, a] of the pixels at the CSS px `samples`.
PAINT = """async ({
  samples, reversed = false, cover = false, selection = null, inactive = 1, position = "dodge", bars = null, nSeries = 2,
  points = true, shift = 0, labels = false,
}) => {
  const { paintLayers } = await import("/static/js/layers.js");
  const { Composites } = await import("/static/js/composite.js");
  const canvas = document.createElement("canvas");
  canvas.width = 200;
  canvas.height = 100;
  const ctx = canvas.getContext("2d");
  const xaxis = (offset) => ({ _offset: offset, _length: 80, l2p: (v) => ((v + 0.5) * 80) / 3 });
  const yaxis = {
    _offset: 10, _length: 80, l2p: (v) => (reversed ? 40 + v : 40 - v), tickfont: { size: 12, family: "sans-serif" },
  };
  const full = {
    xaxis: xaxis(10 + shift), xaxis2: xaxis(110), yaxis, yaxis2: yaxis, font: { color: "#ff00ff" },
  };
  const image = (fill) => {
    const made = new OffscreenCanvas(160, 80);
    fill(made.getContext("2d"));
    return made;
  };
  const colors = ["#ff0000", "#0000ff", "#ffff00"];
  const bitmaps = [
    image((ic) => {
      ic.fillStyle = "#00ff00";
      // Row 0 of a tile is the bottom bin: canvas y 30..50 is rows 40..60.
      if (cover) ic.fillRect(0, 40, 20, 20);
    }),
    image(() => {}),
  ];
  const panel = (xa, ya, bars, facet) => ({
    x: 0, y: 0, xaxis: xa, yaxis: ya, facet, points, smooths: [], boxes: [], hist: null, bars,
  });
  const meta = {
    hist_only: false,
    color: { kind: "levels", shapes: 1, column: "c" },
    series: ["u", "v", "w"].slice(0, nSeries),
    colors,
    marker_size: 5,
    grid: { n_series: nSeries, width: 80, height: 80 },
    bar_position: position,
    bar_stat: "mean",
    y_columns: ["price"],
    temporal: {},
    ncol: 2,
    x_ranges: [[-0.5, 2.5]],
    y_ranges: [reversed ? [40, -40] : [-40, 40]],
    y_log: [false],
    panels: [
      panel("x", "y", bars ?? [[0, 0, 5, 20], [0, 1, 3, -10], [1, 0, 2, 30], [2, 0, 9, 100]], ["a"]),
      panel("x2", "y2", [[1, 1, 7, -30]], ["b"]),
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
    barLabels: () => labels,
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
  bar_error: "none",
  panels: [{ x: 0, y: 0, points: false, bars: [[0, 0, 5, 20, null, null], [1, 1, 3, -10, null, null]] }],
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
    assert [f and f["bar"] for f in found] == [
        [0, 0, 5, 20, None, None], None, None, [1, 1, 3, -10, None, None], None, None, None
    ]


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
          return barStatLines(({META})(extra), 0, {{ bar: [1, 1, 1234, -10], total: null, share: null }});
        }}""",
        extra,
    )
    assert found == lines


def test_the_label_formats_a_fraction_as_the_box_label_does(js_page: Page) -> None:
    """A value with a fraction shows 6 digits, as the label of a box plot."""
    found = js_page.evaluate(
        f"""async () => {{
          const {{ barStatLines }} = await import("/static/js/hover.js");
          return barStatLines(({META})({{}}), 0, {{ bar: [0, 0, 5, 12.5], total: null, share: null }});
        }}"""
    )
    assert found == ["g: a", "c: u", "Mean(price): 12.5000", "Rows: 5"]


# ---- stacked bars (Issue #653) ----

# Level 0: series 0 at 20, series 1 at -10, series 2 at -5; level 1: series
# 0 at 5, series 1 at 0, series 2 without rows.
STACKED = [[0, 0, 5, 20], [0, 1, 3, -10], [0, 2, 4, -5], [1, 0, 2, 5], [1, 1, 1, 0]]


def segments(page: Page, bars: list, position: str, order: list) -> list:
    """Return `barSegments` of a panel of `bars` as ``[series, from, to, total, share]``, in its order."""
    return page.evaluate(
        """async ([bars, position, order]) => {
          const { barSegments } = await import("/static/js/barchart.js");
          return barSegments({ bars }, position, order).map((s) => [s.bar[1], s.from, s.to, s.total, s.share]);
        }""",
        [bars, position, order],
    )


def test_stacked_bars_stack_the_positive_values_up_and_the_negative_ones_down_in_the_legends_order(js_page: Page) -> None:
    """Of each level, the positive values stack up from 0 and the negative ones down, each in the order given (the bottom first); a value of 0 and a series without rows have no segment."""
    assert segments(js_page, STACKED, "stack", [0, 1, 2]) == [
        [0, 0, 20, 5, None],
        [1, 0, -10, 5, None],
        [2, -10, -15, 5, None],
        [0, 0, 5, 5, None],
    ]
    # The legend's order the other way: the segments swap, the ends stay.
    assert sorted(segments(js_page, STACKED, "stack", [2, 1, 0])) == [
        [0, 0, 5, 5, None],
        [0, 0, 20, 5, None],
        [1, -5, -15, 5, None],
        [2, 0, -5, 5, None],
    ]


def test_bars_stacked_to_100_percent_take_the_shares_of_the_absolute_values(js_page: Page) -> None:
    """The segments of "fill" are the shares of the sum of the absolute values of the level, the positive ones up from 0 and the negative ones down; a level of a sum of 0 has none."""
    bars = [
        # Sums 2, 4, 5, -1, -2: 14 is 100 %.
        [0, 0, 1, 2], [0, 1, 1, 4], [0, 2, 1, 5], [0, 3, 1, -1], [0, 4, 1, -2],
        # Counts.
        [1, 0, 3, 3], [1, 1, 1, 1],
        # A sum of 0.
        [2, 0, 2, 0], [2, 1, 2, 0],
    ]
    found = segments(js_page, bars, "fill", [0, 1, 2, 3, 4])
    by_level = {}
    for series, start, end, total, share in found:
        by_level.setdefault(total, []).append((series, start, end, share))
    level0 = by_level[8]
    assert max(end for _, _, end, _ in level0) == pytest.approx(1100 / 14)
    assert min(end for _, _, end, _ in level0) == pytest.approx(-300 / 14)
    assert [(s, pytest.approx(a), pytest.approx(b), pytest.approx(share)) for s, a, b, share in level0] == [
        (0, 0, 200 / 14, 200 / 14),
        (1, 200 / 14, 600 / 14, 400 / 14),
        (2, 600 / 14, 1100 / 14, 500 / 14),
        (3, 0, -100 / 14, 100 / 14),
        (4, -100 / 14, -300 / 14, 200 / 14),
    ]
    assert by_level[4] == [(0, 0, 75, 75), (1, 75, 100, 25)]
    assert set(by_level) == {8, 4}


def test_a_hidden_series_keeps_its_place_in_the_stack(js_page: Page) -> None:
    """A series drawn invisible (inactive at opacity 0) is not found under the cursor, but the others keep their segments, the share of 100 % too."""
    found = js_page.evaluate(
        f"""async () => {{
          const {{ barStatAt }} = await import("/static/js/barchart.js");
          const meta = ({META})({{
            grid: {{ n_series: 3 }},
            series: ["u", "v", "w"],
            bar_stat: "sum",
            bar_position: "fill",
            panels: [{{ x: 0, y: 0, points: false, bars: [[0, 0, 1, 1], [0, 1, 1, 1], [0, 2, 1, 2]] }}],
          }});
          const at = (y, hidden) => {{
            const placed = barStatAt(meta, 0, 0.3, y, hidden);
            return placed && [placed.bar[1], placed.from, placed.to, placed.share];
          }};
          return [at(60, new Set()), at(60, new Set([0, 1])), at(40, new Set([1])), at(10, new Set([0]))];
        }}"""
    )
    assert found == [[2, 50, 100, 50], [2, 50, 100, 50], None, None]


def test_stacked_bars_lie_on_one_another_in_the_middle_of_the_band(js_page: Page) -> None:
    """Stacked, the bars of a level stand in one bar of the band's 0.8 times 0.8, at 0.6 of their colors: series 0 up from 0, series 1 and 2 down; an inactive series keeps its place."""
    # Level 0 spans canvas x 14.8..31.9, level 1 41.5..58.5; 0 at canvas y 50.
    samples = {
        (23, 40): RED,
        (23, 31): RED,
        (23, 28): NONE,
        (16, 40): RED,
        (13, 40): NONE,
        (33, 40): NONE,
        (23, 55): BLUE,
        (23, 62): [255, 255, 0, BAR],
        (23, 67): NONE,
        (50, 47): RED,
        (50, 43): NONE,
        (50, 52): NONE,
    }
    found = paint(js_page, list(samples), position="stack", bars=STACKED, nSeries=3)
    assert found == [pytest.approx(pixel, abs=2) for pixel in samples.values()]
    # Series 1 inactive at 0.5: fainter, at the same place, series 2 still under it.
    found = paint(js_page, [(23, 55), (23, 62)], position="stack", bars=STACKED, nSeries=3, inactive=0.5)
    assert found == [pytest.approx([0, 0, 255, 0.3 * 255], abs=2), pytest.approx([255, 255, 0, BAR], abs=2)]


@pytest.mark.parametrize(
    ("position", "y", "lines"),
    [
        ("stack", 10, ["g: a", "c: r", "Sum(price): 5", "Rows: 1", "Total: 8"]),
        ("fill", 60, ["g: a", "c: r", "Sum(price): 5", "Rows: 1", "Total: 8", "Share: 35.7%"]),
        ("fill", -15, ["g: a", "c: t", "Sum(price): -2", "Rows: 1", "Total: 8", "Share: 14.3%"]),
    ],
    ids=["stack", "fill", "fill-negative"],
)
def test_the_label_of_a_stacked_bar_adds_the_total_and_the_share(js_page: Page, position: str, y: float, lines: list) -> None:
    """The label of a stacked bar adds the sum of the values of its level, and of a bar stacked to 100 % its share with one decimal."""
    found = js_page.evaluate(
        f"""async ([position, y]) => {{
          const {{ barStatAt }} = await import("/static/js/barchart.js");
          const {{ barStatLines }} = await import("/static/js/hover.js");
          const meta = ({META})({{
            grid: {{ n_series: 5 }},
            series: ["p", "q", "r", "s", "t"],
            bar_stat: "sum",
            bar_position: position,
            panels: [{{ x: 0, y: 0, points: false, bars: [[0, 0, 1, 2], [0, 1, 1, 4], [0, 2, 1, 5], [0, 3, 1, -1], [0, 4, 1, -2]] }}],
          }});
          return barStatLines(meta, 0, barStatAt(meta, 0, 0.1, y));
        }}""",
        [position, y],
    )
    assert found == lines


# ---- a box on bars alone (Issue #654) ----

# The boxes of tests/compute/test_selection.py along x, over 4 levels of 2
# series: the bar of level l and series 0 spans l - 0.36 .. l - 0.04, that
# of series 1 l + 0.04 .. l + 0.36; a stack l - 0.32 .. l + 0.32.
FOUR_LEVELS = [[level, series, 10, 50 - 10 * series] for level in range(4) for series in range(2)]


@pytest.mark.parametrize(
    ("position", "x_range", "bars"),
    [
        ("dodge", [0.75, 0.85], [[1, 0]]),
        ("dodge", [0.6, 2.4], [[1, 0], [1, 1], [2, 0], [2, 1]]),
        ("dodge", [0.85, 0.75], [[1, 0]]),
        ("dodge", [1.4, 1.6], []),
        ("stack", [0.75, 0.85], [[1, 0], [1, 1]]),
        ("fill", [1.33, 1.67], []),
    ],
    ids=["one-bar", "two-levels", "descending", "between-bands", "stack", "between-stacks"],
)
def test_a_box_overlaps_the_bars_of_its_x_range(js_page: Page, position: str, x_range: list, bars: list) -> None:
    """`barsInBox` finds the bars whose span its x range overlaps, as the server selects their rows: one series' slot side by side, the whole stack stacked."""
    found = js_page.evaluate(
        """async ([bars, position, xRange]) => {
          const { barsInBox } = await import("/static/js/barchart.js");
          const meta = { grid: { n_series: 2 }, bar_position: position, panels: [{ bars }] };
          return barsInBox(meta, 0, xRange).map((bar) => [bar[0], bar[1]]);
        }""",
        [FOUR_LEVELS, position, x_range],
    )
    assert found == bars


@pytest.mark.parametrize(
    ("position", "bar", "box"),
    [
        ("dodge", [1, 0, 5, 30], [[0.64, 0.96], [0, 30]]),
        ("dodge", [0, 1, 3, -10], [[0.04, 0.36], [-10, 0]]),
        ("stack", [0, 1, 3, -10], [[-0.32, 0.32], [-15, 20]]),
        ("fill", [0, 0, 5, 20], [[-0.32, 0.32], [-100 * 15 / 35, 100 * 20 / 35]]),
    ],
    ids=["dodge", "negative", "stack", "fill"],
)
def test_the_box_of_a_bar_spans_the_bar(js_page: Page, position: str, bar: list, box: list) -> None:
    """`barBox` spans a bar side by side from 0 to its value, and stacked the whole stack of its level from its lowest to its highest end."""
    found = js_page.evaluate(
        """async ([position, bar]) => {
          const { barBox } = await import("/static/js/barchart.js");
          const bars = [[0, 0, 5, 20], [0, 1, 3, -10], [0, 2, 4, -5], [1, 0, 5, 30]];
          const meta = { grid: { n_series: 3 }, bar_position: position, panels: [{ bars }] };
          const { x_range, y_range } = barBox(meta, 0, bars.find((b) => b[0] === bar[0] && b[1] === bar[1]));
          return [x_range, y_range];
        }""",
        [position, bar],
    )
    if position == "dodge":
        # Three series: slots of 0.8 / 3, a bar 0.8 of it.
        slot = 0.8 / 3
        middle = bar[0] - 0.4 + slot * (bar[1] + 0.5)
        box = [[middle - slot * 0.4, middle + slot * 0.4], box[1]]
    assert found == [pytest.approx(box[0]), pytest.approx(box[1])]


# A box on panel 0 ("a") over the slot of series 0 of level 1.
BOX = {"at": '[["a"],0,0]', "panel": 0, "x_range": [0.75, 0.85], "y_range": [0, 10]}
FADED_RED = [255, 0, 0, BAR * 0.25]
FADED_BLUE = [0, 0, 255, BAR * 0.25]


@pytest.mark.parametrize("layer", [False, True], ids=["box", "layer"])
def test_a_box_on_bars_alone_fades_the_bars_it_does_not_select(js_page: Page, layer: bool) -> None:
    """Without the points, the bar the box overlaps stays at 0.6 and every other bar, in its panel or another, fades to 0.25 of it; before and after the layer comes."""
    selection = {"box": BOX, "bitmaps": [], "meta": {"grid": {"n_series": 2, "width": 80, "height": 80}, "panels": []}} if layer else {"box": BOX}
    samples = {
        (44, 40): RED,
        (18, 40): FADED_RED,
        (28, 55): FADED_BLUE,
        (155, 78): FADED_BLUE,
    }
    found = paint(js_page, list(samples), points=False, selection=selection)
    assert found == [pytest.approx(pixel, abs=2) for pixel in samples.values()]


def test_a_box_on_points_over_bars_fades_no_bar(js_page: Page) -> None:
    """With the points, the same box selects points: every bar stays at 0.6."""
    found = paint(js_page, [(44, 40), (18, 40)], selection={"box": BOX})
    assert found == [pytest.approx(RED, abs=2), pytest.approx(RED, abs=2)]


# ---- error bars (Issue #657) ----

# Panel 0 moved right by half a CSS px: the middle of series 0 of level 0
# lies at canvas x 18.5 and that of series 1 of level 2 at 82.5, where a
# line of 1.5 px covers the pixel column 18 (82) whole; an end at y value
# v.5 lies at canvas y 49.5 - v, where a line covers row 49 - v whole. The
# caps of series 0 of level 0 span canvas x 16.4..20.6. Series 0 of level 0
# has the error bar 10.5..30.5 (canvas y 39.5..19.5) over its bar 0..20
# (canvas y 30..50); series 0 of level 1, a single row, has none; series 1
# of level 2 has the error bar 5.5..15.5 (canvas y 44.5..34.5) over its
# bar 0..10 (canvas y 40..50).
ERROR_BARS = [[0, 0, 5, 20, 10.5, 30.5], [1, 0, 1, 30, None, None], [2, 1, 4, 10, 5.5, 15.5]]
LINE_RED = [255, 0, 0, 255]


def paint_errors(page: Page, samples: list, **kwargs: object) -> list[list[int]]:
    """Return the pixels of `samples` after painting the bars of `ERROR_BARS` with their error bars."""
    return paint(page, samples, bars=ERROR_BARS, shift=0.5, **kwargs)


def test_an_error_bar_runs_from_its_low_end_to_its_high_end_with_caps(js_page: Page) -> None:
    """The vertical line at the bar's middle, and a cap half the bar's width at each end, are of the series' color at its full opacity; nothing lies past the ends or the caps."""
    samples = {
        # The vertical line above the bar, and over it.
        (18, 25): LINE_RED,
        (18, 35): LINE_RED,
        # Past the high end, and beside the line above the bar.
        (18, 17): NONE,
        (21, 25): NONE,
        # The caps at the high end (row 19) and the low end (row 39).
        (17, 19): LINE_RED,
        (17, 39): LINE_RED,
        # Past the caps: above the bar nothing, in the bar the bar alone.
        (15, 19): NONE,
        (22, 19): NONE,
        (15, 39): RED,
    }
    found = paint_errors(js_page, list(samples))
    assert found == [pytest.approx(pixel, abs=2) for pixel in samples.values()]


def test_a_bar_of_a_single_row_has_no_error_bar(js_page: Page) -> None:
    """The bar whose ends are null draws its bar alone: its middle is of the bar's opacity, and nothing lies above it."""
    found = paint_errors(js_page, [(45, 30), (45, 15)])
    assert found == [pytest.approx(RED, abs=2), NONE]


def test_the_error_bars_lie_over_the_points(js_page: Page) -> None:
    """Over the points, the error bar's line keeps the series' color, and the points lie over the bar beside it."""
    found = paint_errors(js_page, [(18, 35), (16, 35)], cover=True)
    assert found == [pytest.approx(LINE_RED, abs=2), [0, 255, 0, 255]]


def test_an_error_bar_takes_its_series_opacity_in_the_legend(js_page: Page) -> None:
    """A series at 0.5 in the legend draws its error bars at 0.5, not at the bars' 0.6."""
    found = paint_errors(js_page, [(82, 37), (18, 25)], inactive=0.5)
    assert found == [pytest.approx([0, 0, 255, 0.5 * 255], abs=2), pytest.approx(LINE_RED, abs=2)]


def test_a_box_on_bars_alone_fades_the_error_bars_of_the_bars_it_does_not_select(js_page: Page) -> None:
    """The error bar of a bar the box does not select fades with it to 0.25; a selection of points fades no error bar."""
    found = paint_errors(js_page, [(18, 25)], points=False, selection={"box": BOX})
    assert found == [pytest.approx([255, 0, 0, 0.25 * 255], abs=2)]
    found = paint_errors(js_page, [(18, 25)], selection={"box": BOX})
    assert found == [pytest.approx(LINE_RED, abs=2)]


@pytest.mark.parametrize(
    ("error", "name"),
    [("se", "Standard error"), ("sd", "Standard deviation"), ("ci95", "95% confidence interval")],
)
def test_the_label_of_a_bar_adds_its_error_bar(js_page: Page, error: str, name: str) -> None:
    """The label of a bar with an error bar adds its ends, formatted as the statistic, after its rows; a bar of a single row and bars without error bars add none."""
    found = js_page.evaluate(
        f"""async (error) => {{
          const {{ barStatLines }} = await import("/static/js/hover.js");
          const meta = ({META})({{ bar_error: error }});
          return [
            barStatLines(meta, 0, {{ bar: [0, 0, 5, 12.5, 10.25, 14.75], total: null, share: null }}),
            barStatLines(meta, 0, {{ bar: [1, 1, 1, -10, null, null], total: null, share: null }}),
          ];
        }}""",
        error,
    )
    assert found == [
        ["g: a", "c: u", "Mean(price): 12.5000", "Rows: 5", f"{name}: 10.2500 – 14.7500"],
        ["g: b", "c: v", "Mean(price): -10", "Rows: 1"],
    ]


# ---- value labels (Issue #658) ----

# The value labels of panel 0 of a meta of x column g and y column price:
# its x axis spans -0.5..2.5 over canvas x 0..300 (100 px a level), its y
# axis `y` = [lo, hi, length] from canvas y 0 down to `length` (-50..50
# over 200 px by default: 2 px a unit, 0 at y 100; `reversed` turns it
# upside down). Text is 4 px a character wide and 10 px high (the tick
# labels' size), the figure's font gray. Series 0 is red, 1 blue, 2 and
# up yellow; series 1 has the legend's opacity `inactive`. With 2 series,
# the slots are 40 px wide, the middle of series s of level l at canvas x
# 100 l + 30 + 40 s; stacked bars are 64 px wide, the middle of level l at
# 100 l + 50. Returns `[text, x, y, color]` of each label, x and y to 6
# decimal places.
LABELS = """async ({ bars, extra = {}, y = [-50, 50, 200], reversed = false, inactive = 1 }) => {
  const { barLabels } = await import("/static/js/barchart.js");
  const [lo, hi, length] = y;
  const scale = (v) => (length * (hi - v)) / (hi - lo);
  const full = {
    xaxis: { _offset: 0, _length: 300, l2p: (v) => (v + 0.5) * 100 },
    yaxis: {
      _offset: 0, _length: length, l2p: (v) => (reversed ? length - scale(v) : scale(v)),
      tickfont: { size: 10, family: "sans-serif" },
    },
    font: { color: "#444444" },
  };
  const meta = {
    grid: { n_series: 2 }, y_columns: ["price"], temporal: {}, bar_stat: "mean", bar_position: "dodge",
    panels: [{ x: 0, y: 0, xaxis: "x", yaxis: "y", bars }], ...extra,
  };
  const colors = ["#ff0000", "#0000ff", "#ffff00", "#ffff00", "#ffff00", "#ffff00", "#ffff00", "#ffff00"];
  const alpha = (s) => (s === 1 ? inactive : 1);
  return barLabels(meta, full, 0, colors, alpha, (text) => 4 * text.length).map((l) => [
    l.text, Math.round(l.x * 1e6) / 1e6, Math.round(l.y * 1e6) / 1e6, l.color,
  ]);
}"""
GRAY = "#444444"
BLACK = "#000000"
WHITE = "#ffffff"


def labels(page: Page, bars: list, **kwargs: object) -> list:
    """Return the value labels of panel 0 of `bars` with `LABELS`, as ``[text, x, y, color]``."""
    return page.evaluate(LABELS, {"bars": bars, **kwargs})


def test_a_label_lies_past_the_tip_of_its_bar_up_or_down(js_page: Page) -> None:
    """A positive bar's label lies above its tip and a negative one's below, 3 px off, centered on the bar, in the tick labels' color; a bar of 0 takes its label above 0."""
    found = labels(js_page, [[0, 0, 5, 20, None, None], [0, 1, 3, -10, None, None], [1, 0, 2, 0, None, None]])
    assert found == [
        # The tip at y 60: the text spans 47..57.
        ["20", 30, 52, GRAY],
        # The tip at y 120: the text spans 123..133.
        ["-10", 70, 128, GRAY],
        ["0", 130, 92, GRAY],
    ]


def test_on_a_reversed_axis_a_label_lies_past_the_tip_the_bar_grows_to(js_page: Page) -> None:
    """With the y axis reversed, a positive bar grows down and its label lies below its tip; a negative one's above."""
    found = labels(js_page, [[0, 0, 5, 20, None, None], [0, 1, 3, -10, None, None]], reversed=True)
    assert found == [["20", 30, 148, GRAY], ["-10", 70, 72, GRAY]]


def test_a_label_past_the_panel_moves_inside_the_tip_in_black_or_white(js_page: Page) -> None:
    """A bar reaching the panel's top takes its label inside its tip, black on red and white on blue (the higher contrast); one past the top, inside the panel's edge."""
    found = labels(js_page, [[1, 0, 2, 48, None, None], [1, 1, 2, 80, None, None], [2, 1, 2, -45, None, None]])
    assert found == [
        # The tip at y 4: outside would span -9..1; inside, 3 px under the tip.
        ["48", 130, 12, BLACK],
        # The tip past the top (y -60): inside the edge at y 0.
        ["80", 170, 8, WHITE],
        # The tip at y 190: outside would span 193..203.
        ["-45", 270, 182, WHITE],
    ]


def test_a_bar_shorter_than_its_label_has_none(js_page: Page) -> None:
    """In a panel too low for the label outside, a bar shorter than the text has no label, and one just as long as the text has it in its middle."""
    # 0..7 over 14 px: 2 px a unit, 0 at the bottom.
    found = labels(js_page, [[0, 0, 5, 4, None, None], [1, 0, 5, 5, None, None], [2, 0, 5, 6, None, None]], y=[0, 7, 14])
    assert found == [
        # The bar 4..14 (10 px, as high as the text): its middle.
        ["5", 130, 9, BLACK],
        # The bar 2..14: 3 px under its tip, but no further than its middle.
        ["6", 230, 8, BLACK],
    ]


def test_a_label_wider_than_its_series_slot_is_left_out(js_page: Page) -> None:
    """With 8 series, the slots are 10 px wide: a label of 2 characters (8 px) is written, one of 3 (12 px) is not, outside or inside."""
    bars = [[0, 0, 5, 20, None, None], [0, 1, 5, 100, None, None], [1, 0, 5, 49, None, None], [1, 1, 5, 490, None, None]]
    found = labels(js_page, bars, extra={"grid": {"n_series": 8}})
    assert [label[0] for label in found] == ["20", "49"]


def test_the_label_of_a_series_hidden_in_the_legend_is_left_out(js_page: Page) -> None:
    """A series of opacity 0 in the legend has no labels; one of 0.5 has them."""
    bars = [[0, 0, 5, 20, None, None], [0, 1, 3, -10, None, None]]
    assert [label[0] for label in labels(js_page, bars, inactive=0)] == ["20"]
    assert [label[0] for label in labels(js_page, bars, inactive=0.5)] == ["20", "-10"]


@pytest.mark.parametrize(
    ("extra", "value", "text"),
    [
        ({}, 12.5, "12.5000"),
        ({"temporal": {"price": "duration"}}, 90.25, "90.2500"),
        ({"bar_stat": "count"}, 12345, "12,345"),
        ({"bar_stat": "sum"}, -3, "-3"),
    ],
    ids=["mean", "duration", "count", "sum"],
)
def test_a_label_writes_the_statistic_as_the_hover_does(js_page: Page, extra: dict, value: float, text: str) -> None:
    """The text is the statistic as the hover writes it (a duration in seconds, 6 digits), and a count with separators."""
    found = labels(js_page, [[0, 0, 5, value, None, None]], extra={"grid": {"n_series": 1}, **extra}, y=[-20000, 20000, 200])
    assert [label[0] for label in found] == [text]


def test_a_label_lies_past_the_end_of_its_error_bar(js_page: Page) -> None:
    """A bar with an error bar takes its label past the error bar's end away from 0; one whose end leaves the panel, inside its tip."""
    bars = [[0, 0, 5, 20, 10.5, 30.5], [0, 1, 5, -10, -15, -5], [2, 0, 5, 20, 10, 49]]
    assert labels(js_page, bars) == [
        # The high end at y 39.
        ["20", 30, 31, GRAY],
        # The low end at y 130.
        ["-10", 70, 138, GRAY],
        # The high end at y 2: inside the tip at y 60.
        ["20", 230, 68, BLACK],
    ]


def test_stacked_labels_lie_in_the_middle_of_their_segments(js_page: Page) -> None:
    """Stacked, a label lies in the middle of its segment in black or white; a segment lower than the text has none."""
    bars = [[0, 0, 5, 30, None, None], [0, 1, 3, 4, None, None], [1, 1, 2, -20, None, None]]
    assert labels(js_page, bars, extra={"bar_position": "stack", "bar_stat": "sum"}) == [
        # 0..30 is y 100..40.
        ["30", 50, 70, BLACK],
        # 0..-20 is y 100..140; 30..34 (8 px) has none.
        ["-20", 150, 120, WHITE],
    ]


def test_a_stacked_label_wider_than_the_bar_is_left_out(js_page: Page) -> None:
    """Stacked bars are 64 px wide: a label of 16 characters (64 px) is written, one of 17 is not."""
    bars = [[0, 0, 5, -123456789012345, None, None], [1, 0, 5, -1234567890123456, None, None]]
    extra = {"bar_position": "stack", "bar_stat": "sum", "grid": {"n_series": 1}}
    found = labels(js_page, bars, extra=extra, y=[-2e15, 1e14, 200])
    assert [label[0] for label in found] == ["-123456789012345"]


def test_labels_of_bars_stacked_to_100_percent_write_their_shares(js_page: Page) -> None:
    """Stacked to 100 %, a label writes its segment's share to 1 decimal place with %, in its middle."""
    bars = [[0, 0, 5, 30, None, None], [0, 1, 3, 4, None, None]]
    found = labels(js_page, bars, extra={"bar_position": "fill", "bar_stat": "sum"}, y=[-5, 105, 220])
    # 30 / 34 = 88.235 % is y 210..33.53, and the rest y 33.53..10.
    assert found == [
        ["88.2%", 50, pytest.approx(121.7647, abs=1e-3), BLACK],
        ["11.8%", 50, pytest.approx(21.7647, abs=1e-3), WHITE],
    ]


# The bars of one series, level 0 at 20 (canvas x 14.8..31.9, y 30..50)
# and level 1 at 5 (canvas x 41.5..58.5, y 45..50), whose labels lie at
# canvas y 21 and 36 (12 px high) over x 23.3 and 50.
ONE_SERIES = [[0, 0, 5, 20], [1, 0, 2, 5]]
MAGENTA = (255, 0, 255)


def region(x0: int, y0: int, x1: int, y1: int) -> list:
    """Return the CSS px of the rectangle (x0, y0)..(x1, y1), its ends in it."""
    return [(x, y) for y in range(y0, y1 + 1) for x in range(x0, x1 + 1)]


def magenta(pixels: list) -> list:
    """Return the alphas of the pixels of `pixels` that are of the text's color (magenta, more red and blue than green)."""
    return [a for r, g, b, a in pixels if a and r > 128 and b > 128 and g < 128]


def test_the_labels_are_painted_over_the_bars(js_page: Page) -> None:
    """With the labels on, the text's color is painted above the bar's tip; off, nothing is."""
    above = region(14, 14, 33, 28)
    assert magenta(paint(js_page, above, bars=ONE_SERIES, nSeries=1, labels=True))
    assert not any(a for *_, a in paint(js_page, above, bars=ONE_SERIES, nSeries=1))


def test_the_labels_lie_over_the_points(js_page: Page) -> None:
    """A label over the opaque points of the panel keeps the text's color: the labels lie over every layer."""
    # The bar at 5 (canvas y 45..50) takes its label at canvas y 36, over the
    # points' canvas x 10..30, y 30..50.
    over_points = region(14, 30, 30, 42)
    painted = paint(js_page, over_points, bars=[[0, 0, 5, 5]], nSeries=1, labels=True, cover=True)
    assert magenta(painted)


def test_a_box_on_bars_alone_fades_the_labels_of_the_bars_it_does_not_select(js_page: Page) -> None:
    """The label of a bar the box does not select fades with it to 0.25; that of the bar selected does not."""
    level_0 = region(14, 14, 33, 28)
    level_1 = region(41, 29, 58, 43)
    kwargs = {"bars": ONE_SERIES, "nSeries": 1, "labels": True, "points": False}
    plain = paint(js_page, level_0 + level_1, **kwargs)
    faded = paint(js_page, level_0 + level_1, selection={"box": BOX}, **kwargs)
    n = len(level_0)
    assert max(magenta(faded[:n])) == pytest.approx(max(magenta(plain[:n])) * 0.25, abs=2)
    assert max(magenta(faded[n:])) == max(magenta(plain[n:]))
