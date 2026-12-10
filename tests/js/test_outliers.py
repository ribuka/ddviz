"""JS: layers.js draws the outliers of box plots over points at the points' opacity, not faded with the rest (Issue #604)."""

from __future__ import annotations

import pytest
from playwright.sync_api import Page

pytestmark = pytest.mark.js

# Paints the layers (layers.js) of two panels of points under box plots on a
# canvas of 200 × 100 CSS px. Each panel's tile is 80 × 80 bins over x
# positions `xRange` (by default -0.5..1.5: levels 0 and 1, 40 bins a level;
# 1 bin a CSS px) and y positions
# 0..80 (1 bin a unit; on a log axis, `log`, positions 0..4 at 20 bins a
# decade). Panel 0 spans x 10..90, panel 1 x 110..190, both y 10..90. Every
# bin holds an opaque blue point of every series. `boxes` gives each panel's
# boxes (`[level, series, n, low, q1, median, q3, high]`); `hist` puts bars
# in panel 0 at level 1, drawn in front with `front` "hist". Returns the
# alpha (0..255) of the pixels at the CSS px `samples`.
PAINT = """async ({ boxes, samples, log = false, sizes = null, front = "points", hist = false, selection = null, xRange = [-0.5, 1.5] }) => {
  const { paintLayers } = await import("/static/js/layers.js");
  const { Composites } = await import("/static/js/composite.js");
  const canvas = document.createElement("canvas");
  canvas.width = 200;
  canvas.height = 100;
  const ctx = canvas.getContext("2d");
  const xaxis = (offset) => ({ _offset: offset, _length: 80, l2p: (v) => (v - xRange[0]) * (80 / (xRange[1] - xRange[0])) });
  const scale = log ? 20 : 1;
  const yaxis = { _offset: 10, _length: 80, l2p: (v) => 80 - v * scale, type: log ? "log" : "linear" };
  const full = { xaxis: xaxis(10), xaxis2: xaxis(110), yaxis, yaxis2: yaxis };
  const nSeries = sizes ? sizes.length : 1;
  const bitmaps = Array.from({ length: nSeries }, () => {
    const image = new OffscreenCanvas(160, 80);
    const ic = image.getContext("2d");
    ic.fillStyle = "#0000ff";
    ic.fillRect(0, 0, 160, 80);
    return image;
  });
  const bars = { axis: "x", edges: [-0.5, 0.5, 1.5], counts: [[0, [0, 5]]] };
  const panel = (p, xa, ya) => ({ x: 0, y: 0, xaxis: xa, yaxis: ya, points: true, smooths: [], boxes: boxes[p] });
  const meta = {
    hist_only: false,
    color: { kind: "levels", shapes: nSeries, column: "c" },
    series: Array.from({ length: nSeries }, (_, s) => `s${s}`),
    colors: Array(nSeries).fill("#ff0000"),
    symbol: sizes ? { sizes } : null,
    marker_size: 5,
    grid: { n_series: nSeries, width: 80, height: 80 },
    ncol: 2,
    x_ranges: [xRange],
    y_ranges: [log ? [0, 4] : [0, 80]],
    y_log: [log],
    panels: [
      { ...panel(0, "x", "y"), hist: hist ? bars : null },
      { ...panel(1, "x2", "y2"), hist: null },
    ],
  };
  const all = (n) => [...Array(n).keys()];
  const legend = {
    opacity: () => 1,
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
    histogram: () => ({ stat: "count", front }),
    smoothBand: () => "none",
  };
  paintLayers(ctx, full, new DOMMatrix([1, 0, 0, 1, 0, 0]), state);
  const { data } = ctx.getImageData(0, 0, 200, 100);
  return samples.map(([x, y]) => data[(y * 200 + x) * 4 + 3]);
}"""

# Screen x of panel 0 at level 0 beside its box (position -0.4), and at level 1.
LEVEL_0 = 14
LEVEL_1 = 74
# Panel 1 at level 0, beside its box.
PANEL_1 = 114
FADED = 0.3 * 255
FULL = 255


def row(v: float) -> int:
    """Return the pixel row of the canvas whose middle lies at y position `v` on a linear axis (1 unit a CSS px)."""
    return round(90 - v - 0.5)


def paint(page: Page, boxes: list, samples: list, **kwargs: object) -> list[int]:
    """Return the alpha of each pixel of `samples` after painting `boxes` (a list per panel) with `PAINT`."""
    return page.evaluate(PAINT, {"boxes": boxes, "samples": samples, **kwargs})


# A box at level 0 of each panel: whiskers 20..60 in panel 0, 40..50 in panel 1.
BOXES = [[[0, 0, 100, 20, 30, 40, 50, 60]], [[0, 0, 100, 40, 44, 45, 46, 50]]]


def test_the_outliers_keep_the_points_opacity_and_the_rest_fades(js_page: Page) -> None:
    """Beyond each whisker past the 5 px marker's radius (2 bins: under bin 18, over bin 62) the points stay at full opacity; the bins at the whiskers, between them, and in a band without a box fade to 0.3."""
    samples = [
        [LEVEL_0, row(17.5)],
        [LEVEL_0, row(18.5)],
        [LEVEL_0, row(40.5)],
        [LEVEL_0, row(62.5)],
        [LEVEL_0, row(63.5)],
        [LEVEL_1, row(10.5)],
    ]
    found = paint(js_page, BOXES, samples)
    assert found == pytest.approx([FULL, FADED, FADED, FADED, FULL, FADED], abs=2)


def test_each_panel_takes_the_whiskers_of_its_own_boxes(js_page: Page) -> None:
    """At y 30, below panel 1's low whisker (40) but within panel 0's (20..60), only panel 1's point stays at full opacity."""
    found = paint(js_page, BOXES, [[LEVEL_0, row(30.5)], [PANEL_1, row(30.5)]])
    assert found == pytest.approx([FADED, FULL], abs=2)


def test_a_selection_dims_the_outliers_as_every_point(js_page: Page) -> None:
    """Under a selection the outliers fade by 0.25 as every point does, but not by 0.3 nor over the faded points; the rest fades by both."""
    found = paint(
        js_page, BOXES, [[LEVEL_0, row(10.5)], [LEVEL_0, row(40.5)]], selection={}
    )
    assert found == pytest.approx([0.25 * 255, 0.3 * 0.25 * 255], abs=2)


@pytest.mark.parametrize(("front", "expected"), [("points", FULL), ("hist", FADED)])
def test_the_outliers_under_bars_in_front_stay_faded(
    js_page: Page, front: str, expected: float
) -> None:
    """In a panel with bars, the outliers keep their opacity with the points in front, but with the bars in front they stay faded (0.3 once) with every point, as without the boxes."""
    found = paint(
        js_page,
        BOXES,
        [[LEVEL_0, row(10.5)], [PANEL_1, row(10.5)]],
        hist=True,
        front=front,
    )
    # Panel 1 has no bars: its outliers keep their opacity either way.
    assert found == pytest.approx([expected, FULL], abs=2)


def test_on_a_log_axis_the_whiskers_lie_at_their_exponents(js_page: Page) -> None:
    """On a log axis a whisker of 10 lies at bin 20 and one of 100 at bin 40: bins under 18 and over 42 keep their opacity."""
    boxes = [[[0, 0, 100, 10, 20, 30, 50, 100]], []]
    # Bins 17, 18, 42 and 43, at their middles (1 bin a CSS px, as on the linear axis).
    samples = [
        [LEVEL_0, row(17.5)],
        [LEVEL_0, row(18.5)],
        [LEVEL_0, row(42.5)],
        [LEVEL_0, row(43.5)],
    ]
    found = paint(js_page, boxes, samples, log=True)
    assert found == pytest.approx([FULL, FADED, FADED, FULL], abs=2)


def test_the_margin_is_the_radius_of_the_series_marker(js_page: Page) -> None:
    """Series 1, of an 11 px symbol level, keeps 5 bins past its whisker faded, where series 0's 3 px markers keep 1: at y 63, over the high whisker 60, only series 0's outlier shows at full opacity."""
    boxes = [[[0, 0, 100, 20, 30, 40, 50, 60]], [[0, 1, 100, 20, 30, 40, 50, 60]]]
    samples = [[LEVEL_0, row(63.5)], [PANEL_1, row(63.5)], [PANEL_1, row(66.5)]]
    found = paint(js_page, boxes, samples, sizes=[3, 11])
    # Panel 1's series 0 has no box there, and stays faded under series 1.
    faded_twice = 255 * (1 - 0.7 * 0.7)
    assert found == pytest.approx([FULL, faded_twice, FULL], abs=2)


def test_a_marker_crossing_into_the_band_beside_stays_faded(js_page: Page) -> None:
    """With 10 bins a level, level 0's points (bins 1..9) spread their 5 px markers to bin 11 and level 2's from bin 19: at y 60, within level 0's whiskers (20..60) but over level 1's (10..20), only bins 12..18 of level 1 keep their opacity, not where level 0's markers reach."""
    boxes = [[[0, 0, 100, 20, 30, 40, 50, 60], [1, 0, 100, 10, 12, 15, 18, 20]], []]
    # Bins 10, 11, 12, 15, 18 and 19 of the tile (canvas x 10 + bin).
    samples = [[10 + b, row(60.5)] for b in (10, 11, 12, 15, 18, 19)]
    found = paint(js_page, boxes, samples, xRange=[-0.5, 7.5])
    assert found == pytest.approx([FADED, FADED, FULL, FULL, FULL, FADED], abs=2)


def test_bands_narrower_than_the_markers_keep_every_point_faded(js_page: Page) -> None:
    """With 4 bins a level, the 5 px markers of the levels beside reach across every bin of a band, so no outlier keeps its opacity rather than lighting up points within the whiskers."""
    boxes = [[[level, 0, 100, 40, 44, 45, 46, 50] for level in range(20)], []]
    samples = [[10 + b, row(10.5)] for b in range(80)]
    found = paint(js_page, boxes, samples, xRange=[-0.5, 19.5])
    assert found == pytest.approx([FADED] * 80, abs=2)
